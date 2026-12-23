"""Why data are missing (D-204): only what our own records can prove, never a guess.

Two facts about a gap of a day. The files we received: hold they more values than the database, the fault is ours; else
the values never reached us. And the journal of our jobs: how often the download was to run while the values were due,
how often it did, and how often it failed. What the page says is made of both in ``why``.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractContextManager
from typing import Any

import psycopg

from soca_fm import admins_only

from . import ZONE

Conn = psycopg.Connection[Any]
log = logging.getLogger("completeness")

DAYS = 14  # a gap is looked up while it is so young
ALL_S = 1200  # seconds of a night for the files of all sources
SOURCE_S = 300  # seconds for the files of one source; one that takes longer stays without a reason
FEW = 0.8  # under this share of the planned runs the download did not run as planned
FAILED = 0.2  # from this share of failed runs on it is worth telling

_TODO = """
SELECT so.name, so.source_id, s.key, g.series_id, g.start, g.came  -- all of them each night: a file may come later
  FROM completeness_gap g JOIN series s USING (series_id) JOIN source so ON so.source_id = s.source_id
 WHERE g.unit = 'day' AND g.start >= %s AND g.start < %s AND (%s::text IS NULL OR so.name = %s)
"""


def why(
    missing_in_files: int, absent: int, unread: int, unknown: int, runs: tuple[int, int, int] | None
) -> dict[str, Any]:
    """The reason of a cell from the missing values that are in our files, are not in them, may be in one
    that nobody could read, and were not looked up.
    ``runs``: planned, ran, failed."""
    if missing_in_files > max(absent, unread, unknown):
        return {"code": "not_loaded", "n": missing_in_files, "of": None}
    if unread and unread >= max(absent, unknown):  # it may be ours: never told as a fault of the provider
        return {"code": "unreadable", "n": None, "of": None}
    if runs:
        planned, ran, failed = runs
        if ran < FEW * planned:
            return {"code": "not_run", "n": ran, "of": planned}
        if failed >= FAILED * ran:
            return {"code": "failed", "n": failed, "of": ran}
    if absent >= unknown and absent > 0:
        return {"code": "not_given" if runs else "not_in_files", "n": None, "of": None}
    return {"code": "unknown", "n": None, "of": None}


# ------------------------------------------------------------------ the files we received
def _files(conn: Conn, source: str, source_id: int, lo: dt.datetime, hi: dt.datetime) -> list[tuple[Any, bool]]:
    """[(file, loaded)] that may hold values of a time: every table on disk, not only what the loader could read. One
    that is loaded as it is there tells its span; any other may hold what is older than itself."""
    from soca_fm.store import loader

    spans = {
        (path, size, mtime): (first, last)
        for path, size, mtime, first, last in conn.execute(
            """SELECT path, bytes, mtime, first_ts, last_ts FROM ingest_file
                WHERE source_id = %s AND status IN ('loaded', 'superseded') AND first_ts IS NOT NULL""",
            [source_id],
        ).fetchall()
    }
    out = []
    for f in loader.bronze_files(source):
        span = spans.get((f.path, f.bytes, f.mtime))
        if span[0] < hi and span[1] >= lo if span else f.mtime >= lo:
            out.append((f, span is not None))
    return out


def _values(path: Any, source: str, keys: list[str]) -> Any:
    """key, ts, value of some series of a file; what the quick way cannot read is read as the loader does."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    from soca_fm.store import loader

    try:
        t = pq.read_table(path, columns=["series_id", "timestamp", "value"], filters=[("series_id", "in", keys)])
        return pa.table(
            {"key": t["series_id"], "ts": loader._instants(t["timestamp"]), "value": loader._numbers(t["value"])}
        )
    except (pa.ArrowException, KeyError, ValueError):
        parsed = loader.parse(path.read_bytes(), source)
        if parsed.table is None:
            return None
        key = pc.take(pa.array(parsed.keys, pa.string()), parsed.table["k"])
        t = pa.table({"key": key, "ts": parsed.table["ts"], "value": parsed.table["value"]})
        return t.filter(pc.is_in(t["key"], pa.array(keys, pa.string())))


def in_files(
    conn: Conn, source: str, source_id: int, wanted: Mapping[str, Iterable[dt.date]], stop: Callable[[], bool]
) -> tuple[dict[tuple[str, dt.date], int], dt.date | None] | None:
    """{(key, day): values of the day in the files of the source}, for the keys and days wanted, and the last day of
    which a file may hold values that neither the loader nor we could read. None: not finished."""
    import pyarrow.compute as pc

    from soca_fm.store import loader

    days = {d for some in wanted.values() for d in some}
    lo = dt.datetime.combine(min(days), dt.time(), ZONE)
    hi = dt.datetime.combine(max(days) + dt.timedelta(days=1), dt.time(), ZONE)
    found: dict[tuple[str, dt.date], set[Any]] = defaultdict(set)
    keys, t0, unread = sorted(wanted), time.monotonic(), None
    for file, loaded in _files(conn, source, source_id, lo, hi):
        if stop() or time.monotonic() - t0 > SOURCE_S:
            return None
        try:
            t = _values(loader.data_dir() / file.path, source, keys)
        except FileNotFoundError:  # merged into the table of its day meanwhile
            return None
        except (loader.LoadError, OSError, ValueError) as e:
            if not loaded:  # what was loaded is in the database, and counted there
                log.warning("a file of %s cannot be read: %s", admins_only.said(source), type(e).__name__)
                day = file.mtime.astimezone(ZONE).date()
                unread = max(unread or day, day)
            continue
        if t is None:
            continue
        t = t.filter(pc.and_(pc.is_valid(t["value"]), pc.and_(pc.greater_equal(t["ts"], lo), pc.less(t["ts"], hi))))
        for key, ts in zip(t["key"].to_pylist(), t["ts"].to_pylist(), strict=True):
            day = ts.astimezone(ZONE).date()
            if day in wanted[str(key)]:
                found[str(key), day].add(ts)
    return {(k, d): len(found.get((k, d), ())) for k, some in wanted.items() for d in some}, unread


