"""Wind of ARSO's half-hourly archive that was not measured, marked ``invalid`` in the store and in the files. For one time.

The archive has a gust of 999 m/s where there was none, and at some stations a mean wind that contains it; at three
stations the gusts of some weeks are false, one had a dead sensor, and single gusts are false (``listed``, counted by
themselves). ``arso_meteo.mark_wind`` marks them in every table that is fetched from now on.
This is for those that are there already; no value is changed and none goes, and ARSO is not asked.

    python -m soca_fm.store.gust_marks           what would be marked; writes nothing
    python -m soca_fm.store.gust_marks --apply   marks it; a run that was stopped is started again the same way

It can be run again when tables have come that were fetched by older code; the loader must have taken them first. First
the store, each day in a transaction of its own, and then the files (why: ``well_level_marks``). The means of the days
that were marked are made again by the job of the night, or at once:

    python -m soca_fm.store.stale --minutes 180 --rows 1000000000
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd

from soca_fm.ingest import arso_meteo, common
from soca_fm.ingest._arso_wrong import _keep_the_day

from . import db, loader
from .flags import INVALID
from .well_level_marks import Conn, Refused, _marked

Days = dict[dt.date, list[tuple[int, dt.datetime, float]]]
WIND = ("veter_max_hitrost", "veter_hitrost")

# For tests: called after the transaction of a day and after a file.
fault: Callable[[str], None] | None = None


def _tables() -> tuple[list[Path], pd.DataFrame]:
    """The files that lack some marks, and all values that are to be marked."""
    todo, wrong = [], []
    for path in sorted(common.source_dir(arso_meteo.NAME).glob("halfhourly_*.parquet")):
        if not path.stat().st_size:  # a mark that there is nothing
            continue
        station = path.name.split("_")[1]
        keys = [f"arso:meteo:halfhourly:{station}:{v}" for v in WIND]
        old = pd.read_parquet(path, filters=[("series_id", "in", keys)]).reset_index(drop=True)
        new = arso_meteo.mark_wind(old)
        if _marked(new).any():
            wrong.append(new[_marked(new)])
        if not _marked(new).equals(_marked(old)):
            todo.append(path)
    columns = ["series_id", "timestamp", "value"]
    return todo, pd.concat(wrong).drop_duplicates(columns[:2]) if wrong else pd.DataFrame(columns=columns)


def _stored(conn: Conn, wrong: pd.DataFrame) -> Days:
    """{day: (series, time, value)} of those that the store has without the mark."""
    found = conn.execute("SELECT key, series_id FROM series WHERE key = ANY(%s)", [sorted(set(wrong["series_id"]))])
    ids = {key: int(i) for key, i in found}
    days: Days = {}
    differ = 0
    at = pd.to_datetime(wrong["timestamp"], utc=True)
    for day, part in wrong.assign(timestamp=at).groupby(at.dt.date):
        start = dt.datetime.combine(day, dt.time(), dt.UTC)
        have = {
            (int(i), ts): (value, flag)
            for i, ts, value, flag in conn.execute(
                "SELECT series_id, ts, value, flag FROM obs WHERE series_id = ANY(%s) AND ts >= %s AND ts < %s",
                [[ids[k] for k in set(part["series_id"]) if k in ids], start, start + dt.timedelta(days=1)],
            )
        }
        for key, ts, value in zip(part["series_id"], part["timestamp"], part["value"], strict=True):
            row = (ids.get(key, -1), ts.to_pydatetime())
            there = have.get(row)
            if there is None or there[0] != value:
                differ += 1
            elif there[1] != INVALID:
                days.setdefault(day, []).append((*row, value))
    if differ:
        raise Refused(f"{differ} of {len(wrong)} values are not in the store as they are in the files")
    return days


def _listed(wrong: pd.DataFrame, days: Days, conn: Conn) -> dict[str, Any]:
    """Of the list of single false gusts: how many are there, how many lack the mark, and which are not there as listed."""
    single = arso_meteo.single_gusts()
    there = set(zip(wrong["series_id"], pd.to_datetime(wrong["timestamp"], utc=True), strict=True))
    found = conn.execute("SELECT key, series_id FROM series WHERE key = ANY(%s)", [sorted(set(single["series_id"]))])
    ids = {key: int(i) for key, i in found}
    bare = {(i, ts) for part in days.values() for i, ts, _ in part}
    return {
        "values": len(single),
        "to_mark": sum((ids.get(g.series_id), g.timestamp.to_pydatetime()) in bare for g in single.itertuples()),
        "not_found": [f"{g.station} {g.time}" for g in single.itertuples() if (g.series_id, g.timestamp) not in there],
    }


def run(apply: bool = False, conn: Conn | None = None) -> dict[str, Any]:
    files, wrong = _tables()
    with db.use(conn) as c:
        days = _stored(c, wrong)
        kinds = Counter(":".join(key.split(":")[3:]) for key in wrong["series_id"])
        out: dict[str, Any] = {
            "applied": apply,
            "values": len(wrong),
            "by_station": dict(sorted(kinds.items())),
            "to_mark": sum(map(len, days.values())),
            "days": len(days),
            "months": len({(d.year, d.month) for d in days}),
            "files": len(files),
            "listed": _listed(wrong, days, c),
        }
        if not apply:
            return out
        for day in sorted(days):
            series, times, values = (list(x) for x in zip(*days[day], strict=True))
            with c.transaction():
                c.execute("SET LOCAL timescaledb.max_tuples_decompressed_per_dml_transaction = 0")
                c.execute(loader._FLAGS_SET, [series, times, values, [INVALID] * len(series)])
            if fault:
                fault("day")
        changed = 0
        for path in files:
            name = path.name.split(".")[0]
            table = arso_meteo.mark_wind(pd.read_parquet(path).reset_index(drop=True))
            _keep_the_day(name, dt.date.fromtimestamp(path.stat().st_mtime))
            saved = common.save_frame(table, arso_meteo.NAME, name)
            assert saved is not None
            changed += loader.load_file(saved, arso_meteo.NAME, conn=c).rows_loaded  # its line, and the newest value
            if fault:
                fault("file")
        out["written_by_loader"] = changed  # 0: all marks were there already
        out["left"] = sum(map(len, _stored(c, wrong).values()))
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m soca_fm.store.gust_marks", description=(__doc__ or "").split("\n")[0])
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
