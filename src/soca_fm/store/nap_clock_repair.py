"""The stored values of DRSI's second road weather feed, moved to the instant they were taken (D-201). Used once.

Until the reader learned that ``weather_drsi2`` marks local time as UTC (``nap.right_times``), its values were
stored one hour late. An hour cannot be taken off in place: often the place is taken by another value.

    python -m soca_fm.store.nap_clock_repair copy  --to DIR                    the feed's files, byte by byte
    python -m soca_fm.store.nap_clock_repair check --to DIR --before TIME      what would be done; writes nothing
    python -m soca_fm.store.nap_clock_repair apply --to DIR --before TIME      does it

``--before``: when the poller was restarted with the new reader (UTC). Polls before it are wrong, later ones right.
Every ``fetched`` in the files says which is which, and the times themselves must agree, or nothing is done.

Copy on the evening of the restart and before midnight UTC: the merge of the day keeps one value per instant,
and would drop a wrong one where a right one has the same time. ``copy`` may be repeated and never overwrites.

All is worked out from the copy, so a run that was stopped is started again with the same words:

* the database, series by series, each in one transaction: wrong instants out, right ones in, and with them
  the newest value and the span of the series;
* then the files, each replaced whole and noted in the loader's ledger;
* then the hourly and daily means of those days.

A value in the database that neither the files nor a poll after the copy explain stops the run before it begins.
So does a flag other than 0, set by a rule or by a person: it would have to move with its value, which is not
written, since none of these series had one. ``check`` prints how many there are.

Alerts keep the times they were opened with. The rules read the newest value again, now an hour earlier: an open
alert stays one alert, and ends as any other, by a good value or for want of values.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import json
import logging
import re
import shutil
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg
import pyarrow as pa

from soca_fm.ingest import common, nap, timeutil

from . import db, loader, maintenance

log = logging.getLogger("soca_fm.store.nap_clock_repair")
FEED = "weather_drsi2"
SOURCE = nap.NAME
Conn = psycopg.Connection[Any]
MANIFEST = "manifest.json"

# For tests: called after the transaction of a series and after a file.
fault: Callable[[str], None] | None = None


class Refused(Exception):
    """What was found is not what this repair was written for; nothing was changed."""


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _files() -> Iterator[Path]:
    root = common.source_dir(SOURCE)
    yield from sorted(root.glob(f"{FEED}_*.parquet"))
    yield from sorted((root / "_polls").glob(f"*/{FEED}_*.parquet"))


# ------------------------------------------------------------------ the copy
def _manifest(folder: Path) -> dict[str, str]:
    path = folder / MANIFEST
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def copy(folder: Path) -> dict[str, int]:
    """The feed's files into ``folder``, checked by their hash. What is there already stays as it is."""
    held, new = _manifest(folder), 0
    root = common.source_dir(SOURCE)
    for path in _files():
        rel = path.relative_to(root).as_posix()
        if rel in held:
            continue
        to = folder / rel
        to.parent.mkdir(parents=True, exist_ok=True)
        sha = _sha(path)
        shutil.copy2(path, to)
        if _sha(to) != sha:
            raise Refused(f"{rel}: the copy differs from the file")
        held[rel], new = sha, new + 1
        part = folder / (MANIFEST + ".part")
        part.write_text(json.dumps(held, indent=1, sort_keys=True), encoding="utf-8")
        part.replace(folder / MANIFEST)
    return {"files": len(held), "new": new}


# ------------------------------------------------------------------ what is right
@dataclasses.dataclass
class Work:
    rows: pd.DataFrame  # series_id, timestamp (right), wrong (as it was stored), value, fetched, ...
    right: pd.DataFrame  # one row per series and instant, the latest poll wins
    copied_to: pd.Timestamp  # the last poll in the copy
    files: dict[str, str]
    no_time: int  # values left as they are, for they had no time of their own


