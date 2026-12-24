"""Air, weather and one river at the measuring stations that EIMV runs, live (D-208).

GET https://www.okolje.info/DbView/ajaxGenerateContent.php
    ?requestId=station-<code>-measure-all[-meteo|-hidro]&fromDate=dd.mm.yyyy&tinterval=1h

The Elektroinštitut Milan Vidmar measures for power plants, cities and factories: ten stations round the Šoštanj
power plant, and one each in Ljubljana (two), Celje, Medvode, Kidričevo and near Brestanica. One request gives one
table of one station and day, 24 rows of hourly means, under 1 kB compressed.

- **Requests:** air and water, 16 tables, once an hour; weather, 15 tables, every three hours; the day before once more
  in the morning, for what came late. About 540 a day, a second apart, from minute 27 on: an hour appears about 20
  minutes after its end. There is no ETag, and no request that gives more than one table.
- **A refusal** (401, 403, 429, another 4xx, a redirect) stops the job for 24 hours, a restart does not shorten that.
- **A fault** (5xx, no answer) ends the round at the first table; the next try is that of the next hour.
- **Time:** row n of a day is the hour that ends at n o'clock, UTC+1 the whole year. The labels are not to be trusted: on
  the day summer time begins the page has 25 rows (1, 3, 3, 4 ... 24, 1), of which the last is the next day's first, and
  on the day it ends 23. Shown against ``eea_aq`` at Bežigrad (2026) and Zavodnje (2010, 2012).
- **Raw values:** the page gives them as they come. Nothing says that they are validated.
- **Paka:** the page calls its temperature that of cooling water at the outlet. It is the river: over 117 hours it goes with
  ARSO's gauge at Šoštanj (0.96, the level 0.98). The level has a zero point of its own, so it is not ARSO's level.
  Turbidity is given in %, which cannot be turned into NTU.
- **Not taken:** ARSO's stations, which the site shows too, and tables without values (``TT``).

Places: EIMV's own reports of 2025 and 2026 (D96/TM), to a metre. None is known for Medvode, Kidričevo and Paka.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import logging
import re
import time
from typing import Any, ClassVar, NamedTuple

import pandas as pd

from . import updates
from .common import get_session
from .contract import Connector, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec, Poller

log = logging.getLogger("soca_fm.ingest")

NAME = "eimv"
DOMAIN = "aq"
DESCRIPTION = "Air, weather and the river Paka at EIMV's stations, live"
AUTH = None
SITE = "https://www.okolje.info"
URL = SITE + "/DbView/ajaxGenerateContent.php"
TERMS = SITE + "/index.php/o-nas/ostalo/pravno-pojasnilo"
PROVENANCE = dict(
    publisher="Elektroinštitut Milan Vidmar (EIMV)",
    landing=SITE,
    endpoints=[URL],
    docs=None,
    licence="Non-commercial use only; the notice of copyright is to be kept",
    licence_short="non-commercial",
    licence_url=TERMS,
    attribution="© Elektroinštitut Milan Vidmar - Vse pravice pridržane.",
    conditions=["non-commercial use only: with a login only (D-208)", "the notice of copyright stays with the values"],
    notes="Raw values, not validated. The terms say nothing about programs or databases; robots.txt leaves /DbView/ open.",
    watch=["EIMV has not been asked yet"],
    checked="2026-12-24",
)
HOUR = dt.timedelta(hours=1)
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
            every=HOUR,
            job=NAME,
            args="live",
            title="EIMV's stations: air, weather, Paka",
            feeds={"air": dt.timedelta(hours=4), "weather": dt.timedelta(hours=8)},
        )
    ],
)


class Station(NamedTuple):
    name: str
    lat: float | None = None
    lon: float | None = None
    altitude: int | None = None
    tables: tuple[str, ...] = ("", "-meteo")


STATIONS = {
    "YA": Station("Šoštanj", 46.37722, 15.05374, 362),
    "YB": Station("Topolšica", 46.40409, 15.02090, 399),
    "YC": Station("Zavodnje", 46.42826, 14.99836, 765),
    "YD": Station("Graška gora", 46.41462, 15.12401, 774),
    "YE": Station("Velenje", 46.36035, 15.11193, 389),
    "YF": Station("Lokovica, Veliki vrh", 46.35121, 15.04121, 555),
    "YG": Station("Pesje", 46.36631, 15.07984, 391),
    "YH": Station("Škale", 46.38425, 15.09473, 391),
    "YP": Station("Šoštanj, mobile station", 46.37454, 15.04787, 359),
    "YY": Station("Paka, Šoštanj", tables=("-hidro",)),
    "UM": Station("Sveti Mohor", 45.98883, 15.47650, 390),
    "ZC": Station("Ljubljana, Zadobrova", 46.07140, 14.58329, 280),
    "ZD": Station("Ljubljana, Tivolska in Vošnjakova", 46.05732, 14.50305, 280),
    "GA": Station("Celje, Gaji", 46.24251, 15.29040, 240),
    "ME": Station("Medvode"),
    "GB": Station("Kidričevo, Talum"),
}
MOBILE = "YP"  # moved from place to place: its place is that of the report of May 2026


class Column(NamedTuple):
    variable: str
    unit: str  # on the page
    label: str
    ours: str = ""  # our unit, if another
    times: float = 1


UG = "µg/m3"
COLUMNS = {
    "SO2": Column("so2", UG, "Sulphur dioxide"),
    "NO": Column("no", UG, "Nitrogen monoxide"),
    "NOx": Column("nox", UG, "Nitrogen oxides"),
    "NO2": Column("no2", UG, "Nitrogen dioxide"),
    "O3": Column("o3", UG, "Ozone"),
    "PM10": Column("pm10", UG, "PM10"),
    "PM2.5": Column("pm25", UG, "PM2.5"),
    "PM1_IMI": Column("pm1", UG, "PM1"),
    "PM10_IMI_20C": Column("pm10", UG, "PM10"),
    "Benzen": Column("benzene", UG, "Benzene"),
    "Toluen": Column("toluene", UG, "Toluene"),
    "MP Ksilen": Column("mp_xylene", UG, "Xylene (meta and para)"),
    "O-ksilen": Column("o_xylene", UG, "Xylene (ortho)"),
    "Etilbenzen": Column("ethylbenzene", UG, "Ethylbenzene"),
    "Temperatura zraka": Column("air_temp_c", "°C", "Air temperature"),
    "Relativna vlaga": Column("rh_pct", "%", "Relative humidity"),
    "Hitrost vetra": Column("wind_speed_ms", "m/s", "Wind speed"),
    "Smer vetra": Column("wind_dir_deg", "o", "Wind direction", "°"),
    "TEMPERATURA HLADILNE VODE_HYD_IZSTOP": Column("water_temp_c", "°C", "Water temperature"),
    "NIVO GLADINE_HYD": Column("water_level_cm", "m", "Water level", "cm", 100),
    "Motnost": Column("turbidity_pct", "%", "Turbidity"),
    "PH_HYD": Column("ph", "", "pH", "1"),
}
FEEDS = {"air": ("", "-hidro"), "weather": ("-meteo",)}
FROM_MINUTE = 27
AGAIN_FROM = 6  # o'clock, UTC+1: from then on the day before is asked for once more
REST = pd.Timedelta(hours=24)
_ROW = re.compile(r"<tr\b.*?</tr>", re.S | re.I)
_CELL = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.S | re.I)
_HOUR = re.compile(r"(\d{1,2}):00")


class Refused(RuntimeError):
    """The site does not want the request: nothing is asked for a day."""


def rows_of(page: str) -> list[list[str]]:
    rows = [
        [" ".join(html.unescape(re.sub(r"<[^>]+>", "", c)).split()) for c in _CELL.findall(r)]
        for r in _ROW.findall(page)
    ]
    return [r for r in rows if any(r)]


def read(page: str, day: dt.date) -> list[tuple[str, pd.Timestamp, float]]:
    """A table -> (column of the page, end of the hour in UTC, value); a page without a table has none."""
    rows = rows_of(page)
    if not rows:
        return []
    names, units = rows[0][1:], (rows[1][1:] if len(rows) > 1 else [])
    hours = [r for r in rows[2:] if r[0] and _HOUR.fullmatch(r[0])]
    labels = [int(r[0].split(":")[0]) for r in hours]
    if len(names) != len(units) or not 23 <= len(hours) <= 25 or labels[0] != 1:
        raise ValueError(f"the table of {day} is not the one that is known: {rows[:3]}")
    if len(hours) == 24 and labels != list(range(1, 25)):
        raise ValueError(f"the hours of {day} are {labels}")
    use = {}
    for i, (name, unit) in enumerate(zip(names, units, strict=True), start=1):
        if name not in COLUMNS or COLUMNS[name].unit != unit:
            log.error("[%s] a column that is not known is left out: %s [%s]", NAME, name, unit)
        else:
            use[i] = name
    midnight = pd.Timestamp(day, tz="UTC") - pd.Timedelta(hours=1)  # of UTC+1
    out = []
    for n, row in enumerate(hours[:24], start=1):  # by its place, not by its label
        for i, name in use.items():
            text = row[i] if i < len(row) else ""
            if text not in ("", "-"):
                out.append((name, midnight + pd.Timedelta(hours=n), float(text.replace(",", "."))))
    return out


def parse(answers: list[dict[str, str]], asked: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    rows, metas, bad = [], {}, 0
    for a in answers:
        s = STATIONS[a["station"]]
        try:
            values = read(a["page"], dt.date.fromisoformat(a["day"]))
        except ValueError as e:  # one table in another form does not cost the others
            log.error("[%s] %s%s cannot be read: %s", NAME, a["station"], a["table"], e)
            bad += 1
            continue
        for name, at, value in values:
            if at > asked:
                continue
            c = COLUMNS[name]
            key = f"{NAME}:{a['station']}:{c.variable}"
            rows.append((key, at, round(value * c.times, 6)))
            metas[key] = SeriesMeta(
                key,
                domain="hydro" if a["table"] == "-hidro" else "meteo" if a["table"] == "-meteo" else "aq",
                station_id=a["station"],
                station_name=s.name,
                variable=c.variable,
                unit=c.ours or c.unit,
                period="1 hour",
                statistic="mean",
                time_label="period_end",
                time_source="feed",
                lat=s.lat,
                lon=s.lon,
                extra={
                    "label": c.label,
                    "elevation": s.altitude,
                    "covariate_type": "past",
                    "timestamp_note": "UTC, end of the hour; the page counts hours in UTC+1 the whole year",
                },
            )
    if bad and bad == len(answers):
        raise ValueError("no table can be read")
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), list(metas.values())


class Eimv(Poller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {
        "air": FeedSpec(every=HOUR, raw_every=1),
        "weather": FeedSpec(every=3 * HOUR, raw_every=1),
    }
    slack = 300.0
    pause_s = 1.0  # between two requests

    def __init__(self, session: Any = None):
        self.session = session

    # ---- what outlives a restart: until when nothing is asked, and which days were asked for again
    def _notes(self) -> dict[str, Any]:
        try:
            return json.loads((self.root / "notes.json").read_text("utf-8"))
        except (OSError, ValueError):
            return {}

    def _note(self, **new: Any) -> None:
        updates._save_state(self.root / "notes.json", {**self._notes(), **new})

    def rests(self) -> bool:
        until = self._notes().get("rest_until")
        return bool(until) and self.now() < pd.Timestamp(until)

    # ---- when
    def poll(self, feeds, state, *, due_only):
        if self.rests() or (due_only and self.now().minute < FROM_MINUTE):
            return {}
        return super().poll(feeds, state, due_only=due_only)

    def _pause(self, feeds, state):
        minute = self.now().minute
        if self.rests() or minute < FROM_MINUTE:
            return self.tick
        return super()._pause(feeds, state)

    # ---- what
    def _ask(self, station: str, table: str, day: dt.date) -> str:
        r = fetch(
            self.session,
            URL,
            attempts=1,
            timeout=30,
            allow_redirects=False,
            params={
                "requestId": f"station-{station}-measure-all{table}",
                "fromDate": f"{day:%d.%m.%Y}",
                "tinterval": "1h",
            },
        )
        if 300 <= r.status_code < 500:
            raise Refused(f"HTTP {r.status_code}")
        r.raise_for_status()
        try:
            return r.content.decode("utf-8")
        except UnicodeDecodeError:  # Kidričevo
            return r.content.decode("cp1250")

    def fetch(self, feed: str) -> bytes | None:
        if self.rests():  # the other feed was refused a moment ago
            return None
        self.session = self.session or get_session(retries=0, retry_429=False)  # one answer, not five more tries
        clock = self.now() + pd.Timedelta(hours=1)  # the page's
        today = (clock - pd.Timedelta(hours=1)).date()  # just after midnight the last hour is still to come
        yesterday = today - dt.timedelta(days=1)
        again = clock.hour >= AGAIN_FROM and self._notes().get(feed) != yesterday.isoformat()
        answers = []
        for day in [today, *([yesterday] if again else [])]:
            for code, s in STATIONS.items():
                for table in s.tables:
                    if table not in FEEDS[feed]:
                        continue
                    if answers:
                        time.sleep(self.pause_s)
                    try:
                        page = self._ask(code, table, day)
                    except Refused as e:
                        self._note(rest_until=(self.now() + REST).isoformat(), why=str(e))
                        raise RuntimeError(f"EIMV refused ({e}): nothing is asked for 24 hours") from e
                    answers.append({"station": code, "table": table, "day": day.isoformat(), "page": page})
        if again:
            self._note(**{feed: yesterday.isoformat()})
        return json.dumps(answers, ensure_ascii=False).encode()

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        return parse(json.loads(payload), fetched_at)


def run(product: str, opts: Options) -> list[str]:
    if opts.dry_run:
        return []
    poller = Eimv()
    if not opts.once:
        poller.run()  # for ever
    if poller.rests():
        raise RuntimeError(f"EIMV refused: nothing is asked until {poller._notes()['rest_until']}")
    stats = poller.run(once=True)
    if any(n < 0 for n in stats.values()):
        raise RuntimeError("EIMV's tables could not be read")
    return [f"_polls/{k}" for k, n in stats.items() if n > 0]
