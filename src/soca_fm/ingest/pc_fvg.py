"""Rivers and sea just across the Italian border: the gauges of Friuli Venezia Giulia's civil protection.

API: https://monitor.protezionecivile.fvg.it/api (JSON, no auth, described at /api/apidocs/index.html).
  The Soča below the border (Gorizia, Gradisca, Pieris, Turriaco), the Vipava at Savogna d'Isonzo, the
  Natisone (Nadiža), the Judrio (Idrija), the Fella and the Slizza near Tarvisio, and the tide gauges from
  Grado to Muggia. The API names no river: a gauge named after a place need not stand on its largest river.

  gauges   every 15 minutes: water level, discharge, water temperature, sea level
  waves    every hour: the two wave buoys off Grado; half-hourly at best, with holes of hours, and the
           newest reading was two hours old when this was written

The terms of use allow neither bulk downloads nor very frequent requests. So only what is new is asked
for: the time since the last good poll and an overlap for stations that report late, for the box around
the border alone (about 30 kB a poll, 3 MB a day). After an outage at most ``CATCH_UP`` is asked for.
There is no product for the history: the site keeps about 14 months, and a series is given on request.

Automatic readings, published without validation. Times are UTC. A river's level is above the zero of
its own gauge. Sea level is above the Italian height datum (IGM), not above the zero of Koper's gauge:
the two are different quantities here. A tide gauge's level above its local zero is left out.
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

NAME = "pc_fvg"
DOMAIN = "hydro"
DESCRIPTION = "Rivers and sea across the Italian border (Isonzo/Soča, Natisone, Trieste): level, discharge, waves"
AUTH = None
API = "https://monitor.protezionecivile.fvg.it/api"
PROVENANCE = dict(
    publisher="Protezione Civile della Regione Autonoma Friuli Venezia Giulia",
    landing="https://monitor.protezionecivile.fvg.it/",
    endpoints=[f"{API}/stations", f"{API}/sensors/<sensor>/measures"],
    docs=f"{API}/apidocs/index.html",
    licence="CC BY 4.0, stated in the site's terms of use and in the description of the API; the terms allow no "
    "bulk download and no very frequent requests",
    licence_short="CC BY 4.0",
    licence_url="https://creativecommons.org/licenses/by/4.0/",
    attribution="Fonte: Protezione Civile della Regione Friuli Venezia Giulia",
    notes="Automatic readings without validation; the publisher gives no warranty. Changed here: metres to "
    "centimetres. Older series are given by the publisher on request.",
    watch=[],
    checked="2026-12-22",
)

BOX = {"min_lon": 13.2, "max_lon": 14.0, "min_lat": 45.5, "max_lat": 46.6}
PAGE = 10000  # the API's own limit of values in one answer
MAX_PAGES = 5
CATCH_UP = pd.Timedelta(days=2)
LEVEL, DISCHARGE, TEMPERATURE, SEA_LEVEL = 24, 27, 22, 86
# sensor -> (variable, unit, factor, label)
VARS: dict[int, tuple[str, str, float, str]] = {
    LEVEL: ("water_level_cm", "cm", 100, "Water level above gauge zero"),
    DISCHARGE: ("discharge_m3s", "m3/s", 1, "Discharge"),
    TEMPERATURE: ("water_temp_c", "°C", 1, "Water temperature"),
    SEA_LEVEL: ("sea_level_igm_cm", "cm", 100, "Sea level above the Italian height datum (IGM)"),
    50: ("wave_height_mean_m", "m", 1, "Mean wave height"),
    51: ("wave_height_max_m", "m", 1, "Maximum wave height"),
    79: ("wave_period_mean_s", "s", 1, "Mean wave period"),
    80: ("wave_dir_mean_deg", "°", 1, "Mean wave direction"),
}
SENSORS = {"gauges": (LEVEL, DISCHARGE, TEMPERATURE, SEA_LEVEL), "waves": (50, 51, 79, 80)}
OVERLAP = {"gauges": pd.Timedelta(hours=1), "waves": pd.Timedelta(hours=4)}  # how late a reading may come
# tide gauges, sea thermometers and buoys; any other station with a sea level or waves counts as one too
SEA = {68, 92, 212, 502, 533, 575, 576, 626, 644}
# buoys and gauges in the sea or the mouths of the lagoon that are not in SEA, by the whole list of stations of
# 2026-12-24. Mambo 1 and Porto Buso had series before this was seen, and keys are never renamed: so these keep the keys of
# a river gauge, and are "sea" by their kind (``registry.normalise`` reads this too, for those that are silent now)
COAST = {
    501,  # Isonzo Boa Meteo
    574,  # Boa Paloma
    577,  # Bocca di Primero - DWRG3
    578,  # Grado Boa Meteo
    633,  # SGRI Porto Buso
    639,  # Mambo 1
    640,  # Mambo 2
    641,  # Mambo 3
}
# the river a gauge stands on: the named river within 250 m of it in OpenStreetMap (2026-12-22)
RIVERS = {
    35: "Natisone (Nadiža)",
    66: "Isonzo (Soča)",
    67: "Isonzo (Soča)",
    86: "Natisone (Nadiža)",
    115: "Isonzo (Soča)",
    165: "Vipacco (Vipava)",
    192: "Isonzo (Soča)",
    571: "Slizza",
    572: "Rio del Lago",
    589: "Isonzo (Soča)",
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
            title="Rivers and sea across the Italian border",
            feeds={"gauges": dt.timedelta(hours=2), "waves": dt.timedelta(hours=12)},
        )
    ],
)
COLUMNS = ["series_id", "timestamp", "value"]
log = logging.getLogger(__name__)


def series_of(station: int, sensor: int, sea: bool) -> tuple[str, str] | None:
    """(series key, variable), or None for a tide gauge's level above its local zero."""
    if sea and sensor == LEVEL:
        return None
    variable = "sea_temp_c" if sea and sensor == TEMPERATURE else VARS[sensor][0]
    return f"{NAME}:{station}:{variable}", variable


