"""Weather at nine amateur stations of the Soča valley ("Vreme v Posočju"), live, and Tolmin by day since 2015 (D-221).

GET https://tolmin.zevs.si/razmere.php                  the newest reading of every station, a small page
GET https://www.vremetolmin.si/customtextout.txt        Tolmin: a line for each minute of the last 40 hours
GET https://www.vremetolmin.si/wf_data.txt              Tolmin: wind on the tower of the fire station, each minute
GET https://www.vremetolmin.si/data/noaa/dailynoaareport<month><year>.htm   Tolmin: a line for each day of a month, 4 kB

The station owners show their data together. These are the pages and texts that a browser loads for any visitor.

- **Terms:** www.vremetolmin.si allows further use if it is named as the source (its words are in ``PROVENANCE``), which
  holds for Tolmin and Veternik, the stations on that site. The others are of other owners or on another host, where nothing
  is stated but that the data are unofficial and for information. On 28 December 2026 the owner allowed the use of Tolmin,
  Veternik, Dolenja Trebuša and Vodil vrh; whether they may be shown in public was not answered. The source is closed as a whole.
- **Ponikve** we leave out of analyses: we do not know how it is set up, and its rain sensor is of a kind whose sums can differ from
  those of a usual rain gauge. It is not compared (``registry.doubtful``) and is out of the training data. Its values and pages stay.
- **Indicative:** hobby instruments, not calibrated regularly. They were compared with ARSO's nearest stations over one or two
  days in December 2026: a first look and no judgement. The air pressure of Dolenja Trebuša was some 5 hPa lower than at all
  others and is **kept raw only**.
- **Air pressure** is reduced to sea level at some stations and not at others: two variables. A value that fits the other kind
  is dropped, as the station has changed its setting.
- **Rain** is given as the sum since midnight. We store what came between two readings, about 10 minutes, so that it can be
  added up; ``fetch`` keeps the reading before beside the new one. What falls between the last reading of a day and midnight is lost.
  A sum that falls within the day is believed only when it stays low for half an hour (``rain``). A sum beside which every
  other value of the reading is empty is no measurement (``measures``): Vodil vrh showed 0 so on 26 December 2026.
- **Time:** the overview gives each station's own local time. In the hour that comes twice in October the request tells which
  one it is. The minutes of Tolmin are local too, those of the tower are UTC. They become means of 10 minutes, each only when
  the text holds all of it. **To be looked at after 28 March 2027:** whether the clocks change to summer time.
- **Not taken:** Bovec, Solkan and Nova Gorica, where ARSO measures close by; Tolmin's own wind meter, which the owner calls
  not representative; radioactivity, lightning and anything indoors.
- **Days of Tolmin** (``days``): mean, highest and lowest temperature and rain of each local calendar day, from the monthly reports
  of the station's own program. Series of their own, not mixed with the 10-minute ones. A month is asked for once, when it has
  ended. They begin in February 2015: in January the station was being set up (heavy rain on a day that was dry at all seven stations
  of ARSO around). Beside ARSO's stations near by, four months of 2016 to 2026 agreed in temperature and in the days of rain. The wind of the
  reports is not used, as the place of that wind meter is not representative; it stays in the raw files.
- **Requests:** the overview every 10 minutes, the two texts once an hour, a report at least 20 seconds after the one before.
  A refusal stops all of it for 24 hours. A report that is not there (404) is no refusal, but several in a row end the run.
  An empty text counts as no report.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
import re
import time
from html import unescape
from typing import Any, ClassVar, NamedTuple

import numpy as np
import pandas as pd

from . import common, timeutil
from ._resting import RestingPoller
from .chunks import SKIPPED, Chunk, StopRun, plan_months, run_chunks
from .common import RateLimiter, get_session
from .contract import Connector, Download, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec

log = logging.getLogger("soca_fm.ingest")

NAME = "posocje"
DOMAIN = "meteo"
DESCRIPTION = "Weather at amateur stations of the Soča valley (Vreme v Posočju), live; Tolmin by day since 2015"
AUTH = None
SITE = "https://tolmin.zevs.si"
OVERVIEW = f"{SITE}/razmere.php"
TEXTS = {
    "minutes": "https://www.vremetolmin.si/customtextout.txt",
    "tower": "https://www.vremetolmin.si/wf_data.txt",
}
REPORTS = "https://www.vremetolmin.si/data/noaa/dailynoaareport{month}{year}.htm"
PROVENANCE = dict(
    publisher="www.vremetolmin.si",
    landing=SITE,
    endpoints=[OVERVIEW, *TEXTS.values(), REPORTS],
    docs="https://www.vremetolmin.si/i.html",
    # begins with "not stated", which the site shows in both languages: no permission is to be read into the other five
    licence="not stated for five of the nine stations; the owner allowed the use of the data of Tolmin, Veternik, Dolenja Trebuša "
    "and Vodil vrh (28 December 2026), www.vremetolmin.si is to be named",
    licence_short="not stated for five of nine stations",
    licence_url="https://www.vremetolmin.si/i.html",
    attribution="www.vremetolmin.si",
    conditions=["with a login only (D-221)", "indicative: amateur stations, not the official network"],
    notes='https://www.vremetolmin.si/i.html, "Uporaba podatkov": "Podatki, predstavljeni na tem spletnem mestu, so ponujeni '
    'brezplačno. Nadaljnja uporaba je dovoljena, vendar mora biti ob tem naveden vir: "www.vremetolmin.si"." This holds for '
    "Tolmin and Veternik. The other stations are of other owners or on another host and state no terms. On 28 December 2026 the "
    "owner allowed the use of the data of Tolmin, Veternik, Dolenja Trebuša and Vodil vrh; whether they may be shown in public was "
    "not answered. The overview on "
    'tolmin.zevs.si is signed "© 2026 vremetolmin.si"; the society ZEVS is named as a supporter only. All read on 2026-12-24.',
    watch=[
        "use of Kobarid, Srpenica, Čadrg and Šentviška Gora is not answered yet",
        "we leave Ponikve out of analyses, as we do not know how it is set up",
    ],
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
            title="Amateur stations of the Soča valley",
            feeds={"overview": dt.timedelta(hours=2), "tolmin": dt.timedelta(hours=4)},
        ),
        Product("days", mode="backfill"),
    ],
    default=("live",),
    downloads=[Download("days", queue="noauth:posocje")],
)
ZONE = "Europe/Ljubljana"
PAUSE_S = 10.0  # between the two texts
AHEAD = pd.Timedelta(minutes=5)  # so far a station's clock may run before ours
OLD = pd.Timedelta(days=1)  # a station that is silent keeps its last reading on the page
LASTS = pd.Timedelta(minutes=30)  # a sum of rain that stays low for so long has begun anew
LATE = pd.Timedelta(minutes=20)  # so long after midnight a station may still show the sum of the day before
SLOT, LINES = "10min", 5  # so many of the ten minutes at least
COLUMNS = (  # the table's headings, in their order
    "Postaja", "Razmere", "Temperatura", "Rosišče", "Dež", "Veter povp.", "Veter sunek", "Smer vetra", "Zračni tlak",
    "Temp. max", "Temp. min", "Čas meritve",
)  # fmt: skip


class Station(NamedTuple):
    name: str
    lat: float
    lon: float
    elevation: float  # as the stations say
    page: str = ""  # its name in the overview, in small letters
    pressure: str | None = None  # "station", "sea" (reduced to it), None: not shown


STATIONS = {  # positions as on the site's map
    "tolmin": Station("Tolmin, pri Tolminki", 46.1857, 13.7352, 187),
    "kobarid": Station("Kobarid, gasilski stolp", 46.2460, 13.5780, 235, "kobarid (pgd)", "sea"),
    "srpenica": Station("Srpenica, TKK", 46.2844, 13.517, 366, "srpenica (tkk)", "sea"),
    "dolenja_trebusa": Station("Dolenja Trebuša", 46.0939, 13.8389, 205, "dolenja trebuša"),
    "sentviska_gora": Station("Šentviška Gora", 46.1175, 13.8683, 660, "šentviška gora", "station"),
    "ponikve": Station("Ponikve", 46.1378, 13.8168, 655, "ponikve", "sea"),
    "cadrg": Station("Čadrg", 46.2224, 13.7341, 680, "čadrg", "station"),
    "vodil_vrh": Station("Vodil vrh", 46.2067, 13.7225, 1040, "vodil vrh", "station"),
    "veternik": Station("Veternik", 46.1076, 13.7551, 910, "veternik", "station"),
}
# a value outside is of the other kind: the stations that give their own pressure stand above 600 m
PRESSURE = {"sea": ("pressure_msl_hpa", 965, 1060), "station": ("pressure_hpa", 800, 965)}


class Quantity(NamedTuple):
    unit: str
    label: str
    statistic: str = "mean"


QUANTITIES = {
    "air_temp_c": Quantity("°C", "Air temperature"),
    "dew_point_c": Quantity("°C", "Dew point"),
    "humidity_pct": Quantity("%", "Relative humidity"),
    "pressure_hpa": Quantity("hPa", "Air pressure at the station"),
    "pressure_msl_hpa": Quantity("hPa", "Air pressure reduced to sea level"),
    "wind_speed_ms": Quantity("m/s", "Mean wind speed"),
    "wind_gust_ms": Quantity("m/s", "Wind gust", "max"),
    "wind_dir_deg": Quantity("°", "Wind direction"),
    "rain_mm": Quantity("mm", "Precipitation (10 min)", "sum"),
    "soil_temp_5cm_c": Quantity("°C", "Soil temperature at 5 cm"),
    "soil_temp_30cm_c": Quantity("°C", "Soil temperature at 30 cm"),
    "soil_wetness": Quantity("1", "Soil moisture in the garden, as a share"),
    "pm25": Quantity("µg/m3", "PM2.5"),
    "pm10": Quantity("µg/m3", "PM10"),
}
MINUTES = {  # columns of the text of Tolmin, as the site's own page reads them
    1: "air_temp_c", 2: "humidity_pct", 3: "dew_point_c", 5: "soil_temp_5cm_c", 6: "soil_temp_30cm_c", 12: "pressure_msl_hpa",
    17: "pm25", 18: "pm10",
}  # fmt: skip
RAIN, SOIL, WIDTH = 10, 19, 21
DAYS = {  # column of a monthly report -> (variable, what it is)
    1: ("air_temp_day_c", Quantity("°C", "Daily mean air temperature")),
    2: ("air_temp_day_max_c", Quantity("°C", "Daily maximum air temperature", "max")),
    4: ("air_temp_day_min_c", Quantity("°C", "Daily minimum air temperature", "min")),
    8: ("rain_day_mm", Quantity("mm", "Daily precipitation", "sum")),
}
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
FIRST = dt.date(2015, 2, 1)  # January 2015: the station was being set up
AFTER = dt.timedelta(days=2)  # a month is asked for so long after its end
SETTLED = dt.timedelta(days=60)  # an empty report of a month that ended so long ago stays empty
MISSING = 6  # so many reports in a row that are not there: the address has changed
OF_TOLMIN = (*MINUTES.values(), "rain_mm", "soil_wetness", "wind_speed_ms", "wind_gust_ms", "wind_dir_deg")
OF_OTHERS = ("air_temp_c", "dew_point_c", "wind_speed_ms", "wind_gust_ms", "wind_dir_deg", "rain_mm")  # and the pressure


def table(page: str) -> dict[str, list[str]]:
    """The overview as {our code: cells}, only of our stations; the site's own values for sorting are the exact ones."""
    heads = [
        " ".join(re.sub(r"<[^>]*>|[↕↑↓]", " ", unescape(h)).split())
        for h in re.findall(r"<th scope=\"col\".*?</th>", page, re.S)
    ]
    if tuple(heads) != COLUMNS:
        raise ValueError(f"the overview has other columns: {heads}")
    ours = {s.page: code for code, s in STATIONS.items() if s.page}
    out = {}
    for row in re.findall(r"<tr data-sortable.*?</tr>", page, re.S):
        cells = [unescape(c) for c in re.findall(r'data-sort-value="([^"]*)"', row)]
        if len(cells) != len(COLUMNS):
            raise ValueError(f"a row with {len(cells)} cells")
        if code := ours.get(cells[0].lower()):
            out[code] = cells
    if not out:
        raise ValueError("none of the stations is in the overview")
    return out


