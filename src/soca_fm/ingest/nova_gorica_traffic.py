"""Traffic in Nova Gorica by the hour: 24 Telraam S2 counters, May 2025 to 20 December 2026. Not live.

Source: the open-data page of the project EnCLOD (University of Ljubljana, Faculty of Architecture, with the
Municipality of Nova Gorica), one CSV per counter, about 5 MB each:

    https://enclod-nova-gorica.github.io/data/<segment>.csv

A job at GitHub wrote them every few hours until 20 December 2026, when GitHub switched it off for want of changes in the
repository. So each file is read once: one that is on disk is never asked for again. The page names 26 counters;
two of them have no file (``NO_FILE``) and are not asked for.

- **The hours are UTC and named by their beginning.** Compared on 24 December 2026 with ``published:telraam_nova_gorica``, the
  counts of the same counters by 15 minutes to April 2026: five counters and four kinds, 19 October to 1 November
  2025 with the change of the clock in it: each of 6,648 hourly counts is the sum of its four quarters.
- **The two are not joined**: one counts by the quarter, the other by the hour, and only the first has a stated licence.
- **In the dark the camera does not tell kinds apart.** What passes is counted as ``night`` and is missing from the other counts,
  so no cars at midnight does not mean an empty road. Such hours have the flag ``dark``.
- ``speed_v85_kmh``: 85 % of the cars drive slower. Missing where too few cars were counted.
- **Flags.** ``suspect``: the counter watched less than half of the hour, and the count is scaled up from that. ``invalid``: more cars
  than such a street can carry in an hour (``MOST_CARS``).
- The page gives the street and number of each counter, which may be somebody's home: only the street is kept here.
"""

from __future__ import annotations

import io
import logging

import pandas as pd

from .chunks import Chunk, run_chunks
from .common import RateLimiter, save_raw, source_dir, write_series_meta
from .contract import Connector, Options, Product
from .http import calm_session, fetch
from .meta import SeriesMeta

NAME = "nova_gorica_traffic"
DOMAIN = "traffic"
DESCRIPTION = "Traffic in Nova Gorica by the hour (24 Telraam counters, project EnCLOD), May 2025 to December 2026"
AUTH = None
BASE = "https://enclod-nova-gorica.github.io/data"
PROVENANCE = dict(
    publisher="University of Ljubljana, Faculty of Architecture, with the Municipality of Nova Gorica (project EnCLOD, Interreg "
    "Central Europe)",
    landing="https://enclod-nova-gorica.github.io/",
    endpoints=[f"{BASE}/<segment>.csv"],
    docs="https://github.com/enclod-nova-gorica/enclod-nova-gorica.github.io",
    licence='None stated: the README says "Open data", and there is no licence file (read on 24 December 2026)',
    licence_short="not stated",
    licence_url="https://github.com/enclod-nova-gorica/enclod-nova-gorica.github.io",
    attribution="EnCLOD, University of Ljubljana, Faculty of Architecture, and Municipality of Nova Gorica; Telraam S2 counters",
    notes="Read once; the page has not been renewed since 20 December 2026.",
    watch=["licence: the author is to be asked (D-212)"],
    checked="2026-12-24",
)

