"""Rain of a station of ``posocje`` that had nothing else to say is marked ``invalid``; no value is dropped or changed.

A station whose instruments are lost may go on sending the time and a rain of 0: it then looks dry. Such rain was stored
until the parser left it out. This command is for what came before that. It may be repeated, and changes nothing then::

    python -m soca_fm.ingest._posocje_rain --dry     how many values would be marked, per series
    python -m soca_fm.ingest._posocje_rain           marks them

It reads the pages that we kept, and asks the site for nothing. The rain of a page stands at the time of the reading
**before** it, which may have been a good one, so it is found by the page that it came from (``fetched``) and not by what
stands beside it. Only the tables of finished days are marked; the loader takes a table that changed by itself. Run it
when the last day with such rain is finished, and not around midnight UTC, when the poller writes the table of the day.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import logging
from pathlib import Path

import pandas as pd

from .common import out_path, save_frame, source_dir
from .posocje import COLUMNS, NAME, number

RAIN = COLUMNS.index("Dež")
OTHERS = [
    COLUMNS.index(c) for c in ("Temperatura", "Rosišče", "Veter povp.", "Veter sunek", "Smer vetra", "Zračni tlak")
]


def only_rain(rows: dict[str, list[str]]) -> list[str]:
    """The stations of a page whose reading has rain and nothing else that is measured."""
    return [s for s, c in rows.items() if number(c[RAIN]) is not None and all(number(c[i]) is None for i in OTHERS)]


def pages() -> dict[str, dict[pd.Timestamp, list[str]]]:
    """{UTC day: {when a page was fetched: its stations with rain only}}, of the pages that have some."""
    out: dict[str, dict[pd.Timestamp, list[str]]] = {}
    for p in sorted((source_dir(NAME) / "files").glob("*/overview_*.gz")):
        if found := only_rain(json.loads(gzip.decompress(p.read_bytes()))["rows"]):
            stamp = p.name.split(".")[0].split("_")[1]
            fetched = pd.Timestamp(dt.datetime.strptime(stamp, "%Y%m%dT%H%M%S"), tz="UTC")
            out.setdefault(p.parent.name, {})[fetched] = found
    return out


def mark_stored(dry: bool = False) -> tuple[dict[str, int], list[str]]:
    """Mark the tables of the finished days. Returns {series: values newly marked} and the days without a table yet."""
    found: dict[str, int] = {}
    waiting = []
    for day, of_day in pages().items():
        path = out_path(NAME, f"overview_{day}")
        if not path.exists():
            waiting.append(day)
            continue
        table = pd.read_parquet(path)
        wrong = pd.MultiIndex.from_frame(table[["series_id", "fetched"]]).isin(
            [(f"{NAME}:{s}:rain_mm", at) for at, stations in of_day.items() for s in stations]
        )
        flags = table["quality_flag"] if "quality_flag" in table else pd.Series(None, index=table.index, dtype=object)
        new = wrong & flags.ne("invalid")
        for key, n in table.loc[new, "series_id"].value_counts().items():
            found[str(key)] = found.get(str(key), 0) + int(n)
        if new.any() and not dry:
            save_frame(table.assign(quality_flag=flags.astype(object).mask(new, "invalid")), NAME, Path(path).stem)
    return dict(sorted(found.items())), waiting


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m soca_fm.ingest._posocje_rain", description=(__doc__ or "").split("\n")[0]
    )
    p.add_argument("--dry", action="store_true", help="only say what would be marked")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    found, waiting = mark_stored(a.dry)
    said = {"written": not a.dry, "values": sum(found.values()), "series": found, "days_not_finished": waiting}
    print(json.dumps(said, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