def number(text: str) -> float | None:
    try:
        x = float(text)
    except ValueError:
        return None
    return x if np.isfinite(x) else None


def moment(said: str, asked: pd.Timestamp) -> pd.Timestamp | None:
    """A station's local time in UTC. Of the two in October's double hour, the last that is not ahead of us."""
    try:
        local = pd.to_datetime(said, format="%Y%m%d%H%M")
    except ValueError:
        return None
    both = [local.tz_localize(ZONE, ambiguous=first, nonexistent="NaT") for first in (True, False)]
    known = [t.tz_convert("UTC") for t in both if not pd.isna(t)]
    past = [t for t in known if t <= asked + AHEAD]
    if known and not past:
        log.error("[%s] a reading is ahead of us: %s", NAME, said)
    return max(past) if past and asked - max(past) <= OLD else None


def rain(before: list[Any] | None, at: pd.Timestamp, total: float) -> tuple[list[Any], float | None]:
    """The sum since midnight -> (what to remember, what fell since the reading that was remembered before).

    Remembered are the time and the sum of the last good reading. A lower sum on the same day is a fault of one
    reading or a real new beginning: it counts as one only when it has lasted ``LASTS``, and until then its first
    time is remembered too. So a sum that falls to 0 and comes back adds nothing."""
    now = [at.isoformat(), total]
    if not before:
        return now, None
    since, had = pd.Timestamp(before[0]), float(before[1])
    if at <= since:
        return before, None
    midnight = at.tz_convert(ZONE).normalize()
    early = at - midnight
    # a station that is a little late still shows the sum of the day before in the first minutes of the day
    if since < midnight and not (total >= had and early < LATE):
        had = 0.0
    if total < had - 0.05:
        low = pd.Timestamp(before[2]) if len(before) > 2 else at
        if at - low < LASTS and early >= pd.Timedelta(hours=1):
            return [before[0], before[1], low.isoformat()], None
        return now, None  # it began anew
    fell = None if at - since > pd.Timedelta(hours=3) else round(max(total - had, 0.0), 2)  # else too long ago
    return [at.isoformat(), max(total, had)], fell


