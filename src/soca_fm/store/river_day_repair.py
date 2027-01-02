"""The stored samples of the rivers, moved to the day they were taken on (D-004). Used once.

``arso_river_quality`` and ``river_quality`` know only the day of a sample. Until 30 December 2026 both wrote it as midnight
in Slovenia, which is 22:00 or 23:00 UTC of the day before, while every value of a day stands at 00:00 UTC of its day. Pages
and daily means, which go by UTC, showed the samples a day too early.

    python -m soca_fm.store.river_day_repair check     what would be done; writes nothing
    python -m soca_fm.store.river_day_repair apply     moves them, then writes the two tables of files anew
    python -m soca_fm.store.river_day_repair back      the same the other way, to the times and tables of before

A new load of the files alone would leave every sample twice, at the old time and at the new. So the rows are moved: each
keeps its value and its flag, and each sample day is one transaction of its own. Not all in one: TimescaleDB notes the first
and the last instant of a transaction, and one from 1995 to 2025 would have the means of all series over 30 years made again.
A run that was stopped is started again with the same word.

Before anything is moved, the samples in the database must be those of the files, one by one. The files are only read, no
provider is asked. The means are made again afterwards by the job of the night, or at once:

    python -m soca_fm.store.stale --minutes 180 --rows 1000000000
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pandas as pd
import psycopg

from soca_fm.ingest import arso_river_quality, common, river_quality, timeutil

from . import db, loader

log = logging.getLogger("soca_fm.store.river_day_repair")
SOURCES: dict[str, ModuleType] = {m.NAME: m for m in (arso_river_quality, river_quality)}
TABLE = "samples"
Conn = psycopg.Connection[Any]

# For tests: called after the transaction of a day and after a file.
fault: Callable[[str], None] | None = None


class Refused(Exception):
    """What was found is not what this repair was written for; nothing was changed."""


def _label(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(), dt.UTC)


def _midnight(day: dt.date) -> dt.datetime:
    """Midnight in Slovenia, as it was stored."""
    at: dt.datetime = timeutil.local_to_utc(pd.Timestamp(day)).to_pydatetime()
    return at


def _day(ts: dt.datetime) -> dt.date:
    """The day of a sample, from either way of writing it; any other time is not ours to judge."""
    ts = ts.astimezone(dt.UTC)
    day = (ts + dt.timedelta(hours=2)).date()
    if ts not in (_label(day), _midnight(day)):
        raise Refused(f"a sample of {ts:%Y-%m-%d %H:%M} UTC is neither at 00:00 UTC nor at midnight in Slovenia")
    return day


def folder() -> Path:
    """Where the tables of before are kept."""
    return loader.data_dir() / "repair" / "river-days"


def _wanted(source: str, back: bool) -> pd.DataFrame:
    """The table as it is to be: from the files as they came, or the copy of before."""
    if back:
        copy = folder() / f"{source}_{TABLE}.parquet"
        if not copy.exists():
            raise Refused(f"no copy of the table of {source} in {copy.parent}: there is nothing to go back to")
        return pd.read_parquet(copy)
    df = SOURCES[source].build()[0]
    return df.sort_values(["series_id", "timestamp"]).reset_index(drop=True)


_ROWS = """
SELECT s.series_id, s.key, o.ts, o.value, o.flag FROM obs o JOIN series s USING (series_id) JOIN source src USING (source_id)
 WHERE src.name = %s