STREETS = {
    "9000008736": "Cankarjeva cesta, Nova Gorica",
    "9000008737": "Erjavčeva ulica, Nova Gorica",
    "9000008738": "Prvomajska ulica, Nova Gorica",
    "9000008740": "Kidričeva ulica, Nova Gorica",
    "9000008741": "Tolminskih puntarjev, Nova Gorica",
    "9000008742": "Ulica 9. korpusa, Nova Gorica",
    "9000008918": "Rejčeva cesta, Nova Gorica",
    "9000008920": "Erjavčeva ulica, Nova Gorica",
    "9000008924": "Delpinova ulica, Nova Gorica",
    "9000008925": "Ulica IX. korpusa, Nova Gorica",
    "9000008931": "Ulica Karla Lavriča, Nova Gorica",
    "9000008933": "Kromberška cesta, Nova Gorica",
    "9000009033": "Vojkova cesta, Solkan",
    "9000009038": "Vipavska cesta, Nova Gorica",
    "9000009039": "Ulica Zorka Jelinčiča, Nova Gorica",
    "9000009062": "Kolodvorska pot, Nova Gorica",
    "9000009063": "Vojkova cesta, Nova Gorica",
    "9000009105": "Prvomajska ulica, Nova Gorica",
    "9000009106": "Soška cesta, Solkan",
    "9000009137": "Kidričeva ulica, Nova Gorica",
    "9000009285": "Skalniška cesta, Solkan",
    "9000009352": "Vojkova cesta, Nova Gorica",
    "9000010038": "Kostanjeviška cesta, Nova Gorica",
    "9000011462": "Vodovodna pot, Nova Gorica",
}
NO_FILE = ("9000009047", "9000010817")  # on the page, but 404 on 24 December 2026
COLUMNS = {  # column of the file -> variable, the names of ``published:telraam_*``
    "car": "car",
    "heavy": "large_vehicle",
    "bike": "bike",
    "pedestrian": "pedestrian",
    "night": "night",
    "v85": "speed_v85_kmh",
}
MOST_CARS = 4000  # an hour; a lane carries about 1,800
PAUSE = 2.0
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("hours", mode="import")],  # once, by hand
    default=("hours",),
)


def plan(product: str, opts: Options) -> list[Chunk]:
    return [Chunk(s, item=s) for s in opts.items(list(STREETS))]


def parse(content: bytes, segment: str) -> pd.DataFrame:
    """One counter's file as (series_id, timestamp, value, quality_flag)."""
    df = pd.read_csv(io.BytesIO(content), encoding="utf-8-sig", usecols=[*COLUMNS, "segment_id", "date", "interval", "uptime"])
    if set(df["segment_id"].astype(str)) != {segment} or set(df["interval"]) != {"hourly"}:
        raise ValueError(f"[{NAME}] {segment}: not the hours of this counter")
    ts = pd.to_datetime(df["date"], utc=True, format="ISO8601")
    if (ts != ts.dt.floor("h")).any() or ts.duplicated().any():
        raise ValueError(f"[{NAME}] {segment}: an hour that is not whole, or one that is there twice")
    flag = pd.Series("", index=df.index)
    flag[df["night"] > 0] = "dark"
    flag[df["uptime"] < 0.5] = "suspect"
    frames = []
    for column, variable in COLUMNS.items():
        of = flag.mask(df["car"] > MOST_CARS, "invalid") if column == "car" else flag
        frames.append(
            pd.DataFrame(
                {
                    "series_id": f"{NAME}:{segment}:{variable}",
                    "timestamp": ts,
                    "value": df[column].astype(float),
                    # the counts of the dark are what they say
                    "quality_flag": of.replace("dark", "") if column == "night" else of,
                }
            )
        )
    return pd.concat(frames, ignore_index=True).dropna(subset=["value"])


def metas(segment: str) -> list[SeriesMeta]:
    out = []
    for variable in COLUMNS.values():
        speed = variable == "speed_v85_kmh"
        out.append(
            SeriesMeta(
                f"{NAME}:{segment}:{variable}",
                domain=DOMAIN,
                station_id=segment,
                station_name=STREETS[segment],
                variable=variable,
                unit="km/h" if speed else "vehicles/interval",
                period="1 hour",
                statistic=None if speed else "sum",
                time_label="period_start",
                time_source="feed",
                extra={"covariate_type": "past", "timestamp_note": "UTC, beginning of the hour"},
            )
        )
    return out


def run(product: str, opts: Options) -> list[str]:
    sess, lim = calm_session(), RateLimiter(PAUSE)

    def one(c: Chunk) -> pd.DataFrame:
        path = source_dir(NAME) / "files" / f"{c.item}.csv"
        if not path.exists():
            r = fetch(sess, f"{BASE}/{c.item}.csv", attempts=1, limiter=lim, timeout=120)
            r.raise_for_status()
            parse(r.content, c.item)  # nothing is kept that is not such a file
            save_raw(r.content, NAME, path.name)
        return parse(path.read_bytes(), c.item)

    def after(c: Chunk, df: pd.DataFrame | None) -> None:
        write_series_meta(NAME, metas(c.item))

    return run_chunks(NAME, plan(product, opts), one, opts, mark_empty=False, after=after)