def measures(cells: list[str]) -> bool:
    """Whether a reading has any value but rain. The day's highest and lowest temperature do not count: they may be older."""
    return any(number(c) is not None for c in (*cells[2:4], *cells[5:9]))


def overview(rows: dict[str, list[str]], before: dict[str, list[Any]], asked: pd.Timestamp) -> list[tuple]:
    out: list[tuple] = []
    for station, cells in rows.items():
        at = moment(cells[11], asked)
        if at is None:
            continue
        values = [number(c) for c in cells]
        found = {"air_temp_c": values[2], "dew_point_c": values[3]}
        speed = values[5]
        found["wind_speed_ms"] = None if speed is None else speed / 3.6
        found["wind_gust_ms"] = None if values[6] is None else values[6] / 3.6
        found["wind_dir_deg"] = values[7] if speed else None  # a calm has no direction
        if kind := STATIONS[station].pressure:
            variable, low, high = PRESSURE[kind]
            found[variable] = values[8] if values[8] is not None and low <= values[8] <= high else None
        out += [(station, v, at, round(x, 2)) for v, x in found.items() if x is not None]
        had = before.get(station)
        if measures(cells) and values[4] is not None and had and (fell := rain(had, at, values[4])[1]) is not None:
            out.append((station, "rain_mm", pd.Timestamp(had[0]), fell))
    return out


