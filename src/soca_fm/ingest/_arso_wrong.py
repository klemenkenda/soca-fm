"""Ten values of ARSO's archive that cannot be right are marked ``invalid``; no value is dropped or changed.

They came like this from ARSO. This command is for one time, and it is no rule for others. It may be repeated, and
changes nothing then::

    python -m soca_fm.ingest._arso_wrong --dry     what would be marked
    python -m soca_fm.ingest._arso_wrong           marks it

It asks ARSO for nothing. A value is marked only where station, date and value are those of the list: one that ARSO has
corrected since is left alone, and is said under ``not_found``. The loader takes a table that changed by itself.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging

import pandas as pd

from . import chunks
from .arso_meteo import NAME, SETTLE
from .common import out_path, save_frame, source_dir

# (dataset, station, variable, date, value)
WRONG = [
    # Bled: the mean of the daily maxima far below the mean temperature, in June too; the stations around had 19 to 24 °C
    ("monthly", "944", "tmax", "1948-06-01", -11.6),
    ("monthly", "944", "tmax", "1948-07-01", -10.7),
    ("monthly", "944", "tmax", "1948-11-01", -25.0),
    ("monthly", "944", "tmax", "1949-04-01", -15.1),
    ("monthly", "944", "tmax", "1949-11-01", -24.9),
    ("monthly", "944", "tmax", "1950-11-01", -24.1),
    # cloud above 100 % on a day, and ARSO's mean of that month, which contains it (without the day: about 42 and 72)
    ("daily", "2214", "oblacnost", "2021-07-29", 700.0),
    ("monthly", "2214", "oblacnost", "2021-07-01", 63.0),
    ("daily", "1735", "oblacnost", "2026-02-21", 167.0),
    ("monthly", "1735", "oblacnost", "2026-02-01", 75.0),
]


def mark_stored(dry: bool = False) -> tuple[list[str], list[str]]:
    """Mark the tables. Returns the values newly marked and those that are not there as listed."""
    found, missing = [], []
    files: dict[str, list[tuple[str, str, float]]] = {}
    for dataset, station, var, day, value in WRONG:
        files.setdefault(f"{dataset}_{station}_{day[:4]}", []).append(
            (f"arso:meteo:{dataset}:{station}:{var}", day, value)
        )
    for name, wrong in files.items():
        path = out_path(NAME, name)
        if not path.exists():
            missing += [f"{key} {day}" for key, day, _ in wrong]
            continue
        table = pd.read_parquet(path)
        flags = table["quality_flag"] if "quality_flag" in table else pd.Series(None, index=table.index, dtype=object)
        times = pd.to_datetime(table["timestamp"], utc=True)
        new = pd.Series(False, index=table.index)
        for key, day, value in wrong:
            hit = table["series_id"].eq(key) & times.eq(pd.Timestamp(day, tz="UTC")) & table["value"].eq(value)
            if not hit.any():
                missing.append(f"{key} {day}")
            elif flags[hit].ne("invalid").any():
                found.append(f"{key} {day}")
                new |= hit
        if new.any() and not dry:
            _keep_the_day(name, dt.date.fromtimestamp(path.stat().st_mtime))
            save_frame(table.assign(quality_flag=flags.astype(object).mask(new, "invalid")), NAME, name)
    return found, missing


def _keep_the_day(name: str, day: dt.date) -> None:
    """The table is written again, but not fetched again: without this, the archive could take a year still open for whole."""
    if not (source_dir(NAME) / "_written" / chunks.safe(name)).exists():
        chunks.note_fetched(NAME, chunks.Chunk(name, end=dt.date(int(name[-4:]), 12, 31), settle=SETTLE), day)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m soca_fm.ingest._arso_wrong", description=(__doc__ or "").split("\n")[0])
    p.add_argument("--dry", action="store_true", help="only say what would be marked")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    found, missing = mark_stored(a.dry)
    print(json.dumps({"written": not a.dry, "values": len(found), "marked": found, "not_found": missing}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
