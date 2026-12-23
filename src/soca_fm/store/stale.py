"""The hourly and daily means of values that came late, made again at night (D-192).

    python -m soca_fm.store.stale                 one night: newest month first, within the limits below
    python -m soca_fm.store.stale --list          what is stale, by month; changes nothing

TimescaleDB refreshes ``obs_1h`` for the last 3 days and ``obs_1d`` for the last 30 (migration 0008). A value
of an older day that arrives later is stored, but no mean is made of it. TimescaleDB keeps a list of the
stretches that were written to; this job goes through it and refreshes those months, of all series, since the
views know no single one. Raw values are only read.

The list is internal to TimescaleDB (tried with 2.32.3). When an update changes it, the job does nothing,
says so in its log and on the system's page, and the means of late values wait until this file is adapted.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import logging
import sys
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from typing import Any

import psycopg

from soca_fm.jobs import common as jobs

from . import maintenance
from .flags import MASKING

log = logging.getLogger("soca_fm.store.stale")
UTC = dt.UTC
TRIED_WITH = "2.32.3"
OWN = {"obs_1h": dt.timedelta(days=3), "obs_1d": dt.timedelta(days=30)}  # the views refresh so much by themselves
MINUTES = 75  # of one night
ROWS = 25_000_000  # means written in one night: about 4 GB in the tables of the views
LOST = 0.2  # a source without so much of the values that its means were made of: thinned, not corrected
FEW = 1000
SLOW_S, SLOW_TIMES = 1.0, 3  # the brake: so many slow answers of the API in a row
READY = "http://127.0.0.1/api/v1/ready"
OTHERS = ("backup", "loader_reconcile")  # never beside these jobs
AGAIN = dt.timedelta(days=7)  # a month made again so recently waits behind the others
RECENT = dt.timedelta(days=31)  # but not this month and the one before: values of theirs come late every day
RESULT = "means.json"  # in the folder of the jobs: read by the supervisor
Month = tuple[str, dt.date]  # view, first day


class ListChanged(Exception):
    """TimescaleDB no longer keeps its list of stale stretches where we look."""


def after(month: dt.date) -> dt.date:
    return dt.date(month.year + month.month // 12, month.month % 12 + 1, 1)


def _start(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(), UTC)


def stretches(conn: psycopg.Connection[Any]) -> dict[str, list[tuple[int, int]]]:
    """{view: [(first, last) microsecond written to since the means were made]}, both inclusive. What was written
    since the last refresh of any view stands in a list of its own, for all views together."""
    try:
        rows = conn.execute(
            """SELECT a.view_name, l.lowest_modified_value, l.greatest_modified_value
                 FROM timescaledb_information.continuous_aggregates a
                 JOIN _timescaledb_catalog.hypertable h
                   ON h.schema_name = a.materialization_hypertable_schema AND h.table_name = a.materialization_hypertable_name
                 LEFT JOIN _timescaledb_catalog.continuous_aggs_materialization_invalidation_log l ON l.materialization_id = h.id
                WHERE a.view_schema = current_schema() AND a.view_name = ANY(%s)""",
            [list(OWN)],
        ).fetchall()
        fresh = conn.execute(
            """SELECT l.lowest_modified_value, l.greatest_modified_value
                 FROM _timescaledb_catalog.continuous_aggs_hypertable_invalidation_log l
                 JOIN _timescaledb_catalog.hypertable h ON h.id = l.hypertable_id
                WHERE h.schema_name = current_schema() AND h.table_name = 'obs'"""
        ).fetchall()
    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn, psycopg.errors.InsufficientPrivilege) as e:
        raise ListChanged(str(e).split("\n")[0]) from e
    out: dict[str, list[tuple[int, int]]] = {v: [] for v, _, _ in rows}
    if set(out) != set(OWN):
        raise ListChanged(f"views found: {', '.join(sorted(out)) or 'none'}")
    for view, a, b in rows:
        if a is not None:
            out[view].append((a, b))
    return {view: spans + [(a, b) for a, b in fresh] for view, spans in out.items()}


def _us(t: dt.datetime) -> int:
    return int(t.timestamp()) * 1_000_000


def stale_months(conn: psycopg.Connection[Any], now: dt.datetime | None = None) -> list[Month]:
    """The months with a stale stretch, the newest first, without the days the views refresh by themselves."""
    # a stretch without any raw value stays in the list for ever: only what lies in a chunk counts
    chunks = conn.execute(
        """SELECT range_start, range_end FROM timescaledb_information.chunks
            WHERE hypertable_schema = current_schema() AND hypertable_name = 'obs' ORDER BY 1"""
    ).fetchall()
    if not chunks:
        return []
    held = [(_us(a), _us(b)) for a, b in chunks]
    found = stretches(conn)
    now = now or dt.datetime.now(UTC)
    out = []
    for view, spans in found.items():
        month, end = chunks[0][0].astimezone(UTC).date().replace(day=1), limit(view, now)
        while month < end:
            lo, hi = _us(_start(month)), _us(_start(min(after(month), end)))
            here = [(max(lo, a), min(hi, b)) for a, b in held if a < hi and b > lo]
            if any(x < b and y >= a for x, y in spans for a, b in here):
                out.append((view, month))
            month = after(month)
    return sorted(out, key=lambda m: (m[1], m[0]), reverse=True)


def _name(month: Month) -> str:
    return f"{month[0]} {month[1]:%Y-%m}"


def in_turn(todo: list[Month], made: dict[str, str], now: dt.datetime) -> list[Month]:
    """The newest first, but what was made in the last nights (``made``: {month: day}) after all others. While an
    archive arrives it writes to the same hundred months every day, and older ones would never get their turn."""
    since, recent = (now - AGAIN).date().isoformat(), (now.date().replace(day=1) - RECENT).replace(day=1)
    return sorted(todo, key=lambda m: m[1] < recent and made.get(_name(m), "") > since)


def limit(view: str, now: dt.datetime) -> dt.date:
    """The first day that is left to the view's own refresh."""
    return (now - OWN[view]).date()