def work(folder: Path, before: pd.Timestamp) -> Work:
    files = _manifest(folder)
    if not files:
        raise Refused(f"no copy in {folder}: run copy first")
    parts = []
    for rel, sha in files.items():
        if _sha(folder / rel) != sha:
            raise Refused(f"{rel}: the copy was changed")
        parts.append(pd.read_parquet(folder / rel))
    # a poll and the table of its day may both be there
    rows = pd.concat(parts, ignore_index=True).drop_duplicates(["series_id", "timestamp", "fetched"])
    old = rows["fetched"] < before
    # The judgement of ``--before`` by the times themselves: the typical value of a poll lies ahead of it, or not
    ahead = (rows["timestamp"] - rows["fetched"]).groupby(rows["fetched"]).median() > nap.AHEAD
    polls_old = ahead[ahead.index < before]
    polls_new = ahead[ahead.index >= before]
    if polls_old.empty or polls_old.mean() < 0.95:
        raise Refused(f"only {polls_old.sum()} of {len(polls_old)} polls before {before} lie ahead of their time")
    if not polls_old.iloc[-1]:  # noted too late: a poll of the new reader, right already, would be moved
        raise Refused(
            f"the last poll before {before} ({polls_old.index[-1]}) does not lie ahead: give the time of the restart"
        )
    if polls_new.any():
        raise Refused(f"{polls_new.sum()} polls after {before} still lie ahead: is the new reader running?")
    rows = rows.assign(wrong=rows["timestamp"].where(old))
    # A value without a time of its own got the time of the poll, which is right. A silent station can have the time
    # of a poll by chance, an hour after its last value: that time is in the other polls too
    polls = rows.groupby(["series_id", "timestamp"])["fetched"].transform("nunique")
    move = old & ((rows["timestamp"] != rows["fetched"]) | (polls > 1))
    naive = rows.loc[move, "timestamp"].dt.tz_localize(None)
    if timeutil.is_ambiguous(naive).any():
        raise Refused("times in the repeated hour of autumn: this repair cannot tell which is meant")
    rows.loc[move, "timestamp"] = timeutil.local_to_utc(naive).astype(rows["timestamp"].dtype)
    rows = rows.sort_values("fetched", kind="stable")
    right = rows.drop_duplicates(["series_id", "timestamp"], keep="last")
    return Work(rows, right, rows["fetched"].max(), files, int((old & ~move).sum()))


def _content(w: Work, rel: str) -> pd.DataFrame:
    """What a file is to hold: its polls, with right times."""
    name = Path(rel).stem
    mine = w.rows
    if rel.startswith("_polls/"):
        at = pd.to_datetime(f"{Path(rel).parent.name}{name.rsplit('_', 1)[1]}", format="%Y%m%d%H%M%S", utc=True)
        mine = mine[mine["fetched"] == at]
    else:
        day = pd.to_datetime(name.rsplit("_", 1)[1], format="%Y%m%d", utc=True)
        mine = mine[(mine["fetched"] >= day) & (mine["fetched"] < day + pd.Timedelta(days=1))]
    mine = mine.drop_duplicates(["series_id", "timestamp"], keep="last").drop(columns="wrong")
    return mine.sort_values(["series_id", "timestamp"]).reset_index(drop=True)


def _same(a: pd.DataFrame, b: pd.DataFrame) -> bool:
    cols = ["series_id", "timestamp", "value", "fetched"]
    a, b = (x[cols].sort_values(cols[:2]).reset_index(drop=True) for x in (a, b))
    return len(a) == len(b) and bool((a == b).all().all())


def to_write(w: Work) -> list[str]:
    """The files that still hold wrong times. A file that is neither as copied nor repaired stops everything."""
    root, out = common.source_dir(SOURCE), []
    for path in _files():
        rel = path.relative_to(root).as_posix()
        if w.files.get(rel) == _sha(path):
            if not _same(pd.read_parquet(path), _content(w, rel)):
                out.append(rel)
        elif rel in w.files:
            if not _same(pd.read_parquet(path), _content(w, rel)):
                raise Refused(f"{rel} was changed since the copy")
        elif (pd.read_parquet(path, columns=["fetched"])["fetched"] <= w.copied_to).any():
            raise Refused(f"{rel} is not in the copy: run copy again")  # the day was merged since
    return out


# ------------------------------------------------------------------ the database
_KEYS = "SELECT key, series_id FROM series WHERE key LIKE %s"