# ------------------------------------------------------------------ the journal of our jobs
def _journal() -> list[dict[str, Any]]:
    from soca_fm.jobs import common as jobs

    out = []
    try:
        lines = jobs.HISTORY.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:  # a line half written
            continue
    return out


def job_of(source: str) -> tuple[str, float] | None:
    """(name, seconds between two runs) of the quickest job of this machine that runs by the clock and downloads the
    source. One that never ends has no runs in the journal, and says nothing here."""
    from soca_fm.jobs import common as jobs
    from soca_fm.jobs.services import SERVICES

    own = [
        s for s in SERVICES if s.args.startswith(f"soca_fm.ingest {source} ") or s.args == f"soca_fm.ingest {source}"
    ]
    if not own or any(s.kind != "every" for s in own):
        return None
    s = min(own, key=lambda s: s.every)
    return (s.name, s.every * 60) if jobs.role() in s.on.split(",") else None


def runs_of(journal: list[dict[str, Any]], job: str, every_s: float, day: dt.date, wait_s: float, now: dt.datetime) -> tuple[int, int, int] | None:  # fmt: skip
    """(planned, ran, failed) from the beginning of a day until its values were due. None: the journal does not reach
    back so far, or the job runs too seldom to tell."""
    begin = dt.datetime.combine(day, dt.time(), ZONE).timestamp()
    end = min(dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), ZONE).timestamp() + wait_s, now.timestamp())
    planned = int((end - begin) / every_s)
    if planned < 1 or not journal or min(r["started"] for r in journal) > begin:
        return None
    mine = [r for r in journal if r["job"] == job and begin <= r["started"] < end]
    return planned, len(mine), sum(1 for r in mine if r["exit"])


# ------------------------------------------------------------------ the run of the night
def explain(
    conn: Conn,
    now: dt.datetime,
    stop: Callable[[], bool],
    within: Callable[[str], AbstractContextManager[None]],
    source: str | None = None,
) -> int:
    """Look up the gaps of the last days, the sources with few of them first. Returns how
    many. ``conn`` in autocommit; ``within``: the transaction of a source, for writing only: reading files takes long."""
    today = now.astimezone(ZONE).date()
    since = today - dt.timedelta(days=DAYS)
    by: dict[tuple[str, int], list[tuple[str, int, dt.date, int]]] = defaultdict(list)
    for name, source_id, key, sid, start, came in conn.execute(_TODO, [since, today, source, source]).fetchall():
        by[name, source_id].append((key, sid, start, came))
    journal, done, t0 = _journal(), 0, time.monotonic()
    waits = dict(conn.execute("SELECT source_id, max(delay_s) FROM completeness_feed GROUP BY 1").fetchall())
    for (name, source_id), gaps in sorted(by.items(), key=lambda x: len(x[1])):
        if stop() or time.monotonic() - t0 > ALL_S:
            break
        wanted: dict[str, set[dt.date]] = defaultdict(set)
        for key, _, start, _ in gaps:
            wanted[key].add(start)
        read = in_files(conn, name, source_id, wanted, stop)
        told: dict[dt.date, tuple[int, int, int] | None] = {}
        if job := job_of(name):
            wait = float(waits.get(source_id, 0))
            told = {d: runs_of(journal, *job, d, wait, now) for d in {g[2] for g in gaps}}
        with within(name):
            conn.cursor().executemany(
                """INSERT INTO completeness_runs (source_id, start, planned, ran, failed) VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (source_id, start) DO UPDATE
                     SET planned = excluded.planned, ran = excluded.ran, failed = excluded.failed""",
                [(source_id, d, *r) for d, r in told.items() if r],
            )
            if read is None:
                continue
            found, unread = read
            conn.cursor().executemany(
                """INSERT INTO completeness_check (series_id, start, came, in_files, checked_at)
                   VALUES (%s, %s, %s, %s, %s) ON CONFLICT (series_id, start) DO UPDATE
                     SET came = excluded.came, in_files = excluded.in_files, checked_at = excluded.checked_at""",
                [
                    (sid, start, came, None if unread and start <= unread and n <= came else n, now)
                    for key, sid, start, came in gaps
                    for n in (found[key, start],)
                ],
            )
            done += len(gaps)
    return done


__all__ = ["explain", "in_files", "job_of", "runs_of", "why"]
