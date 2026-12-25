"""Weather reports (METAR) of the four airports of Slovenia with a weather service, every half hour (D-217).

GET https://aviationweather.gov/api/data/metar?ids=<four airports>&format=raw&hours=<n>      live, at most 30 days back
GET https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?station=...&data=metar&data=vsby&...     past years

Ljubljana (LJLJ), Maribor (LJMB), Portorož (LJPZ) and Cerklje ob Krki (LJCE). Live from the weather service of the USA,
past years from the Iowa Environmental Mesonet; neither needs a key.

- **One request for all four, twice an hour**, ten minutes after the report. It asks for the hours since the last good
  answer, so a pause of up to 30 days is filled by the next request. A refusal stops live and history for 24 hours.
- **Time** is UTC, the time that the report names. Special reports between the half hours keep their own.
- **Limits are limits:** visibility "9999" and CAVOK mean 10 km or more: 10 with the flag ``above_range``.
- **Cloud cover** is given in steps of eighths; the middle of the step of the thickest layer is taken: FEW (1-2) 19 %,
  SCT (3-4) 44 %, BKN (5-7) 75 %, OVC (8) 100 %, SKC and CLR 0 %. CAVOK, NSC and NCD do not say how much cloud there is, only
  that none matters to aviation or none was detected: no value. So clear hours are often missing.
  In fog a report often gives the vertical visibility (VV) and no layer: no value either. **A mean is not reliable.**
- **Pressure** is QNH: brought down to sea level for a standard atmosphere, in whole hPa. ARSO's own sea-level pressure uses the
  measured temperature, so the two differ by up to a few hPa and are not compared (``registry/doubtful.py``).
- **Base of clouds:** of the lowest layer, in metres above the airport. No cloud, no value.
- **Gusts** are reported only when they are well over the mean wind; else no value. Direction "VRB" and calm: no value.
- **Weather codes** (fog, rain, snow...) are in the raw files only.
- **Past years:** reports whose text ends in ``IEM_GHCNH`` or ``IEM_DS3505`` were written by Iowa from climate archives. Their
  visibility is taken from the column ``vsby``. Iowa's code (pyiem, ncei/ghcnh.py and ds3505.py) rounds it to whole miles
  above 2.9 and about 2.6 miles, so 10 km (6.21) comes as 6 and cannot be told from 9 km. From 6 miles on it is
  "10 km or more", as in the airports' own reports, which end there. One request a year for all airports, by hand.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import logging
import math
import re
import time
from typing import Any, ClassVar, NamedTuple

import pandas as pd

from ._resting import RestingPoller
from .chunks import NEVER, Chunk, StopRun, plan_years, run_chunks
from .common import get_session, save_raw, source_dir, write_series_meta
from .contract import Connector, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec

log = logging.getLogger("soca_fm.ingest")

NAME = "airport_reports"
DOMAIN = "meteo"
DESCRIPTION = "Weather reports (METAR) of the airports Ljubljana, Maribor, Portorož and Cerklje, every half hour"
AUTH = None
LIVE = "https://aviationweather.gov/api/data/metar"
PAST = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
PROVENANCE = dict(
    publisher="NOAA National Weather Service, Aviation Weather Center (live); Iowa Environmental Mesonet, Iowa State "
    "University (past years); reports made at the airports in Slovenia",
    landing="https://aviationweather.gov/data/metar/",
    endpoints=[LIVE, PAST],
    docs="https://aviationweather.gov/data/api/",
    licence="public domain, as both sites say of what they show; neither says anything of reports from other countries",
    licence_short="public domain (US sites)",
    licence_url="https://www.weather.gov/disclaimer",
    attribution="NOAA/NWS Aviation Weather Center; Iowa Environmental Mesonet",
    conditions=["with a login only until the reuse of reports from Slovenia is settled (D-217)"],
    notes="weather.gov/disclaimer: in the public domain unless noted otherwise, not to be shown as official or as "
    "endorsed. mesonet.agron.iastate.edu/disclaimer.php: public domain, naming them is appreciated.",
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
            every=dt.timedelta(minutes=30),
            job=NAME,
            args="live",
            title="Weather reports of the airports",
            feeds={"reports": dt.timedelta(hours=3)},
        ),
        Product("history", mode="import"),  # once, by hand
    ],
    default=("live",),
)
READY_MIN = 10  # minutes after :00 and :30
MOST_HOURS = 720  # the service keeps 30 days
AHEAD = pd.Timedelta(minutes=10)


class Airport(NamedTuple):
    arso: str  # code of ARSO's station at the same airport: the reports belong to its place
    name: str
    lat: float
    lon: float
    first: int  # the first year of the archive


AIRPORTS = {
    "LJLJ": Airport("LJUBL-ANA_BRNIK", "Letališče Jožeta Pučnika Ljubljana", 46.2175, 14.4728, 1952),
    "LJMB": Airport("MARIBOR_SLIVNICA", "Letališče Edvarda Rusjana Maribor", 46.4797, 15.6819, 1996),
    "LJPZ": Airport("PORTOROZ_SECOVLJE", "Letališče Portorož", 45.4753, 13.6158, 1997),
    "LJCE": Airport("CERKLJE_LETAL-SCE", "Letališče Cerklje ob Krki", 45.9, 15.5167, 2006),
}
UNITS = {  # variable -> (unit, period, statistic)
    "air_temp_c": ("°C", None, "instant"),
    "dew_point_c": ("°C", None, "instant"),
    "wind_speed_ms": ("m/s", "10 minutes", "mean"),
    "wind_dir_deg": ("°", "10 minutes", "mean"),
    "wind_gust_ms": ("m/s", "10 minutes", "max"),
    "pressure_msl_hpa": ("hPa", None, "instant"),
    "visibility_km": ("km", None, "instant"),
    "cloud_cover_pct": ("%", None, "instant"),
    "cloud_base_m": ("m", None, "instant"),
}
ABOVE = "above_range"
SPEED = {"KT": 0.514444, "MPS": 1.0, "KMH": 1 / 3.6}
FOOT, MILE, INCH = 0.3048, 1.609344, 33.8639
TEN_KM = 6.0  # miles: 10 km is 6.21, which Iowa rounds to whole miles
COVER = {"SKC": 0.0, "CLR": 0.0, "FEW": 19.0, "SCT": 44.0, "BKN": 75.0, "OVC": 100.0}

HEAD = re.compile(r"^(?:METAR |SPECI )?(?:COR )?([A-Z]{4}) (\d{2})(\d{2})(\d{2})Z ")
REST = re.compile(r" (?:RMK|TEMPO|BECMG|NOSIG|IEM_\w+)\b.*$")  # remarks and the outlook are not what was measured
WIND = re.compile(r"^(\d{3}|VRB)P?(\d{2,3})(?:GP?(\d{2,3}))?(KT|MPS|KMH)$")
METRES = re.compile(r"^(\d{4})(?:NDV)?$")
MILES = re.compile(r"^(\d+)SM$")
TEMPS = re.compile(r"^(M?\d{2})/(M?\d{2})?")
EXACT = re.compile(r" T([01])(\d{3})([01])(\d{3})\b")
CLOUD = re.compile(r"^(FEW|SCT|BKN|OVC)(\d{3})?")


def _celsius(text: str) -> float:
    return -float(text[1:]) if text[0] == "M" else float(text)


def _from_miles(miles: float) -> tuple[float, str]:
    return (10.0, ABOVE) if miles >= TEN_KM else (round(miles * MILE, 2), "")


def read(report: str) -> dict[str, tuple[float, str]]:
    """One report -> {variable: (value, flag)}. What it does not say has no value."""
    head = HEAD.match(report)
    if not head:
        return {}
    out: dict[str, tuple[float, str]] = {}
    cover: list[float] = []
    bases: list[float] = []
    for word in REST.sub("", report[head.end() :].strip().rstrip("=")).split():
        if m := WIND.match(word):
            speed = float(m[2]) * SPEED[m[4]]
            out["wind_speed_ms"] = (round(speed, 2), "")
            if m[1] != "VRB" and speed > 0:
                out["wind_dir_deg"] = (float(m[1]), "")
            if m[3]:
                out["wind_gust_ms"] = (round(float(m[3]) * SPEED[m[4]], 2), "")
        elif word == "CAVOK" or (m := METRES.match(word)):
            if "visibility_km" not in out:  # a second one is the lowest in some direction
                limit = word == "CAVOK" or m[1] == "9999"
                out["visibility_km"] = (10.0, ABOVE) if limit else (int(m[1]) / 1000, "")
        elif m := MILES.match(word):
            out["visibility_km"] = _from_miles(int(m[1]))
        elif m := TEMPS.match(word):
            out["air_temp_c"] = (_celsius(m[1]) + 0.0, "")
            if m[2]:
                out["dew_point_c"] = (_celsius(m[2]) + 0.0, "")
        elif re.fullmatch(r"Q\d{4}", word):
            out["pressure_msl_hpa"] = (float(word[1:]), "")
        elif re.fullmatch(r"A\d{4}", word):
            out["pressure_msl_hpa"] = (round(int(word[1:]) / 100 * INCH, 1), "")
        elif word in ("SKC", "CLR"):
            cover.append(COVER[word])
        elif m := CLOUD.match(word):
            cover.append(COVER[m[1]])
            if m[2]:
                bases.append(int(m[2]) * 100 * FOOT)
    if m := EXACT.search(report):  # tenths of a degree, in the remarks
        out["air_temp_c"] = (int(m[2]) / 10 * (-1 if m[1] == "1" else 1) + 0.0, "")
        out["dew_point_c"] = (int(m[4]) / 10 * (-1 if m[3] == "1" else 1) + 0.0, "")
    if cover:
        out["cloud_cover_pct"] = (max(cover), "")
    if bases:
        out["cloud_base_m"] = (round(min(bases)), "")
    return out


def when(report: str, asked: pd.Timestamp) -> tuple[str, pd.Timestamp] | None:
    """(airport, time): the report names day, hour and minute, so it is the last such time before ``asked``."""
    m = HEAD.match(report)
    if not m or m[1] not in AIRPORTS:
        return None
    first = asked.tz_convert("UTC").normalize().replace(day=1)
    for month in (
        first + pd.DateOffset(months=1),
        first,
        first - pd.DateOffset(months=1),
        first - pd.DateOffset(months=2),
    ):
        try:
            t = month.replace(day=int(m[2]), hour=int(m[3]), minute=int(m[4]))
        except ValueError:
            continue
        if t <= asked + AHEAD:
            return m[1], t
    return None


def meta(airport: str, variable: str) -> SeriesMeta:
    a, (unit, period, statistic) = AIRPORTS[airport], UNITS[variable]
    return SeriesMeta(
        f"{NAME}:{airport}:{variable}",
        domain=DOMAIN,
        station_id=airport,
        station_name=a.name,
        variable=variable,
        unit=unit,
        period=period,
        statistic=statistic,
        time_label="instant" if statistic == "instant" else "period_end",
        time_source="feed",
        lat=a.lat,
        lon=a.lon,
        extra={"arso_station": a.arso, "covariate_type": "past"},
    )


def tidy(
    reports: list[tuple[str, pd.Timestamp, dict[str, tuple[float, str]]]],
) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    rows = {  # of two reports of the same minute the later one, a correction, holds
        (f"{NAME}:{airport}:{variable}", t): (value, flag)
        for airport, t, values in reports
        for variable, (value, flag) in values.items()
        if math.isfinite(value)
    }
    df = pd.DataFrame(
        [(sid, t, value, flag) for (sid, t), (value, flag) in rows.items()],
        columns=["series_id", "timestamp", "value", "quality_flag"],
    )
    return df, [meta(*sid.split(":")[1:]) for sid in dict.fromkeys(df["series_id"])]


def parse_live(text: str, asked: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    found = [(w, read(line)) for line in lines if (w := when(line, asked))]
    if lines and not found:
        raise ValueError(f"no report of the airports in {len(lines)} lines")
    return tidy([(airport, t, values) for (airport, t), values in found])


def parse_past(text: str) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    table = csv.DictReader(io.StringIO(text))
    if table.fieldnames != ["station", "valid", "vsby", "metar"]:
        raise ValueError(f"not the table that was asked for: {text[:120]!r}")
    out = []
    for row in table:
        if row["station"] not in AIRPORTS or not row["metar"]:
            continue
        values = read(" ".join(row["metar"].split()) + " ")
        if "IEM_" in row["metar"]:  # written from an archive, with whole miles
            values.pop("visibility_km", None)
            if row["vsby"]:
                values["visibility_km"] = _from_miles(float(row["vsby"]))
        out.append((row["station"], pd.Timestamp(row["valid"], tz="UTC"), values))
    return tidy(out)


class Reports(RestingPoller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {"reports": FeedSpec(every=dt.timedelta(minutes=30), raw_every=1)}
    slack = 300.0

    def __init__(self, session: Any = None):
        self.session = session

    def early(self) -> bool:
        return self.now().minute % 30 < READY_MIN

    def poll(self, feeds, state, *, due_only):
        return {} if due_only and self.early() else super().poll(feeds, state, due_only=due_only)

    def _pause(self, feeds, state):
        return self.tick if self.early() else super()._pause(feeds, state)

    def ask(self, url: str, params: Any, timeout: float) -> bytes:
        self.session = self.session or get_session(retries=0, retry_429=False)  # one answer, not five more tries
        r = fetch(self.session, url, params=params, attempts=1, timeout=timeout, allow_redirects=False)
        return self.answer(r).content

    def hours(self) -> int:
        """Back to the last good answer, and one hour more for a report that came late."""
        last = self._notes().get("read_at")
        gap = (self.now() - pd.Timestamp(last)) / pd.Timedelta(hours=1) if last else 24
        return min(MOST_HOURS, math.ceil(gap) + 1)

    def fetch(self, feed: str) -> bytes | None:
        asked = self.now()
        page = self.ask(LIVE, {"ids": ",".join(AIRPORTS), "format": "raw", "hours": self.hours()}, 30)
        if not page.strip():
            raise ValueError("an empty answer")
        parse_live(page.decode("utf-8"), asked)  # an answer that cannot be read does not count as read
        self._note(read_at=asked.isoformat())
        return json.dumps({"asked": asked.isoformat(), "reports": page.decode("utf-8")}).encode()

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        d = json.loads(payload)
        return parse_live(d["reports"], pd.Timestamp(d["asked"]))

    def year(self, start: dt.date, end: dt.date) -> bytes:
        after = end + dt.timedelta(days=1)  # the end is not included
        params = [("station", code) for code, a in AIRPORTS.items() if a.first <= end.year]
        params += [("data", "vsby"), ("data", "metar"), ("tz", "Etc/UTC"), ("format", "onlycomma"), ("latlon", "no")]
        params += [("missing", "empty"), ("trace", "empty"), ("report_type", "3"), ("report_type", "4")]
        for n, d in (("1", start), ("2", after)):
            params += [(f"year{n}", str(d.year)), (f"month{n}", str(d.month)), (f"day{n}", str(d.day))]
        return self.ask(PAST, params, 300)


# ------------------------------------------------------------------ past years, once
PAUSE_HISTORY_S = 20.0


def plan(product: str, opts: Options) -> list[Chunk]:
    if product != "history":
        return []
    first = dt.date(min(a.first for a in AIRPORTS.values()), 1, 1)
    chunks = plan_years(
        max(first, opts.start or first),
        opts.end_or_yesterday(),
        name=lambda a, b, open_: f"history_{a.year}",
        today=opts.today,
    )
    return chunks[::-1]  # the newest years first


def history(opts: Options, reports: Reports | None = None) -> list[str]:
    reports = reports or Reports()
    asked = False
    metas: list[SeriesMeta] = []

    def one(c: Chunk) -> pd.DataFrame:
        nonlocal asked, metas
        path = source_dir(NAME) / "files" / "history" / f"{c.name}_{c.start:%Y%m%d}_{c.end:%Y%m%d}.csv"
        if not path.exists():
            if reports.rests():
                raise StopRun("refused less than 24 hours ago")
            time.sleep(PAUSE_HISTORY_S if asked else 0)
            asked = True
            try:
                page = reports.year(c.start, c.end)
                parse_past(page.decode("utf-8"))  # nothing is kept that is not such a table
            except Exception as e:  # whatever it is, nothing more is asked in this run
                log.error("[%s] %s: %s: %s", NAME, c.name, type(e).__name__, e)
                raise StopRun("a refusal or a fault") from e
            save_raw(page, NAME, f"history/{path.name}")
        df, metas = parse_past(path.read_text("utf-8"))
        return df

    def after(c: Chunk, df: pd.DataFrame | None) -> None:
        if df is not None and len(df):
            write_series_meta(NAME, metas)

    return run_chunks(NAME, plan("history", opts), one, opts, refresh_open_after=NEVER, after=after)


def run(product: str, opts: Options) -> list[str]:
    if product == "history":
        return history(opts)
    return [] if opts.dry_run else Reports().run_product(opts.once)
