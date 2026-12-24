"""Rivers, sea and weather just across the Italian border: the stations of Friuli Venezia Giulia's civil protection.

API: https://monitor.protezionecivile.fvg.it/api (JSON, no auth, described at /api/apidocs/index.html).
  The Soča below the border (Gorizia, Gradisca, Pieris, Turriaco), the Vipava at Savogna d'Isonzo, the
  Natisone (Nadiža), the Judrio (Idrija), the Fella and the Slizza near Tarvisio, and the tide gauges from
  Grado to Muggia. The API names no river: a gauge named after a place need not stand on its largest river.

  gauges   every 15 minutes: water level, discharge, water temperature, sea level
  waves    every hour: the two wave buoys off Grado; half-hourly at best, with holes of hours, and the
           newest reading was two hours old when this was written
  weather  every hour (D-223): rain, temperature, humidity, wind, pressure, radiation, snow and soil at 97
           stations within 20 km of the border. A quantity is left out where a public station of ours has
           it within 3 km. The lists are of 2026-12-24

The terms of use allow neither bulk downloads nor very frequent requests. So only what is new is asked
for: the time since the last good poll and an overlap for stations that report late, for the box around
the border alone (about 30 kB a poll, 3 MB a day). After an outage at most ``CATCH_UP`` is asked for.
There is no product for the history: the site keeps about 14 months, and a series is given on request.

Automatic readings, published without validation. Times are UTC. A river's level is above the zero of
its own gauge. Sea level is above the Italian height datum (IGM), not above the zero of Koper's gauge:
the two are different quantities here. A tide gauge's level above its local zero is left out.

Weather (read and compared on 2026-12-24, with one wet day, 20 December, at seven stations beside ARSO's nearest):
  - The terms expect automatic tools and ask them to avoid extremely frequent access. So the weather is asked for once
    an hour, two hours back, in requests some seconds apart. Values already published did not change later.
  - Rain is the sensor "P" (Pluviometro), which the provider shows on a station's own page; "RR", mostly some per cent
    higher, is kept out there and has no description. A value is what fell in the 15 minutes before its time.
  - Wind is "Vv", the speed as the provider shows it, and not the vector mean "VvVett". At part of the stations the
    values are means of fifteen readings; the provider does not describe the others.
  - Air pressure is that of the station's height, not reduced to the sea.
  - Soil moisture is per cent of volume, stored as a fraction. At Tribil inferiore the sensor at 40 cm gave 0 to 1 %
    between 14 % above and 29 % below: it is left out. A soil moisture of 0 is a fault, and so is an altitude of 0.
  - The mobile experimental station (618) is left out: it has no lasting place, and gave 270 W/m2 of sun at night.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import time
from typing import Any, ClassVar, NamedTuple

import pandas as pd

from .common import RateLimiter, get_session
from .contract import Connector, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec, Poller

NAME = "pc_fvg"
DOMAIN = "hydro"
DESCRIPTION = "Rivers, sea and weather across the Italian border (Isonzo/Soča, Natisone, Trieste)"
AUTH = None
API = "https://monitor.protezionecivile.fvg.it/api"
PROVENANCE = dict(
    publisher="Protezione Civile della Regione Autonoma Friuli Venezia Giulia",
    landing="https://monitor.protezionecivile.fvg.it/",
    endpoints=[f"{API}/stations", f"{API}/sensors/<sensor>/measures", f"{API}/stations/<station>/measures"],
    docs=f"{API}/apidocs/index.html",
    licence="CC BY 4.0, stated in the site's terms of use and in the description of the API; the terms allow no "
    "bulk download and no very frequent requests",
    licence_short="CC BY 4.0",
    licence_url="https://creativecommons.org/licenses/by/4.0/",
    attribution="Fonte: Protezione Civile della Regione Friuli Venezia Giulia",
    notes="Automatic readings without validation; the publisher gives no warranty. Changed here: metres to "
    "centimetres, soil moisture from per cent to a fraction. Older series are given by the publisher on request.",
    watch=[],
    checked="2026-12-24",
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
OVERLAP = {
    "gauges": pd.Timedelta(hours=1),
    "waves": pd.Timedelta(hours=4),
    "weather": pd.Timedelta(hours=1),
}  # how late a reading may come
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


class Weather(NamedTuple):
    variable: str
    unit: str
    label: str
    statistic: str = "instant"
    factor: float = 1


# sensor -> what it is. The means, the sum and the highest value are of the 15 minutes before the time stamp
RAIN, AIR, HUMID, WIND, WAY, GUST, PRESSURE, SUN, SNOW, SOIL_10 = 30, 2, 3, 6, 5, 7, 17, 18, 23, 21
WEATHER: dict[int, Weather] = {
    RAIN: Weather("precipitation_mm", "mm", "Precipitation (15 min)", "sum"),
    AIR: Weather("air_temp_c", "°C", "Air temperature"),
    HUMID: Weather("rh_pct", "%", "Relative humidity"),
    WIND: Weather("wind_speed_ms", "m/s", "Mean wind speed", "mean"),
    WAY: Weather("wind_dir_deg", "°", "Wind direction"),
    GUST: Weather("wind_gust_ms", "m/s", "Wind gust", "max"),
    PRESSURE: Weather("pressure_hpa", "hPa", "Air pressure at station level"),
    SUN: Weather("global_radiation_wm2", "W/m2", "Global solar radiation", "mean"),
    SNOW: Weather("snow_depth_cm", "cm", "Snow depth"),
    **{
        sensor: Weather(f"soil_temp_{cm}cm_c", "°C", f"Soil temperature at {cm} cm")
        for sensor, cm in ((144, 5), (SOIL_10, 10), (145, 20), (146, 30), (147, 40), (148, 50))
    },
    **{
        sensor: Weather(f"soil_moisture_{cm}cm", "m3/m3", f"Soil moisture at {cm} cm", factor=0.01)
        for sensor, cm in ((149, 5), (38, 10), (39, 20), (150, 30), (40, 40), (151, 50))
    },
}
LETTERS = {
    "P": (RAIN,), "T": (AIR,), "U": (HUMID,), "V": (WIND, WAY, GUST), "B": (PRESSURE,), "R": (SUN,), "N": (SNOW,),
    "S": (SOIL_10,), "M": (),
}  # fmt: skip
# what is taken -> the stations' numbers. M: soil at several depths, asked for by station
_TAKEN: dict[str, tuple[int, ...]] = {
    "PTU": (9, 31, 32, 41, 93, 95, 111, 124, 133, 141, 146, 147, 153, 158, 161, 162, 190, 231, 235, 236, 516, 544,
        580, 581, 582, 585, 588, 594, 600, 603, 605, 606, 610, 613,),
    "PTUVBR": (36, 48, 72, 191, 208, 212, 223, 511, 517, 527, 554,),
    "P": (1, 29, 57, 86, 144, 571, 572,),
    "PTUN": (98, 116, 198, 515, 532, 542, 609,),
    "PTUVBRS": (210, 211, 555, 561, 563, 601,),
    "PTUV": (52, 216, 228, 232, 237,),
    "PTUR": (221, 230, 233, 545,),
    "PTUM": (173, 189, 229,),
    "PTUVN": (63, 82, 548,),
    "TUVBR": (92, 519, 574,),
    "PT": (81, 159,),
    "PTUVB": (101, 504,),
    "B": (219,),
    "PTN": (193,),
    "PTUBRN": (174,),
    "PTUVBRNS": (570,),
    "PTUVM": (143,),
    "PTVN": (167,),
    "TV": (578,),
    "V": (109,),
    "VN": (521,),
    "VR": (500,),
}  # fmt: skip
SOIL = {
    143: (38, 39, 40),
    173: (144, SOIL_10, 145, 146, 147, 148, 149, 38, 39, 150, 40, 151),
    189: (144, SOIL_10, 145, 146, 147, 148, 149, 38, 39, 150, 151),  # not 40 cm, see above
    229: (144, SOIL_10, 145, 146, 147, 148, 149, 38, 39, 150, 40, 151),
}
STATIONS: dict[int, frozenset[int]] = {
    station: frozenset(x for letter in letters for x in LETTERS[letter]) | frozenset(SOIL.get(station, ()))
    for letters, stations in _TAKEN.items()
    for station in stations
}
BY_SENSOR = (RAIN, AIR, HUMID, WIND, WAY, GUST, PRESSURE, SUN, SNOW, SOIL_10)  # one request each, for the whole box
APART_S = 6.0  # between two requests for the weather
# stations of the weather that are a river's or the sea's gauge as well, and stay so
GAUGED = {9, 29, 32, 81, 86, 92, 98, 124, 141, 144, 147, 174, 212, 571, 572}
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
            title="Rivers, sea and weather across the Italian border",
            feeds={"gauges": dt.timedelta(hours=2), "waves": dt.timedelta(hours=12), "weather": dt.timedelta(hours=4)},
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


def weather_meta(station: int, sensor: int, s: dict) -> SeriesMeta:
    w = WEATHER[sensor]
    spans = w.statistic != "instant"
    return SeriesMeta(
        f"{NAME}:{station}:{w.variable}",
        domain="meteo",
        station_id=str(station),
        station_name=s.get("name"),
        variable=w.variable,
        unit=w.unit,
        period="15 minutes" if spans else None,
        statistic=w.statistic,
        time_label="period_end" if spans else "instant",
        time_source="feed",
        lat=s["lat"],
        lon=s["lon"],
        extra={
            "label": w.label,
            "elevation": s.get("alt") or None,
            "country": "IT",
            "kind": "sea" if station in SEA | COAST else "surface" if station in GAUGED else "meteo",
            "covariate_type": "past",
            **({"river": RIVERS[station]} if station in RIVERS else {}),
            "timestamp_note": "UTC, the publisher's own time of reading; not validated",
        },
    )


def parse_weather(measures: list[dict], stations: dict[int, dict]) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    """The measures that we take -> tidy frame, and the records of all series that can come, also of those silent now."""
    rows = []
    for m in measures:
        station, sensor, value = m["station_id"], m["sensor_id"], m.get("value")
        if value is None or sensor not in STATIONS.get(station, ()):
            continue
        w = WEATHER[sensor]
        if value == 0 and w.unit == "m3/m3":
            continue
        rows.append((f"{NAME}:{station}:{w.variable}", m["dt"], round(float(value) * w.factor, 4)))
    df = pd.DataFrame(rows, columns=COLUMNS).drop_duplicates(COLUMNS[:2], keep="last")
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, format="%Y-%m-%d %H:%M:%S")
    known = [k for k in STATIONS if k in stations]
    return df, [weather_meta(k, sensor, stations[k]) for k in known for sensor in sorted(STATIONS[k])]


class Gauges(Poller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {
        "gauges": FeedSpec(every=dt.timedelta(minutes=15)),
        "waves": FeedSpec(every=dt.timedelta(hours=1)),
        "weather": FeedSpec(every=dt.timedelta(hours=1)),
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

    def _pages(self, path: str, start: pd.Timestamp, **where: float) -> list[dict]:
        out: list[dict] = []
        for page in range(MAX_PAGES):
            q = {"from": f"{start:%Y-%m-%d %H:%M:%S}", "last": PAGE, "offset": page * PAGE, **where}
            got = self._get(path, q)["measures"]
            out += got
            if len(got) < PAGE:
                return out
        log.warning("[%s] %s: more than %d pages, the rest is left out", NAME, path, MAX_PAGES)
        return out

    def _weather(self, start: pd.Timestamp) -> list[dict]:
        out = []
        for sensor in BY_SENSOR:
            out += self._pages(f"/sensors/{sensor}/measures", start, **BOX)
            time.sleep(APART_S)
        for station in SOIL:  # up to twelve sensors in one answer
            out += self._pages(f"/stations/{station}/measures", start)
            time.sleep(APART_S)
        return [m for m in out if m["sensor_id"] in STATIONS.get(m["station_id"], ())]

    def fetch(self, feed: str) -> bytes:
        self._names()
        start, out = self.since(feed), []
        if feed == "weather":
            return json.dumps(self._weather(start)).encode()
        for sensor in SENSORS[feed]:
            out += self._pages(f"/sensors/{sensor}/measures", start, **BOX)
        return json.dumps(out).encode()

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        read = parse_weather if feed == "weather" else parse_measures
        return read(json.loads(payload), self.stations)


def run(product: str, opts: Options) -> list[str]:
    if opts.dry_run:
        return []
    feeds = opts.items(list(Gauges.feeds))
    poller = Gauges()
    if not opts.once:
        poller.run(feeds)  # for ever
    stats = poller.run(feeds, once=True)
    if stats and all(n < 0 for n in stats.values()):
        raise RuntimeError("the API could not be read")
    return [f"_polls/{k}" for k, n in stats.items() if n > 0]