"""


def _plan(
    conn: Conn, source: str, target: pd.DataFrame, back: bool
) -> tuple[dict[str, Any], dict[dt.datetime, list[int]]]:
    """What there is, and {instant that is wrong: its series}. Refuses what does not agree with the files."""
    put = _midnight if back else _label
    days: dict[dt.datetime, dt.date] = {}
    seen: dict[tuple[str, dt.date], float] = {}
    moves: dict[dt.datetime, list[int]] = {}
    flags: dict[int, int] = {}
    for sid, key, ts, value, flag in conn.execute(_ROWS, [source]).fetchall():
        day = days.setdefault(ts, _day(ts))
        if (key, day) in seen:
            raise Refused(f"{key} has two samples of {day}: the files were loaded before the repair")
        seen[key, day] = value
        flags[flag] = flags.get(flag, 0) + 1
        if ts != put(day):
            moves.setdefault(ts, []).append(sid)
    if not seen:
        raise Refused(f"no sample of {source} in the database")
    right = {t: _day(t.to_pydatetime()) for t in target["timestamp"].unique()}
    if wrong := [t for t, d in right.items() if t.to_pydatetime() != put(d)]:
        raise Refused(f"the table for {source} has other times itself, {wrong[0]} for one: is this the new reader?")
    want = {(k, right[t]): v for k, t, v in zip(target["series_id"], target["timestamp"], target["value"], strict=True)}
    if want != seen:
        n = len(want.keys() ^ seen.keys()) + sum(seen[k] != want[k] for k in want.keys() & seen.keys())
        raise Refused(f"{n} samples of {source} are not the same in the files and in the database")
    said = {
        "series": len({k for k, _ in seen}),
        "values": len(seen),
        "to_move": sum(map(len, moves.values())),
        "days": len(moves),
        "flags": {str(k): n for k, n in sorted(flags.items())},
    }
    return said, moves


def _move(conn: Conn, old: dt.datetime, new: dt.datetime, series: list[int]) -> None:
    """The samples of one day, with their newest values, in one transaction."""
    with conn.transaction():
        # the rows lie in compressed chunks, which are unpacked for these series only
        conn.execute("SET LOCAL timescaledb.max_tuples_decompressed_per_dml_transaction = 0")
        rows = conn.execute(
            "DELETE FROM obs WHERE series_id = ANY(%s) AND ts = %s RETURNING series_id, value, flag", [series, old]
        ).fetchall()
        if len(rows) != len(series):
            raise RuntimeError(f"{len(rows)} of {len(series)} samples of {old} found: stopped before this day")
        ids, values, flags = (list(x) for x in zip(*rows, strict=True))
        conn.execute(
            "INSERT INTO obs (series_id, ts, value, flag) "
            "SELECT i, %s, v, f FROM unnest(%s::int[], %s::float8[], %s::smallint[]) AS x (i, v, f)",
            [new, ids, values, flags],
        )
        for column in ("ts", "prev_ts"):
            conn.execute(
                f"UPDATE series_latest SET {column} = %s, updated_at = now() WHERE series_id = ANY(%s) AND {column} = %s",
                [new, series, old],
            )


def _write(conn: Conn, source: str, target: pd.DataFrame, back: bool) -> bool:
    """The table on the disk, replaced whole, and its line in the ledger; false if it is as it should be."""
    path = common.out_path(source, TABLE)
    if path.exists() and pd.read_parquet(path)["timestamp"].isin(target["timestamp"]).all():
        written = False
    else:
        copy = folder() / f"{source}_{TABLE}.parquet"
        if not back and path.exists() and not copy.exists():
            copy.parent.mkdir(parents=True, exist_ok=True)
            part = copy.with_name(copy.name + ".part")
            shutil.copy2(path, part)
            part.replace(copy)
        part = path.with_name(path.name + ".part")
        target.to_parquet(part, index=False)
        part.replace(path)
        written = True
    if fault:
        fault("file")
    loader.load_file(path, source, conn=conn, overwrite=False)  # its line in the ledger; no value is new
    if written:  # only now, or the loader would load it beside this
        common.record_retrieval(source, path, chunk=TABLE, kind="derived", df=target)
    return written


def run(word: str, conn: Conn | None = None) -> dict[str, Any]:
    back, out = word == "back", {}
    with db.steps(conn) as c:
        tables = {s: _wanted(s, back) for s in SOURCES}
        plans = {s: _plan(c, s, tables[s], back) for s in SOURCES}  # all are looked at before one is touched
        for source, (said, moves) in plans.items():
            out[source] = said
            if word == "check":
                continue
            put = _midnight if back else _label
            for old in sorted(moves):
                _move(c, old, put(_day(old)), moves[old])
                if fault:
                    fault("day")
            now, left = _plan(c, source, tables[source], back)
            if left or now["values"] != said["values"] or now["flags"] != said["flags"]:
                raise RuntimeError(f"{source} is not as it should be after the move, its files are as they were: {now}")
            said["spans"] = loader.exact_counts(source, c)
            said["file_written"] = _write(c, source, tables[source], back)
            log.info("%s: %d samples moved, of %d days", source, said["to_move"], said["days"])
    return {"done": word, **out}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m soca_fm.store.river_day_repair", description=(__doc__ or "").split("\n")[0]
    )
    p.add_argument("word", choices=["check", "apply", "back"])
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        result = run(a.word)
    except Refused as e:
        print(f"refused, nothing was changed: {e}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
