"""Rivers in southern Austria, live: the gauges of the Hydrographic Service in the basins of the Drava and Mura.

API: OGC API Features of eHYD, collection "Pegel Aktuell" (GeoJSON, no auth), named on data.gv.at as the
  service of the open data set "Aktuelle Pegelstände Österreich". The Drava to Lavamünd, a few km above
  the border, with the Isel, Möll, Lieser, Gail, Gailitz (the Slizza below Tarvisio), Gurk and Lavant, the
  Vellach, the Mura to Mureck on the border with the Mürz, Kainach and Sulm, and seven lakes.

One answer holds the newest reading of every gauge and nothing older. The gauges read every 15 minutes, but
the service got them about once an hour when this was written (2026-12-22): the newest readings were 45 to
90 minutes old and then moved on by an hour. So about one reading an hour is seen here. It is asked every
15 minutes, about 5 kB, to have a reading soon. This service does not give again what was missed.

A river gauge gives its discharge, a lake its level above the gauge's own zero. Raw data, not checked by the
publisher: discharge is computed from the level with a provisional rating curve. Power plants regulate the
Drava, the Möll and the Mura: the flow changes without rain too.

The time of a reading carries its offset in the feed; it is stored as UTC.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any, ClassVar

import pandas as pd

from .common import RateLimiter, get_session
from .contract import Connector, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec, Poller

NAME = "ehyd"
DOMAIN = "hydro"
DESCRIPTION = "Rivers and lakes in southern Austria (eHYD): discharge of the Drava, Mura and tributaries, live"
AUTH = None
API = "https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1/collections/i000501:pegel_aktuell/items"
PROVENANCE = dict(
    publisher="Bundesministerium für Land- und Forstwirtschaft, Klima- und Umweltschutz, Regionen und "
    "Wasserwirtschaft (BMLUK), Abteilung Wasserhaushalt; Hydrographische Dienste der Länder",
    landing="https://ehyd.gv.at/",
    endpoints=[API],
    docs="https://ehyd.gv.at/assets/documents/Aktuelle_Daten.pdf",
    licence="CC BY 4.0, stated on data.gv.at for the data set 'Aktuelle Pegelstände Österreich'",
    licence_short="CC BY 4.0",
    licence_url="https://creativecommons.org/licenses/by/4.0/",
    attribution="Datenquelle: BMLUK, eHYD - https://ehyd.gv.at",
    notes="Unchecked raw data; the publisher gives no warranty.",
    watch=[],
    checked="2026-12-22",
)

BBOX = "12.3,46.3,16.1,47.6"  # lon, lat, lon, lat: the two basins south of the main ridge
LIMIT = 500  # gauges in one answer; the box holds 85
# The first three digits of a gauge's number say the river basin. 211 also has the Raab and its
# tributaries, which flow to Hungary; the last four are gauges of the two basins with other numbers.
BASINS = ("211", "212", "213", "217")
RAAB = {211011, 211029, 211706}
OTHERS = {203794, 203976, 231092}  # the Mura in Salzburg, the Drava at Lienz
SLOVENE = {"Drau": "Drava", "Mur": "Mura", "Gail": "Zilja", "Gailitz": "Ziljica"}  # rivers known here by another name
# (parameter, unit) -> (variable, unit, label)
VARS: dict[tuple[str, str], tuple[str, str, str]] = {
    ("Q", "m³/s"): ("discharge_m3s", "m3/s", "Discharge"),
    ("W", "cm"): ("water_level_cm", "cm", "Water level above gauge zero"),
}
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "live",
            mode="poll",
            every=dt.timedelta(minutes=15),
            job=NAME,
            args="live",
            title="Rivers in southern Austria",
            feed_limit=dt.timedelta(hours=3),
        )
    ],
)
COLUMNS = ["series_id", "timestamp", "value"]
log = logging.getLogger(__name__)


def wanted(number: int) -> bool:
    return number in OTHERS or (str(number)[:3] in BASINS and number not in RAAB)


def parse(answer: dict) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    """The API's answer -> tidy frame and the records of the series in it."""
    if answer["numberReturned"] < answer["numberMatched"]:
        raise ValueError(f"only {answer['numberReturned']} of {answer['numberMatched']} gauges in the answer")
    rows, metas = [], []
    for f in answer["features"]:
        p = f["properties"]
        number = int(p["hzbnr"])
        if not wanted(number) or p["wert"] is None or not p["zeitpunkt"]:
            continue
        found = VARS.get((p["parameter"], p["einheit"]))
        if found is None:
            raise ValueError(f"gauge {number}: {p['parameter']!r} in {p['einheit']!r} is not known")
        variable, unit, label = found
        key = f"{NAME}:{number}:{variable}"
        rows.append((key, p["zeitpunkt"], float(p["wert"])))
        lon, lat = f["geometry"]["coordinates"][:2]
        river = p["gewaesser"]
        metas.append(
            SeriesMeta(
                key,
                domain=DOMAIN,
                station_id=str(number),
                station_name=p["messstelle"],
                variable=variable,
                unit=unit,
                statistic="instant",
                time_label="instant",
                time_source="feed",
                lat=lat,
                lon=lon,
                extra={
                    "label": label,
                    "country": "AT",
                    "kind": "surface",
                    "covariate_type": "past",
                    "river": f"{river} ({SLOVENE[river]})" if river in SLOVENE else river,
                    "operator": p["hydrodienst"],
                    "timestamp_note": "UTC, the publisher's own time of reading; not checked",
                },
            )
        )
    df = pd.DataFrame(rows, columns=COLUMNS)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, format="ISO8601")
    return df, metas


class Gauges(Poller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {"live": FeedSpec(every=dt.timedelta(minutes=15))}

    def __init__(self, session=None):
        self.session, self.limiter = session, RateLimiter(1.0)
        self.seen: dict[str, Any] = {}

    def fetch(self, feed: str) -> bytes:
        self.session = self.session or get_session()
        r = fetch(
            self.session,
            API,
            params={"f": "json", "bbox": BBOX, "limit": LIMIT},
            attempts=2,
            backoff=10,
            limiter=self.limiter,
            timeout=60,
        )
        r.raise_for_status()
        return r.content

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        """Only the readings that the last poll did not have: most answers repeat the one before."""
        df, metas = parse(json.loads(payload))
        now = {r.series_id: (r.timestamp, r.value) for r in df.itertuples()}
        new = [self.seen.get(k) != v for k, v in now.items()]
        self.seen = now
        return df[new].reset_index(drop=True), metas


def run(product: str, opts: Options) -> list[str]:
    if opts.dry_run:
        return []
    poller = Gauges()
    if not opts.once:
        poller.run()  # for ever
    stats = poller.run(once=True)
    if stats and all(n < 0 for n in stats.values()):
        raise RuntimeError("the API could not be read")
    return [f"_polls/{k}" for k, n in stats.items() if n > 0]