def slots(df: pd.DataFrame, how: dict[str, str]) -> pd.DataFrame:
    """10-minute values of a frame by the minute; only what the frame holds from beginning to end."""
    if df.empty:
        return df
    got = df.resample(SLOT)
    out = pd.DataFrame({c: getattr(got[c], f)() for c, f in how.items()}).where(got[list(how)].count() >= LINES)
    whole = (out.index >= df.index[0]) & (out.index + pd.Timedelta(SLOT) <= df.index[-1] + pd.Timedelta(minutes=1))
    return out[whole]


def lines(text: str, width: int) -> pd.DataFrame:
    """The lines that are whole; the last may be cut, as the text is being written."""
    whole = "\n".join(x for x in text.splitlines() if x.count(",") == width - 1)
    if not whole:
        raise ValueError("a text of Tolmin is empty or has other columns")
    return pd.read_csv(io.StringIO(whole), header=None, skipinitialspace=True)


def tolmin(texts: dict[str, str], asked: pd.Timestamp) -> list[tuple]:
    df = lines(texts["minutes"], WIDTH)
    local = pd.DatetimeIndex(pd.to_datetime(df[0], format="%Y-%m-%d %H:%M", errors="coerce"))
    try:  # the double hour of October can be told apart when the text holds both
        at = local.tz_localize(ZONE, ambiguous="infer", nonexistent="NaT")
    except ValueError:
        at = local.tz_localize(ZONE, ambiguous="NaT", nonexistent="NaT")
    df = df.drop(columns=0).apply(pd.to_numeric, errors="coerce")
    df.index = at.tz_convert("UTC")
    df = df[df.index.notna()]
    df = df[~df.index.duplicated(keep="last")].sort_index()
    if df.empty or df.index[-1] > asked + AHEAD:
        raise ValueError(f"the clock of Tolmin is not to be trusted: {df.index[-1] if len(df) else 'no time'}")
    if asked - df.index[-1] > pd.Timedelta(minutes=45):
        log.error("[%s] Tolmin is silent, or its clock is an hour behind: %s", NAME, df.index[-1])
    use = df.rename(columns=MINUTES)[list(MINUTES.values())].copy()
    had: list[Any] | None = None
    fell = {}
    for at_minute, total in df[RAIN].dropna().items():
        first = had is None
        had, x = rain(had, at_minute, float(total))
        if not first:
            fell[at_minute] = x or 0.0  # a low sum that may come back is no rain
    use["rain_mm"] = pd.Series(fell, dtype=float)
    use["soil_wetness"] = 1 - df[SOIL] / 200  # as the site makes the per cent that it shows
    got = [slots(use, {v: QUANTITIES[v].statistic for v in use.columns})]

    wind = lines(texts["tower"], 6).apply(pd.to_numeric, errors="coerce").dropna(subset=[0])
    wind.index = pd.DatetimeIndex(pd.to_datetime(wind[0], unit="s", utc=True))
    wind = wind[wind.index <= asked + AHEAD]
    wind = wind[~wind.index.duplicated(keep="last")].sort_index()
    way = np.deg2rad(wind[3].where(wind[1] > 0))  # a calm has no direction
    w = pd.DataFrame({"speed": wind[1] / 3.6, "gust": wind[2] / 3.6, "x": np.sin(way), "y": np.cos(way)})
    s = slots(w, {"speed": "mean", "gust": "max", "x": "mean", "y": "mean"})
    if not s.empty:
        got.append(
            pd.DataFrame(
                {
                    "wind_speed_ms": s["speed"],
                    "wind_gust_ms": s["gust"],
                    "wind_dir_deg": np.rad2deg(np.arctan2(s["x"], s["y"])).round(0) % 360,
                }
            )
        )
    return [
        ("tolmin", str(v), at, round(float(x), 3))
        for part in got
        for v, column in part.items()
        for at, x in column.dropna().items()
    ]