def thinned(conn: psycopg.Connection[Any], month: Month, end: dt.date) -> list[str]:
    """Sources of whose values many are gone since their means were made. A refresh would make the means again
    from what is left; what was thinned on purpose keeps the means of all its values."""
    view, first = month
    rows = conn.execute(
        f"""WITH m AS (SELECT series_id, sum(n) AS n FROM {view} WHERE ts >= %(a)s AND ts < %(b)s GROUP BY 1),
                 r AS (SELECT series_id, count(value) AS n FROM obs
                        WHERE ts >= %(a)s AND ts < %(b)s AND flag <> ALL(%(masking)s) GROUP BY 1)
            SELECT s.name, sum(m.n), sum(greatest(m.n - coalesce(r.n, 0), 0))
              FROM m JOIN series x ON x.series_id = m.series_id JOIN source s ON s.source_id = x.source_id
              LEFT JOIN r ON r.series_id = m.series_id GROUP BY 1""",
        {"a": _start(first), "b": _start(end), "masking": list(MASKING)},
    ).fetchall()
    return sorted(s for s, n, gone in rows if gone > max(FEW, LOST * float(n)))


def others_running(names: tuple[str, ...] = OTHERS) -> str | None:
    """A big job of the night that is at work now."""
    for name in names:
        r = jobs.read_json(jobs.RUNS / f"{name}.json") or {}
        if r and not r.get("finished") and jobs.alive(r.get("pid"), r.get("born")):
            return name
    return None


@contextlib.contextmanager
def brake(conn: psycopg.Connection[Any], url: str = READY, every_s: float = 1.0) -> Iterator[threading.Event]:
    """Asks the API all the while. When it gets slow the event is set and the running refresh is cancelled."""
    pulled, done = threading.Event(), threading.Event()

    def watch() -> None:
        slow = 0
        while not done.wait(every_s):
            t = time.monotonic()
            try:
                urllib.request.urlopen(url, timeout=5).read()
                took = time.monotonic() - t
            except Exception:  # no answer is the slowest one
                took = float("inf")
            slow = slow + 1 if took > SLOW_S else 0
            if slow >= SLOW_TIMES and not done.is_set():
                pulled.set()
                conn.cancel()
                return

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    try:
        yield pulled
    finally:
        done.set()
        t.join(timeout=10)


