"""Values below the limit of the port's instruments, left out until the parser knew them, filled in from the kept pages.

Every page of ``port_koper`` is kept. This command reads them again and adds to the tables of the finished days what is
below detection and is not there yet. No value that is there is changed, and the site is asked for nothing. It may be
repeated, and changes nothing then::

    python -m soca_fm.ingest._port_koper_limits --dry     how many values would be added, per series
    python -m soca_fm.ingest._port_koper_limits           adds them

Run it when the last day of the old parser is finished, and not around midnight UTC, when the poller writes the table of
the day. The loader takes a table that changed by itself.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import logging

import pandas as pd

from .common import out_path, save_frame, source_dir
from .port_koper import BELOW, NAME, parse

KEY = ["series_id", "timestamp"]


def pages() -> dict[str, pd.DataFrame]:
    """{UTC day: the values below detection on the pages fetched that day}, the last reading of each time."""
    found: dict[str, list[pd.DataFrame]] = {}
    for p in sorted((source_dir(NAME) / "files").glob("*/page_*.gz")):
        stamp = p.name.split(".")[0].split("_")[1]
        fetched = pd.Timestamp(dt.datetime.strptime(stamp, "%Y%m%dT%H%M%S"), tz="UTC")
        df, _ = parse(json.loads(gzip.decompress(p.read_bytes())), fetched)
        if df["quality_flag"].eq(BELOW).any():
            found.setdefault(p.parent.name, []).append(df[df["quality_flag"].eq(BELOW)].assign(fetched=fetched))
    return {day: pd.concat(parts).drop_duplicates(KEY, keep="last") for day, parts in found.items()}


def fill(dry: bool = False) -> tuple[dict[str, int], list[str]]:
    """Add them to the tables of the finished days. Returns {series: values added} and the days without a table yet."""
    added: dict[str, int] = {}
    waiting = []
    for day, below in pages().items():
        name = f"page_{day}"
        if not out_path(NAME, name).exists():
            waiting.append(day)
            continue
        table = pd.read_parquet(out_path(NAME, name))
        there = pd.MultiIndex.from_frame(table[KEY])  # also a measured value that the page gave later for the same time
        new = below[~pd.MultiIndex.from_frame(below[KEY]).isin(there)]
        for key, n in new["series_id"].value_counts().items():
            added[str(key)] = added.get(str(key), 0) + int(n)
        if len(new) and not dry:
            save_frame(pd.concat([table, new], ignore_index=True), NAME, name)
    return dict(sorted(added.items())), waiting


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m soca_fm.ingest._port_koper_limits", description=(__doc__ or "").split("\n")[0]
    )
    p.add_argument("--dry", action="store_true", help="only say what would be added")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    added, waiting = fill(a.dry)
    said = {"written": not a.dry, "values": sum(added.values()), "series": added, "days_not_finished": waiting}
    print(json.dumps(said, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