def _series(conn: Conn) -> dict[str, int]:
    return dict(conn.execute(_KEYS, [f"{SOURCE}:{FEED.replace('_', chr(92) + '_')}:%"]).fetchall())


def _plan(
    conn: Conn, sid: int, all_rows: pd.DataFrame, right: pd.DataFrame, copied_to: pd.Timestamp
) -> tuple[int, set[dt.datetime], set[dt.datetime]]:
    """(values stored now, instants to take out, instants to put in) of one series."""
    stored = {r[0]: r[1] for r in conn.execute("SELECT ts, value FROM obs WHERE series_id = %s", [sid]).fetchall()}
    want = dict(zip((t.to_pydatetime() for t in right["timestamp"]), right["value"], strict=True))
    wrong = {t.to_pydatetime() for t in all_rows["wrong"].dropna()} - set(want)
    late = max(want).timestamp()
    strange = [t for t in stored if t not in want and t not in wrong and t.timestamp() <= late]
    if strange:
        raise Refused(f"series {sid}: {len(strange)} stored values are in no file, the first of {min(strange)}")
    put = {t for t, v in want.items() if t not in stored or stored[t] != v}
    return len(stored), wrong & set(stored), put


_LATEST = """
INSERT INTO series_latest (series_id, ts, value, flag, prev_ts, prev_value, updated_at)
SELECT series_id, ts, value, flag, lead(ts) OVER w, lead(value) OVER w, now()
  FROM (SELECT series_id, ts, value, flag FROM obs WHERE series_id = %s AND value IS NOT NULL ORDER BY ts DESC LIMIT 2) o
WINDOW w AS (ORDER BY ts DESC) ORDER BY ts DESC LIMIT 1
"""
_SPAN = """
UPDATE series s SET first_ts = o.lo, last_ts = o.hi, n_obs = o.n
  FROM (SELECT min(ts) AS lo, max(ts) AS hi, count(*) AS n FROM obs WHERE series_id = %(id)s) o WHERE s.series_id = %(id)s
"""


def _repair_series(conn: Conn, sid: int, take_out: set[dt.datetime], put_in: pd.DataFrame) -> None:
    with conn.transaction():
        # the loader may bring a new poll meanwhile: it waits here, or its value is seen below
        conn.execute("SELECT FROM series_latest WHERE series_id = %s FOR UPDATE", [sid])
        if _flags(conn, [sid]):  # since the look at all of them
            raise RuntimeError(f"series {sid} has a flag now: stopped before it, the series before it are done")
        if take_out:
            conn.execute("DELETE FROM obs WHERE series_id = %s AND ts = ANY(%s)", [sid, sorted(take_out)])
        if len(put_in):
            t = pa.table(
                {
                    "series_id": pa.array([sid] * len(put_in), pa.int32()),
                    "ts": pa.array(put_in["timestamp"].dt.as_unit("us"), pa.timestamp("us", tz="UTC")),
                    "value": pa.array(put_in["value"], pa.float64()),
                    "flag": pa.array([0] * len(put_in), pa.int16()),
                }
            )
            loader._store_obs(conn, t, True)
        conn.execute("DELETE FROM series_latest WHERE series_id = %s", [sid])
        conn.execute(_LATEST, [sid])
        conn.execute(_SPAN, {"id": sid})


def _flags(conn: Conn, ids: list[int]) -> int:
    """Values with a flag other than 0."""
    row = conn.execute("SELECT count(*) FROM obs WHERE series_id = ANY(%s) AND flag <> 0", [ids]).fetchone()
    return int(row[0]) if row else 0


def _count(conn: Conn, ids: list[int]) -> int:
    row = conn.execute("SELECT count(*) FROM obs WHERE series_id = ANY(%s)", [ids]).fetchone()
    return int(row[0]) if row else 0