def meta(station: str, variable: str) -> SeriesMeta:
    s, q = STATIONS[station], QUANTITIES[variable]
    means = station == "tolmin"  # of its minutes; the overview gives single readings
    summed = variable == "rain_mm"
    return SeriesMeta(
        f"{NAME}:{station}:{variable}",
        domain="aq" if variable in ("pm10", "pm25") else DOMAIN,
        station_id=station,
        station_name=s.name,
        variable=variable,
        unit=q.unit,
        period="10 minutes" if means or summed else None,
        statistic=q.statistic if means or summed else "instant",
        time_label="period_start" if means or summed else "instant",
        time_source="feed",
        lat=s.lat,
        lon=s.lon,
        extra={
            "label": q.label,
            "covariate_type": "past",
            "elevation": s.elevation,
            "timestamp_note": "UTC; the site gives local time",
        },
    )


def described(feed: str) -> list[SeriesMeta]:
    """Every series a feed can bring, also those without a value yet: rain needs two readings and wind direction some wind.
    The registry reads the descriptions every half hour, the loader stores values at once: a series described only with
    its first value would stand for a while as one of the whole country, without a period."""
    if feed == "tolmin":
        return [meta("tolmin", v) for v in OF_TOLMIN]
    out = []
    for station, s in STATIONS.items():
        if s.page:
            out += [meta(station, v) for v in (*OF_OTHERS, *([PRESSURE[s.pressure][0]] if s.pressure else []))]
    return out