def parse_measures(measures: list[dict], stations: dict[int, dict]) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    """The API's measures -> tidy frame and the records of the series in it."""
    sea = SEA | {m["station_id"] for m in measures if m["sensor_id"] in (SEA_LEVEL, *SENSORS["waves"])}
    rows, metas = [], {}
    for m in measures:
        station, sensor = m["station_id"], m["sensor_id"]
        if sensor not in VARS or m.get("value") is None:
            continue
        found = series_of(station, sensor, station in sea)
        if found is None:
            continue
        key, variable = found
        _, unit, factor, label = VARS[sensor]
        rows.append((key, m["dt"], round(float(m["value"]) * factor, 3)))
        if key not in metas:
            s = stations.get(station) or {}
            metas[key] = SeriesMeta(
                key,
                domain=DOMAIN,
                station_id=str(station),
                station_name=s.get("name"),
                variable=variable,
                unit=unit,
                statistic="instant",
                time_label="instant",
                time_source="feed",
                lat=m["lat"],
                lon=m["lon"],
                extra={
                    "label": "Sea temperature" if variable == "sea_temp_c" else label,
                    "elevation": s.get("alt"),
                    "country": "IT",
                    "kind": "sea" if station in sea | COAST else "surface",
                    "covariate_type": "past",
                    **({"river": RIVERS[station]} if station in RIVERS else {}),
                    "timestamp_note": "UTC, the publisher's own time of reading; not validated",
                },
            )
    df = pd.DataFrame(rows, columns=COLUMNS)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, format="%Y-%m-%d %H:%M:%S")
    return df, list(metas.values())


class Gauges(Poller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {
        "gauges": FeedSpec(every=dt.timedelta(minutes=15)),
        "waves": FeedSpec(every=dt.timedelta(hours=1)),
    }

    def __init__(self, session=None):
        self.session, self.limiter = session, RateLimiter(1.0)
        self.stations: dict[int, dict] = {}
        self.stations_on: dt.date | None = None

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict:
        self.session = self.session or get_session()
        r = fetch(self.session, f"{API}{path}", params=params, attempts=2, backoff=10, limiter=self.limiter, timeout=60)
        r.raise_for_status()
        answer = r.json()
        if answer.get("result") != "OK":
            raise ValueError(f"{path}: the API answers {answer.get('result')!r}")
        return answer

    def since(self, feed: str) -> pd.Timestamp:
        """From when to ask: the last good poll less the overlap, at most ``CATCH_UP`` back."""
        now = self.now()
        got = self.load_state()["feeds"].get(feed, {}).get("got")
        last = pd.Timestamp(got, unit="s", tz="UTC") if got else now
        return max(min(last, now) - OVERLAP[feed], now - CATCH_UP)

    def _names(self) -> dict[int, dict]:
        """The stations' names and altitudes, asked for once a day (39 kB)."""
        today = self.now().date()
        if self.stations_on != today:
            self.stations = {s["id"]: s for s in self._get("/stations")["stations"]}
            self.stations_on = today
        return self.stations

    def fetch(self, feed: str) -> bytes:
        self._names()
        start, out = self.since(feed), []
        for sensor in SENSORS[feed]:
            for page in range(MAX_PAGES):
                q = {"from": f"{start:%Y-%m-%d %H:%M:%S}", "last": PAGE, "offset": page * PAGE, **BOX}
                got = self._get(f"/sensors/{sensor}/measures", q)["measures"]
                out += got
                if len(got) < PAGE:
                    break
            else:
                log.warning("[%s] sensor %d: more than %d pages, the rest is left out", NAME, sensor, MAX_PAGES)
        return json.dumps(out).encode()

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        return parse_measures(json.loads(payload), self.stations)


def run(product: str, opts: Options) -> list[str]:
    if opts.dry_run:
        return []
    feeds = opts.items(list(SENSORS))
    poller = Gauges()
    if not opts.once:
        poller.run(feeds)  # for ever
    stats = poller.run(feeds, once=True)
    if stats and all(n < 0 for n in stats.values()):
        raise RuntimeError("the API could not be read")
    return [f"_polls/{k}" for k, n in stats.items() if n > 0]