def run(
    folder: Path, before: pd.Timestamp, *, apply: bool, conn: Conn | None = None, means: bool = True
) -> dict[str, Any]:
    w = work(folder, before)
    todo = to_write(w)
    by_all = dict(iter(w.rows.groupby("series_id")))
    by_right = dict(iter(w.right.groupby("series_id")))
    with db.steps(conn) as c:
        ids = _series(c)
        lost = sorted(set(by_right) - set(ids))
        if lost:
            raise Refused(f"{len(lost)} series of the files are not in the database, {lost[0]} for one")
        mine = [ids[k] for k in by_right]
        plans = {k: _plan(c, ids[k], by_all[k], by_right[k], w.copied_to) for k in sorted(by_right)}
        out: dict[str, Any] = {
            "applied": apply,
            "polls": int(w.rows["fetched"].nunique()),
            "no_time": w.no_time,
            "series": len(plans),
            "stored_before": _count(c, mine),
            "flags_not_0": _flags(c, mine),
            "take_out": sum(len(p[1]) for p in plans.values()),
            "put_in": sum(len(p[2]) for p in plans.values()),
            "files_to_write": len(todo),
        }
        # what the copy says there must be, and what came by later polls
        later = sum(n - len(gone) for n, gone, _ in plans.values())
        out["stored_after_expected"] = later + sum(len(p[2]) - _changed(c, ids[k], p[2]) for k, p in plans.items())
        if not apply:
            return out
        if out["flags_not_0"]:
            raise Refused(f"{out['flags_not_0']} values have a flag, which would be lost")
        for k, (_n, gone, put) in plans.items():
            if gone or put:
                r = by_right[k]
                _repair_series(c, ids[k], gone, r[[t.to_pydatetime() in put for t in r["timestamp"]]])
            if fault:
                fault("series")
        out["stored_after"] = _count(c, mine)
        again = "the database does not hold what it should, the files are as they were: start again with the same words"
        try:
            left = [_plan(c, ids[k], by_all[k], by_right[k], w.copied_to) for k in sorted(by_right)]
        except Refused as e:  # not the word for it here: the series are done
            raise RuntimeError(f"{again} ({e})") from e
        if any(gone or put for _n, gone, put in left):
            raise RuntimeError(again)
        root = common.source_dir(SOURCE)
        for rel in todo:
            path = root / rel
            part = path.with_name(path.name + ".part")
            _content(w, rel).to_parquet(part, index=False)
            part.replace(path)
            loader.load_file(path, SOURCE, conn=c, overwrite=False)  # before the loader hears of it
            common.record_retrieval(SOURCE, path, chunk=rel, kind="derived", df=pd.read_parquet(path))
            if fault:
                fault("file")
        for rel in (p for p in w.files if (root / p).exists()):
            loader.load_file(root / rel, SOURCE, conn=c, overwrite=False)  # its line in the ledger; no value is new
        out["files_written"] = len(todo)
    if means:
        for day, until in _days(w):
            maintenance.aggregates(first_day=day, last_day=until, conn=None)
    return out


def _changed(conn: Conn, sid: int, put: set[dt.datetime]) -> int:
    """How many of the instants to put in are stored already, with another value."""
    if not put:
        return 0
    row = conn.execute("SELECT count(*) FROM obs WHERE series_id = %s AND ts = ANY(%s)", [sid, sorted(put)]).fetchone()
    return int(row[0]) if row else 0


def _days(w: Work) -> list[tuple[dt.date, dt.date]]:
    """The days whose means change, as stretches without a gap."""
    days = sorted(set(w.rows["timestamp"].dt.date) | set(w.rows["wrong"].dropna().dt.date))
    out: list[tuple[dt.date, dt.date]] = []
    for d in days:
        if out and d - out[-1][1] <= dt.timedelta(days=1):
            out[-1] = (out[-1][0], d)
        else:
            out.append((d, d))
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m soca_fm.store.nap_clock_repair", description=(__doc__ or "").split("\n")[0]
    )
    p.add_argument("command", choices=["copy", "check", "apply"])
    p.add_argument("--to", type=Path, required=True, help="folder of the copy, outside of data/raw")
    p.add_argument("--before", help="when the poller started with the new reader, UTC: 2026-12-24T18:05")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if a.command == "copy":
            result = copy(a.to)
        else:
            if not a.before or not re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d", a.before):
                p.error("--before is needed, as 2026-12-24T18:05")
            t = pd.Timestamp(a.before)
            result = run(
                a.to, t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC"), apply=a.command == "apply"
            )
    except Refused as e:
        print(f"refused, nothing was changed: {e}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