class Valley(RestingPoller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {
        "overview": FeedSpec(every=dt.timedelta(minutes=10), raw_every=1),
        "tolmin": FeedSpec(every=dt.timedelta(hours=1), raw_every=24),  # the text holds 40 hours
    }

    def __init__(self, session: Any = None):
        self.session = session

    def ask(self, url: str) -> str:
        if self.rests():  # the other feed was refused in this round
            raise RuntimeError(f"[{NAME}] nothing is asked after a refusal")
        self.session = self.session or get_session(retries=0, retry_429=False)
        r = fetch(self.session, url, attempts=1, timeout=60, allow_redirects=False)
        return self.answer(r).content.decode("utf-8")

    def sums(self) -> dict[str, list[Any]]:
        """The last good sum of rain of each station. Until 26 December 2026 they were noted as ``rain``, and there the entry
        of Vodil vrh is of an empty reading: it is not taken over."""
        notes = self._notes()
        if "sums" in notes:
            return notes["sums"]
        return {k: v for k, v in (notes.get("rain") or {}).items() if k != "vodil_vrh"}

    def fetch(self, feed: str) -> bytes | None:
        if feed == "tolmin":
            minutes = self.ask(TEXTS["minutes"])
            time.sleep(PAUSE_S)
            return json.dumps({"minutes": minutes, "tower": self.ask(TEXTS["tower"])}).encode()
        rows, before = table(self.ask(OVERVIEW)), self.sums()
        now = self.now()
        after = dict(before)
        for station, cells in rows.items():
            at, total = moment(cells[11], now), number(cells[4])
            if at is not None and total is not None and measures(cells):
                after[station] = rain(before.get(station), at, total)[0]
        self._note(sums=after)
        return json.dumps({"rows": rows, "before": before}, ensure_ascii=False).encode()

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        d = json.loads(payload)
        got = tolmin(d, fetched_at) if feed == "tolmin" else overview(d["rows"], d["before"], fetched_at)
        df = pd.DataFrame(
            [(f"{NAME}:{s}:{v}", t, x) for s, v, t, x in got], columns=["series_id", "timestamp", "value"]
        )
        return df, described(feed)


# ------------------------------------------------------------------ Tolmin by day, from the monthly reports
def report(text: str, month: dt.date) -> pd.DataFrame:
    """A monthly report as a tidy frame. ``month``: any day of the month that was asked for."""
    said = re.search(r"SUMMARY for ([A-Z]{3})[A-Z]*\.? (\d{4})", text)
    if not said or (said[1], int(said[2])) != (MONTHS[month.month - 1], month.year):
        raise ValueError(f"the report of {month:%Y-%m} is of {said[0] if said else 'no month'}")
    if not re.search(r"TEMPERATURE \(.{0,2}C\), RAIN \(mm\)", text):
        raise ValueError(f"the report of {month:%Y-%m} has other units")
    if not re.search(r"^DAY +TEMP +HIGH +TIME +LOW +TIME +DAYS +DAYS +RAIN +SPEED +HIGH +TIME +DIR", text, re.M):
        raise ValueError(f"the report of {month:%Y-%m} has other columns")
    rows = []
    for line in re.findall(r"^\d\d +.*$", text.split("\n---", 1)[-1].split("\n---", 1)[0], re.M):
        cells = line.split()
        if len(cells) < 12:
            log.error("[%s] the report of %s has a short line for day %s", NAME, f"{month:%Y-%m}", cells[0])
            continue
        day = month.replace(day=int(cells[0]))
        rows += [(f"{NAME}:days:tolmin:{v}", day, x) for i, (v, _) in DAYS.items() if (x := number(cells[i])) is not None]
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    df["timestamp"] = timeutil.local_day_label(pd.to_datetime(df["timestamp"]))
    return df


def day_meta(variable: str, q: Quantity) -> SeriesMeta:
    s = STATIONS["tolmin"]
    return SeriesMeta(
        f"{NAME}:days:tolmin:{variable}",
        domain=DOMAIN,
        station_id="tolmin",
        station_name=s.name,
        variable=variable,
        unit=q.unit,
        period="1 day",
        statistic=q.statistic,
        time_label="local_day",
        time_source="feed",
        lat=s.lat,
        lon=s.lon,
        extra={
            "label": q.label,
            "covariate_type": "past",
            "elevation": s.elevation,
            "timestamp_note": "the local calendar day",
        },
    )


def plan(product: str, opts: Options) -> list[Chunk]:
    """One chunk per month that has ended, ``days_<yyyymm>``, newest first. A chunk never changes."""
    if product != "days":
        return []
    end = min(opts.end or opts.today, (opts.today - AFTER).replace(day=1) - dt.timedelta(days=1))
    end = (end + dt.timedelta(days=1)).replace(day=1) - dt.timedelta(days=1)  # whole months only
    start = max(opts.start or FIRST, FIRST).replace(day=1)
    return plan_months(start, end, open_last=0, today=opts.today, name=lambda a, b, is_open: f"days_{a:%Y%m}")[::-1]


def _days(opts: Options) -> list[str]:
    valley, limiter = Valley(), RateLimiter(20.0)
    absent: list[str] = []
    blank: list[Chunk] = []

    def nothing(c: Chunk) -> Any:
        blank.append(c)
        if len(blank) >= MISSING:
            raise StopRun(f"{MISSING} reports are empty")
        return SKIPPED

    def fetch_one(c: Chunk) -> Any:
        assert c.start is not None
        name = f"{c.name}.htm"
        kept = common.source_dir(NAME) / "files" / name
        if kept.exists() and not opts.force:  # read before, only not stored: it is not asked again
            content = kept.read_bytes()
            return report(content.decode("latin-1"), c.start) if content.strip() else nothing(c)
        if valley.rests():
            raise StopRun("refused: nothing is asked for 24 hours")
        valley.session = valley.session or get_session(retries=0, retry_429=False)
        url = REPORTS.format(month=c.start.month, year=c.start.year)
        r = fetch(valley.session, url, attempts=1, timeout=60, allow_redirects=False, limiter=limiter)
        if r.status_code == 404:
            absent.append(c.name)
            if len(absent) >= MISSING:
                raise StopRun(f"{MISSING} reports in a row are not there")
            return SKIPPED
        try:
            content = valley.answer(r).content
        except RuntimeError as e:
            raise StopRun(str(e)) from e
        if not content.strip():
            return nothing(c)
        common.save_raw(content, NAME, name)  # before it is read: what cannot be read is not asked again
        for gone in absent:  # the address is right: these months have no report
            common.mark_empty(NAME, gone)
        absent.clear()
        return report(content.decode("latin-1"), c.start)

    def after(c: Chunk, df: Any) -> None:
        common.write_series_meta(NAME, [day_meta(*v) for v in DAYS.values()])

    done = run_chunks(NAME, plan("days", opts), fetch_one, opts, after=after)
    if len(blank) < MISSING:  # else something is wrong with the site
        for c in blank:  # an empty text is no report; that of a month just ended may still be written
            if c.end is not None and opts.today - c.end > SETTLED:
                common.mark_empty(NAME, c.name)
    return done


def run(product: str, opts: Options) -> list[str]:
    if product == "days":
        return _days(opts)
    return [] if opts.dry_run else Valley().run_product(opts.once)