def night(
    conn: psycopg.Connection[Any],
    *,
    minutes: float = MINUTES,
    rows: int = ROWS,
    now: dt.datetime | None = None,
    pulled: threading.Event | None = None,
    busy: Callable[[], str | None] = others_running,
    pause_s: float = 1.0,
    made: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Refresh stale months until none is left or a limit is reached. Each is tried once a night.
    ``made``: when months were made again before (``in_turn``)."""
    t0, now = time.monotonic(), now or dt.datetime.now(UTC)
    pulled = pulled or threading.Event()
    todo = in_turn(stale_months(conn, now), made or {}, now)
    done, kept, failed, written, why = [], [], [], 0, "all done"
    for month in todo:
        view, first = month
        if pulled.is_set():
            why = "the API got slow"
        elif time.monotonic() - t0 > minutes * 60:
            why = f"{minutes:g} minutes are over"
        elif written >= rows:
            why = f"{written:,} means written"
        elif other := busy():
            why = f"{other} is running"
        else:
            end = min(after(first), limit(view, now))
            try:
                if gone := thinned(conn, month, end):
                    log.warning(
                        "%s %s left as it is: raw values of %s are gone", view, f"{first:%Y-%m}", ", ".join(gone)
                    )
                    kept.append(month)
                    continue
                t = time.monotonic()
                conn.execute(
                    "CALL refresh_continuous_aggregate(%s::regclass, %s, %s)",
                    [maintenance._regclass(conn, view), _start(first), _start(end)],
                )
                row = conn.execute(
                    f"SELECT count(*) FROM {view} WHERE ts >= %s AND ts < %s", [_start(first), _start(end)]
                ).fetchone()
            except psycopg.errors.QueryCanceled:
                why = "the API got slow" if pulled.is_set() else "cancelled"
                break
            except psycopg.Error as e:  # the view's own refresh at the same moment: the next night
                if conn.closed:
                    raise
                log.warning("%s %s: %s", view, f"{first:%Y-%m}", str(e).split("\n")[0])
                failed.append(month)
                continue
            written += int(row[0]) if row else 0  # at most: only the stale stretches of the month are
            done.append(month)
            log.info("%s %s made again in %.0f s", view, f"{first:%Y-%m}", time.monotonic() - t)
            time.sleep(pause_s)
            continue
        break
    left = [m for m in todo if m not in done]
    span = f", from {min(m[1] for m in left):%Y-%m} to {max(m[1] for m in left):%Y-%m}" if left else ""
    log.info("%d month(s) made again, about %s means; %d left%s: %s", len(done), f"{written:,}", len(left), span, why)
    return {
        "done": len(done),
        "left": len(left) - len(kept),  # still to do; ``kept`` are left as they are on purpose
        "kept": len(kept),
        "failed": len(failed),
        "rows": written,
        "why": why,
        "made": {**(made or {}), **{_name(m): now.date().isoformat() for m in done}},
    }


def note(result: dict[str, Any], now: float | None = None) -> dict[str, Any]:
    """Keep for the supervisor when something was last done: work that is left is no problem, standing still is."""
    now = now or time.time()
    old = jobs.read_json(jobs.JOBS / RESULT) or {}
    moved = result.get("done") or not (result.get("left") or result.get("changed"))
    oldest = dt.datetime.fromtimestamp(now, UTC) - AGAIN
    result["made"] = {m: d for m, d in result.get("made", {}).items() if d > oldest.date().isoformat()}
    out = {**result, "at": now, "moved": now if moved else old.get("moved") or now}
    jobs.JOBS.mkdir(parents=True, exist_ok=True)
    jobs.write_json(jobs.JOBS / RESULT, out)
    return out


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="python -m soca_fm.store.stale", description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--list", action="store_true", help="only say which months are stale")
    ap.add_argument("--minutes", type=float, default=MINUTES)
    ap.add_argument("--rows", type=int, default=ROWS)
    a = ap.parse_args(argv)
    with contextlib.closing(maintenance._connect(None)) as conn:
        try:
            if a.list:
                for view, month in stale_months(conn):
                    print(view, f"{month:%Y-%m}")
                return 0
            with brake(conn) as pulled:
                made = (jobs.read_json(jobs.JOBS / RESULT) or {}).get("made")
                result = night(conn, minutes=a.minutes, rows=a.rows, pulled=pulled, made=made)
        except ListChanged as e:
            row = conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'timescaledb'").fetchone()
            why = f"TimescaleDB {row[0] if row else '?'} keeps its list of stale means elsewhere (tried with {TRIED_WITH})"
            log.warning("nothing done: %s: %s", why, e)
            if not a.list:
                note({"done": 0, "left": 0, "changed": True, "why": why})
            return 0
    note(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
