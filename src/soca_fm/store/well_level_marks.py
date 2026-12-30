"""The levels of wells at 0 m above the sea and below, marked ``invalid`` in the store and in the files. Used once.

ARSO's archive has a 0 where nothing was measured, at wells that otherwise stand at 14 to 380 m; two wells have nothing
above 0 at all. ``arso_hydro.mark_levels`` marks them in every table that is fetched from now on. This is for those that
are there already; no value is changed and none goes, and ARSO is not asked.

    python -m soca_fm.store.well_level_marks           what would be marked; writes nothing
    python -m soca_fm.store.well_level_marks --apply   marks it; a run that was stopped is started again the same way

First the store, each day in a transaction of its own, and then the files. The other way round the loader would mark a well
in one transaction, and the means of all series over all its years would be made again. The means of the days that were
marked are made again by the job of the night, or at once:

    python -m soca_fm.store.stale --minutes 180 --rows 1000000000
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from collections.abc import Callable
from typing import Any

import pandas as pd
import psycopg

from soca_fm.ingest import arso_hydro, common

from . import db, loader
from .flags import INVALID

log = logging.getLogger("soca_fm.store.well_level_marks")
Conn = psycopg.Connection[Any]

# For tests: called after the transaction of a day and after a file.
fault: Callable[[str], None] | None = None


class Refused(Exception):
    """The store does not hold what the files hold; nothing was changed."""


def _marked(table: pd.DataFrame) -> pd.Series:
    return table["quality_flag"].eq("invalid") if "quality_flag" in table else pd.Series(False, index=table.index)


def _tables() -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """{name: the table with its marks} of the files that lack some, and all values that are to be marked."""
    todo, wrong = {}, []
    for path in sorted(common.source_dir(arso_hydro.NAME).glob("archive_ground_*.parquet")):
        old = pd.read_parquet(path)
        new = arso_hydro.mark_levels(old)
        if _marked(new).any():
            wrong.append(new[_marked(new)])
        if not _marked(new).equals(_marked(old)):
            todo[path.name.split(".")[0]] = new
    return todo, pd.concat(wrong) if wrong else pd.DataFrame(columns=["series_id", "timestamp", "value"])


def _stored(conn: Conn, wrong: pd.DataFrame) -> dict[dt.datetime, list[tuple[int, float]]]:
    """{day: (series, value)} of those that the store has without the mark."""
    ids = {
        key: int(i)
        for key, i in conn.execute(
            "SELECT key, series_id FROM series WHERE key = ANY(%s)", [sorted(set(wrong["series_id"]))]
        )
    }
    have = {
        (int(i), ts): (value, flag)
        for i, ts, value, flag in conn.execute(
            "SELECT series_id, ts, value, flag FROM obs WHERE series_id = ANY(%s) AND value <= 0", [list(ids.values())]
        )
    }
    days: dict[dt.datetime, list[tuple[int, float]]] = {}
    differ = 0
    for key, ts, value in zip(wrong["series_id"], wrong["timestamp"], wrong["value"], strict=True):
        at = pd.Timestamp(ts).to_pydatetime()
        found = have.get((ids.get(key, -1), at))
        if found is None or found[0] != value:
            differ += 1
        elif found[1] != INVALID:
            days.setdefault(at, []).append((ids[key], value))
    if differ:
        raise Refused(f"{differ} of {len(wrong)} values are not in the store as they are in the files")
    return days


def run(apply: bool = False, conn: Conn | None = None) -> dict[str, Any]:
    tables, wrong = _tables()
    with db.use(conn) as c:
        days = _stored(c, wrong)
        out: dict[str, Any] = {
            "applied": apply,
            "values": len(wrong),
            "wells": int(wrong["series_id"].nunique()),
            "to_mark": sum(map(len, days.values())),
            "days": len(days),
            "months": len({(d.year, d.month) for d in days}),
            "files": len(tables),
        }
        if not apply:
            return out
        for day in sorted(days):
            series, values = (list(x) for x in zip(*days[day], strict=True))
            with c.transaction():
                c.execute("SET LOCAL timescaledb.max_tuples_decompressed_per_dml_transaction = 0")
                c.execute(loader._FLAGS_SET, [series, [day] * len(series), values, [INVALID] * len(series)])
            if fault:
                fault("day")
        changed = 0
        for name, table in tables.items():
            path = common.save_frame(table, arso_hydro.NAME, name)
            assert path is not None
            changed += loader.load_file(path, arso_hydro.NAME, conn=c).rows_loaded  # its line, and the newest value
            if fault:
                fault("file")
        out["written_by_loader"] = changed  # 0: all marks were there already
        out["left"] = sum(map(len, _stored(c, wrong).values()))
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m soca_fm.store.well_level_marks", description=(__doc__ or "").split("\n")[0]
    )
    p.add_argument("--apply", action="store_true", help="mark them; without this nothing is written")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    try:
        result = run(a.apply)
    except Refused as e:
        print(f"refused, nothing was changed: {e}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
