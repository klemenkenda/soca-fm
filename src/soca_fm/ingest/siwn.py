"""Weather at twelve amateur stations of the Slovenia Weather Network (SIWN), live (D-222).

GET https://sloveniaweather.net/        the home page (17 kB) with a table of the newest reading of every station

Owners of amateur stations show their data together there. We read the table that every visitor sees.

- **Terms:** none are stated. The pages about the network, joining, contact and the site map were read to the end on
  2026-12-24: nothing on copying, storing or programs. The network says that it keeps no archive, and that past data are to
  be had only from the owners of the stations. The source is closed as a whole.
- **Indicative:** hobby instruments. Two looks on 24 December 2026, morning and evening, were compared with ARSO's nearest
  stations: a first look and no judgement. The air pressure of Loka pri Mengšu, Stanežiče, Okroglo and Dobrava did not go
  along with ARSO's and is **kept raw only**, and so is the rain of Krčevina pri Vurbergu (a large sum on a dry day).
- **Time:** a reading has a local time of day and **no date**. It is taken as the last such moment. A reading that stays on the
  page keeps the time it had when we first saw it, so that a silent station does not come back a day later.
- **Frozen stations:** the page can show old values with a new time, as it did for Vojsko, which is left out. A station whose
  values are all the same for three hours gives nothing until one of them changes.
- **Rain** is given as a sum that we take to be since midnight; seen on dry days only. It is stored as what fell between two
  readings, by the same rule as in ``posocje``. A sum that midnight does not change adds nothing, nor does one
  beside which every other value is empty (``measures``).
- **Wind** in whole km/h and 16 directions. The page does not say whether the speed is a mean, nor over what time the gust is.
- **Positions** from the network's map. That of Žiri lies on a mountain 13 km away, so the middle of the town is used.
- **Not taken:** Tolmin, which ``posocje`` has; Vojsko; Bezina pri Konjicah, 1.6 km from ARSO's station and near Dobrava;
  Slatina, Planina pri Cerknem and Cven, which were silent; the fire index, which is computed.
- **Requests:** one page every 10 minutes; the site renews it every 5. A refusal stops all of it for 24 hours.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
from html import unescape
from typing import Any, ClassVar, NamedTuple

import pandas as pd

from ._resting import RestingPoller
from .common import get_session
from .contract import Connector, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec
from .posocje import AHEAD, ZONE, moment, number, rain

log = logging.getLogger("soca_fm.ingest")

NAME = "siwn"
DOMAIN = "meteo"
DESCRIPTION = "Weather at amateur stations of the Slovenia Weather Network, live"
AUTH = None
PAGE = "https://sloveniaweather.net/"
PROVENANCE = dict(
    publisher="Slovenia Weather Network (SIWN)",
    landing=PAGE,
    endpoints=[PAGE],
    docs=PAGE,
    licence="not stated by the publisher",
    licence_short="not stated",
    licence_url=PAGE,
    attribution="Slovenia Weather Network (sloveniaweather.net)",
    conditions=["with a login only (D-222)", "indicative: amateur stations, not the official network"],
    notes="The pages on the network, joining, contact and the site map state no terms of use. The network keeps no archive and "
    "points to the owners of the stations for past data. All read on 2026-12-24.",
    watch=["the network and the owners of the stations have not been asked yet"],
    checked="2026-12-24",
)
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
            every=dt.timedelta(minutes=10),
            job=NAME,
            args="live",
            title="Amateur stations of the Slovenia Weather Network",
            feeds={"page": dt.timedelta(hours=2)},
        )
    ],
    default=("live",),
)
OLD = pd.Timedelta(hours=2)  # an older reading is not believed: the page gives no date
FROZEN = pd.Timedelta(hours=3)  # so long all values may stay the same
COLUMNS = (  # the table's headings, in their order
    "Regija", "Postaja", "Trenutne razmere", "Temp. °C", "Rosišče °C", "Vlaž. %", "Veter km/h", "Sunek km/h", "Dež mm",
    "Tlak hPa", "Gibanje", "Požarna ogroženost", "Zadnji podatki",
)  # fmt: skip
NAMED, TEMP, DEW, HUMIDITY, WIND, GUST, RAIN, PRESSURE, TIME = 1, 3, 4, 5, 6, 7, 8, 9, 12
# from north
WAYS = ["S", "SSV", "SV", "VSV", "V", "VJV", "JV", "JJV", "J", "JJZ", "JZ", "ZJZ", "Z", "ZSZ", "SZ", "SSZ"]  # fmt: skip
SEA = (965, 1060)  # hPa: a value outside is not reduced to sea level


class Station(NamedTuple):
    name: str
    lat: float
    lon: float
    page: str  # its name in the table
    pressure: bool = True  # False: raw only
    rain: bool = True
    coords: str | None = None  # where the position is from, when it is not that of the station


STATIONS = {
    "loka_pri_mengsu": Station("Loka pri Mengšu", 46.15243, 14.561186, "Loka pri Mengsu", pressure=False),
    "rakitna": Station("Rakitna", 45.884004, 14.439394, "Rakitna"),
    "stanezice": Station("Stanežiče", 46.1153, 14.4419, "Stanezice", pressure=False),
    "krcevina": Station("Krčevina pri Vurbergu", 46.46111, 15.82917, "Krcevina pri Vurbergu", rain=False),
    "deskle": Station("Deskle", 46.0525, 13.6103, "Deskle"),
    "morsko": Station("Morsko", 46.075894, 13.634103, "Morsko"),
    "okroglo": Station("Okroglo (Goriška)", 46.072498, 13.734444, "Okroglo", pressure=False),
    "vipava": Station("Vipava, Pod gradom", 45.848565, 13.961453, "Vipava - Pod Gradom"),
    "senovo": Station("Senovo", 46.02197, 15.470279, "Senovo"),
    "dobrava": Station("Dobrava pri Konjicah", 46.351441, 15.411225, "Dobrava", pressure=False),
    "daljni_vrh": Station("Daljni Vrh", 45.839167, 15.131944, "Daljni Vrh"),
    "ziri": Station("Žiri", 46.0488, 14.1055, "Ziri", coords="approximate (settlement)"),  # see above
}
QUANTITIES = {  # variable -> (unit, label)
    "air_temp_c": ("°C", "Air temperature"),
    "dew_point_c": ("°C", "Dew point"),
    "humidity_pct": ("%", "Relative humidity"),
    "wind_speed_ms": ("m/s", "Wind speed"),
    "wind_gust_ms": ("m/s", "Wind gust"),
    "wind_dir_deg": ("°", "Wind direction"),
    "rain_mm": ("mm", "Precipitation (10 min)"),
    "pressure_msl_hpa": ("hPa", "Air pressure reduced to sea level"),
}


def words(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", html)).split())


def table(page: str) -> dict[str, list[str]]:
    """{our code: cells} of our stations. A silent station is not in the table."""
    found = re.search(r'<table[^>]*class="sortable.*?<thead>(.*?)</thead>(.*?)</tbody>', page, re.S)
    if not found:
        raise ValueError("the page has no table of readings")
    heads = tuple(words(h) for h in re.findall(r"<th\b.*?</th>", found[1], re.S))
    if heads != COLUMNS:
        raise ValueError(f"the table has other columns: {heads}")
    ours = {s.page: code for code, s in STATIONS.items()}
    out = {}
    # the cell of the pressure holds a small table of its own: the value and an arrow
    body = re.sub(r"<table[^>]*>\s*<tr>\s*<td>([^<]*)</td>.*?</table>", r"\1", found[2], flags=re.S)
    for row in re.findall(r"<tr>.*?</tr>", body, re.S):
        cells = [words(c) for c in re.findall(r"<td\b.*?</td>", row, re.S)]
        if len(cells) != len(COLUMNS):
            raise ValueError(f"a row with {len(cells)} cells")
        if code := ours.get(cells[NAMED]):
            out[code] = cells
    if not out:
        raise ValueError("none of the stations is in the table")
    return out


def last(clock: str, asked: pd.Timestamp) -> pd.Timestamp | None:
    """The last moment with this local time of day, in UTC; None when it is long ago or no time."""
    said = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d):[0-5]\d", clock)
    if not said:
        return None
    now = (asked + AHEAD).tz_convert(ZONE).tz_localize(None)
    day = now.normalize()
    if day + pd.Timedelta(hours=int(said[1]), minutes=int(said[2])) > now:
        day -= pd.Timedelta(days=1)
    at = moment(f"{day:%Y%m%d}{said[1]}{said[2]}", asked)
    return at if at is not None and asked - at <= OLD else None


def look(cells: list[str], seen: list[str | None] | None, asked: pd.Timestamp) -> list[str | None]:
    """What to remember of a reading: [time of day, its moment, values, since when they are the same]."""
    clock, values = cells[TIME], "|".join(cells[TEMP : PRESSURE + 1])
    if seen and seen[0] == clock and seen[2] == values:
        return seen
    at = last(clock, asked)
    same = seen is not None and seen[2] == values and seen[3] is not None
    since = seen[3] if seen and same else (at.isoformat() if at is not None else None)
    return [clock, at.isoformat() if at is not None else None, values, since]


def when(seen: list[str | None], asked: pd.Timestamp) -> pd.Timestamp | None:
    """The moment of a reading that can be stored."""
    if seen[1] is None or seen[3] is None:
        return None
    at = pd.Timestamp(seen[1])
    return None if asked - at > OLD or at - pd.Timestamp(seen[3]) >= FROZEN else at


def since_midnight(before: list[Any] | None, at: pd.Timestamp, total: float) -> tuple[list[Any], float | None]:
    """``rain``, but a sum that is the same on the next day has not begun anew: nothing fell that we know of."""
    after, fell = rain(before, at, total)
    if before and fell and total == before[1]:
        fell = None
    return after, fell


def measures(cells: list[str]) -> bool:
    """Whether a reading has any value but rain. A wind of 0 without a direction may be a calm or nothing: it does not count."""
    way, _, speed = cells[WIND].rpartition(" ")
    said = [cells[TEMP], cells[DEW], cells[HUMIDITY], cells[GUST], cells[PRESSURE], speed if way in WAYS else ""]
    return any(number(c) is not None for c in said)


def readings(d: dict[str, Any], asked: pd.Timestamp) -> list[tuple]:
    out: list[tuple] = []
    for station, cells in d["rows"].items():
        at = when(d["seen"][station], asked)
        if at is None:
            continue
        s = STATIONS[station]
        way, _, speed = cells[WIND].rpartition(" ")
        wind, gust, pressure, total = (number(x) for x in (speed, cells[GUST], cells[PRESSURE], cells[RAIN]))
        found = {
            "air_temp_c": number(cells[TEMP]),
            "dew_point_c": number(cells[DEW]),
            "humidity_pct": number(cells[HUMIDITY]),
            "wind_speed_ms": None if wind is None else wind / 3.6,
            "wind_gust_ms": None if gust is None or wind is None or gust < wind else gust / 3.6,  # of another time
            "wind_dir_deg": WAYS.index(way) * 22.5 if wind and way in WAYS else None,  # a calm has no direction
            "pressure_msl_hpa": pressure
            if s.pressure and pressure is not None and SEA[0] <= pressure <= SEA[1]
            else None,
        }
        out += [(station, v, at, round(x, 2)) for v, x in found.items() if x is not None]
        had = d["before"].get(station)
        if s.rain and measures(cells) and total is not None and had and (fell := since_midnight(had, at, total)[1]) is not None:
            out.append((station, "rain_mm", pd.Timestamp(had[0]), fell))
    return out


def described() -> list[SeriesMeta]:
    """Every series that the page can bring, from the first round on, also those without a value yet."""
    out = []
    for station, s in STATIONS.items():
        for variable, (unit, label) in QUANTITIES.items():
            if (variable == "rain_mm" and not s.rain) or (variable == "pressure_msl_hpa" and not s.pressure):
                continue
            summed = variable == "rain_mm"
            out.append(
                SeriesMeta(
                    f"{NAME}:{station}:{variable}",
                    domain=DOMAIN,
                    station_id=station,
                    station_name=s.name,
                    variable=variable,
                    unit=unit,
                    period="10 minutes" if summed else None,
                    statistic="sum" if summed else "instant",
                    time_label="period_start" if summed else "instant",
                    time_source="feed",
                    lat=s.lat,
                    lon=s.lon,
                    coord_source=s.coords,
                    extra={
                        "label": label,
                        "covariate_type": "past",
                        "timestamp_note": "UTC; the site gives the local time of day without a date",
                    },
                )
            )
    return out


class Network(RestingPoller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {"page": FeedSpec(every=dt.timedelta(minutes=10), raw_every=1)}

    def __init__(self, session: Any = None):
        self.session = session

    def fetch(self, feed: str) -> bytes | None:
        self.session = self.session or get_session(retries=0, retry_429=False)
        r = fetch(self.session, PAGE, attempts=1, timeout=60, allow_redirects=False)
        rows, now = table(self.answer(r).content.decode("iso-8859-2")), self.now()
        notes = self._notes()
        seen, before = dict(notes.get("seen") or {}), notes.get("rain") or {}
        after = dict(before)
        for station, cells in rows.items():
            seen[station] = look(cells, seen.get(station), now)
            at, total = when(seen[station], now), number(cells[RAIN])
            if at is not None and total is not None and measures(cells):
                after[station] = since_midnight(before.get(station), at, total)[0]
        self._note(seen=seen, rain=after)
        return json.dumps({"rows": rows, "seen": seen, "before": before}, ensure_ascii=False).encode()

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        got = readings(json.loads(payload), fetched_at)
        df = pd.DataFrame(
            [(f"{NAME}:{s}:{v}", t, x) for s, v, t, x in got], columns=["series_id", "timestamp", "value"]
        )
        return df, described()


def run(product: str, opts: Options) -> list[str]:
    return [] if opts.dry_run else Network().run_product(opts.once)
