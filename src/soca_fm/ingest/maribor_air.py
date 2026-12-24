"""Air at the two stations of NLZOH in Maribor, live and back to 2020 and before (D-213).

GET https://api.okolje.maribor.si/layers/subLayers/<station>/null                       the newest hour of each quantity
GET https://api.okolje.maribor.si/layers/data/<station>/<quantity>/<from>/<to>/-4380    hours, MM-DD-YYYY, at most 4,380

The data service of the city's map "Maribor - okolje in zdravje" (okolje.maribor.si/okolje), without a key. **Tezno** has
PM10, PM2.5, PM1, ozone, nitrogen dioxide, nitrogen oxides and temperature, **Pohorje** ozone. The map also shows three
stations of ARSO, which we have from ARSO and do not take.

- **Time:** the service writes "Z", but its hours are **local time, and name the end of the hour**. Shown at Vrbanski plato,
  ARSO's station on the same map: two weeks of ozone equal ``eea_aq`` in 100 % of the hours when moved by one hour in
  December and by two in July 2025, and by any other shift in at most 24 %. Tezno goes with it best by the same shifts.
- **The hour that comes twice in October is left out:** the service has one value named 2:00 for two hours, and does not
  say for which.
- **Raw values:** "Podatki so informativne narave in niso dokončno potrjeni", informative and not finally confirmed. So
  each has the flag ``preliminary``, those of past years too.
- **Wrong at the source** (D-218): nitrogen dioxide and oxides at Tezno in two spans (``ODD``) get the flag ``suspect``; the
  values stay as they came. ``mark_stored`` gives it to files that are on disk already, without a request. Tezno's temperature
  is too high; it has a sentence on its pages and is not compared (``registry.doubtful``).
- **PM10** has two numbers: the value of the hour, which is taken, and a mean over twelve hours for the city's index.
- **Requests:** live two an hour, and eight once a day for the last three days, for what came late. ``history``: about 110, once,
  by hand, ten seconds apart, the main quantities first. It ends at the first refusal or fault and when an answer takes over
  ten seconds; the next run goes on from there. Every answer is kept in ``files/`` and never asked for twice.
- **A refusal** (a redirect or any 4xx) stops live and history for 24 hours.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import time
from typing import Any, ClassVar, NamedTuple

import pandas as pd

from ._resting import RestingPoller
from .chunks import NEVER, Chunk, StopRun, plan_days, run_chunks
from .common import get_session, save_frame, save_raw, source_dir, write_series_meta
from .contract import Connector, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec

log = logging.getLogger("soca_fm.ingest")

NAME = "maribor_air"
DOMAIN = "aq"
DESCRIPTION = "Air at NLZOH's stations Tezno and Pohorje in Maribor, live"
AUTH = None
API = "https://api.okolje.maribor.si/layers"
MAP = "https://okolje.maribor.si/okolje/"
PROVENANCE = dict(
    publisher="Mestna občina Maribor, Skupna služba varstva okolja; measured by NLZOH (National Laboratory of Health, "
    "Environment and Food)",
    landing=MAP,
    endpoints=[f"{API}/subLayers/<station>/null", f"{API}/data/<station>/<quantity>/<from>/<to>/-4380"],
    docs=None,
    licence="not stated by the publisher",
    licence_short="not stated",
    licence_url="https://okolje.maribor.si/pravno-obvestilo",
    attribution="Mestna občina Maribor (okolje.maribor.si), measurements by NLZOH",
    conditions=["with a login only (D-213)", "informative values, not finally confirmed"],
    notes="The page of the legal notice is empty (read on 2026-12-24), and the data service has no robots.txt.",
    watch=["neither the municipality nor NLZOH states a licence, and they have not been asked yet"],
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
            every=dt.timedelta(hours=1),
            job=NAME,
            args="live",
            title="Maribor: air at Tezno and Pohorje",
            feeds={"now": dt.timedelta(hours=4), "late": dt.timedelta(hours=50)},
        ),
        Product("history", mode="import"),  # once, by hand
    ],
    default=("live",),
)
ZONE = "Europe/Ljubljana"
AHEAD = pd.Timedelta(minutes=10)  # their clock before ours
FROM_MINUTE = 15  # an hour is there by then
MOST = 4380  # values in one answer
LATE_DAYS = 3
SLOW_S = 10.0


class Station(NamedTuple):
    name: str
    lat: float
    lon: float
    first: dt.date  # from when on ``history`` asks
    quantities: tuple[str, ...]


class Quantity(NamedTuple):
    variable: str
    theirs: str  # unit on the page
    unit: str
    label: str


UG = "µg/m3"
QUANTITIES = {  # in the order in which the history is asked for
    "PM10": Quantity("pm10", UG, UG, "PM10"),
    "O3": Quantity("o3", UG, UG, "Ozone"),
    "NO2": Quantity("no2", UG, UG, "Nitrogen dioxide"),
    "PM2,5": Quantity("pm25", UG, UG, "PM2.5"),
    "NOX": Quantity("nox", UG, UG, "Nitrogen oxides"),
    "TEMP": Quantity("air_temp_c", "C°", "°C", "Air temperature"),
    "PM1": Quantity("pm1", UG, UG, "PM1"),
}
STATIONS = {  # positions of the map
    "TEZNO": Station("Maribor, Tezno (NLZOH)", 46.528566, 15.680000, dt.date(2020, 10, 17), tuple(QUANTITIES)),
    "POHORJE": Station("Pohorje (NLZOH)", 46.515789, 15.579091, dt.date(2018, 1, 1), ("O3",)),
}

# hours (UTC, both ends in) that are wrong at the source, found against ARSO's two stations in Maribor; they lie between gaps
ODD = (
    (pd.Timestamp("2022-09-06T12:00Z"), pd.Timestamp("2022-10-04T08:00Z")),  # two to four times the street with most traffic
    (pd.Timestamp("2024-05-27T08:00Z"), pd.Timestamp("2024-08-19T08:00Z")),  # near zero
)
ODD_SERIES = (f"{NAME}:TEZNO:no2", f"{NAME}:TEZNO:nox")


def _flags(df: pd.DataFrame) -> pd.Series:
    """The flag of each row: ``suspect`` in the spans of ``ODD``, else ``preliminary``."""
    ts = pd.to_datetime(df["timestamp"], utc=True)
    odd = pd.Series(False, index=df.index)
    for first, last in ODD:
        odd |= ts.between(first, last)
    return (odd & df["series_id"].isin(ODD_SERIES)).map({True: "suspect", False: "preliminary"}).astype(object)


def mark_stored() -> list[str]:
    """Write the stored tables again whose flags are not those of today; the loader then loads them. Safe to repeat. The names
    of the tables written:

        python -c "from soca_fm.ingest import maribor_air as m; print(m.mark_stored())"
    """
    done = []
    for path in sorted(source_dir(NAME).glob("history_tezno_no*.parquet")):
        df = pd.read_parquet(path)
        flags = _flags(df)
        if not flags.equals(df["quality_flag"].astype(object)):
            save_frame(df.assign(quality_flag=flags), NAME, path.stem)
            done.append(path.stem)
    return done


def hours(items: list[dict[str, Any]], asked: pd.Timestamp) -> pd.DataFrame:
    """[{time, value}] -> (timestamp in UTC, value); what is no whole hour, no single hour or still to come is left out."""
    if not items:
        return pd.DataFrame({"timestamp": pd.DatetimeIndex([], tz="UTC"), "value": pd.Series(dtype=float)})
    said = pd.to_datetime(pd.Series([str(i["time"]).removesuffix("Z") for i in items]), format="ISO8601")
    local = said.dt.tz_localize(ZONE, ambiguous="NaT", nonexistent="NaT")
    df = pd.DataFrame(
        {"timestamp": local.dt.tz_convert("UTC"), "value": pd.to_numeric([i["value"] for i in items], errors="coerce")}
    )
    odd = (said != said.dt.floor("h")) | (df["timestamp"] > asked + AHEAD)
    if odd.any():
        log.error("[%s] %d values are not of a whole hour, or of one to come: left out", NAME, int(odd.sum()))
    return df[~odd].dropna().drop_duplicates("timestamp", keep="last")


def meta(station: str, name: str) -> SeriesMeta:
    s, q = STATIONS[station], QUANTITIES[name]
    return SeriesMeta(
        f"{NAME}:{station}:{q.variable}",
        domain="meteo" if name == "TEMP" else DOMAIN,
        station_id=station,
        station_name=s.name,
        variable=q.variable,
        unit=q.unit,
        period="1 hour",
        statistic="mean",
        time_label="period_end",
        time_source="feed",
        lat=s.lat,
        lon=s.lon,
        extra={
            "label": q.label,
            "covariate_type": "past",
            "timestamp_note": "UTC, end of the hour; the service writes local time and calls it UTC",
        },
    )


def parse(answers: list[dict[str, Any]], asked: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    """``answers``: [{station, quantity, items: [{time, value}]}]."""
    frames, metas = [], []
    for a in answers:
        df = hours(a["items"], asked)
        if df.empty:
            continue
        m = meta(a["station"], a["quantity"])
        frames.append(df.assign(series_id=m.series_id))
        metas.append(m)
    empty = pd.DataFrame(columns=["series_id", "timestamp", "value", "quality_flag"])
    if not frames:
        return empty, metas
    out = pd.concat(frames, ignore_index=True)
    return out.assign(quality_flag=_flags(out))[list(empty.columns)], metas


def newest(station: str, layers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The answer of ``subLayers`` -> what ``parse`` reads. The long texts for the page are not kept."""
    out = []
    for x in layers:
        name, unit, data = x.get("name"), x.get("unit"), x.get("data")
        if name not in STATIONS[station].quantities or QUANTITIES[name].theirs != unit:
            log.error("[%s] %s: a quantity that is not known is left out: %s [%s]", NAME, station, name, unit)
        elif data:
            # not x["value"]: for PM10 that is a mean over twelve hours
            out.append(
                {"station": station, "quantity": name, "items": [{"time": data["time"], "value": data["value"]}]}
            )
    return out


class Air(RestingPoller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {
        "now": FeedSpec(every=dt.timedelta(hours=1), raw_every=1),
        "late": FeedSpec(every=dt.timedelta(days=1), raw_every=1),
    }
    slack = 300.0
    pause_s = 2.0  # between two requests

    def __init__(self, session: Any = None):
        self.session = session

    # ---- when
    def poll(self, feeds, state, *, due_only):
        if due_only and self.now().minute < FROM_MINUTE:
            return {}
        return super().poll(feeds, state, due_only=due_only)

    def _pause(self, feeds, state):
        if self.now().minute < FROM_MINUTE:
            return self.tick
        return super()._pause(feeds, state)

    # ---- what
    def ask(self, path: str) -> bytes:
        self.session = self.session or get_session(retries=0, retry_429=False)  # one answer, not five more tries
        r = fetch(self.session, f"{API}/{path}", attempts=1, timeout=30, allow_redirects=False)
        return self.answer(r).content

    def between(self, station: str, name: str, start: dt.date, end: dt.date) -> bytes:
        """The hours from the beginning of ``start`` to the end of ``end``, as the service gives them."""
        after = end + dt.timedelta(days=1)
        return self.ask(f"data/{station}/{name}/{start:%m-%d-%Y}/{after:%m-%d-%Y}/-{MOST}")

    def fetch(self, feed: str) -> bytes | None:
        if self.rests():  # the other feed was refused a moment ago
            return None
        out: list[dict[str, Any]] = []
        if feed == "now":
            for i, station in enumerate(STATIONS):
                time.sleep(self.pause_s if i else 0)
                out += newest(station, json.loads(self.ask(f"subLayers/{station}/null")))
            if not out:
                raise ValueError("no quantity that is known")
        else:
            today = self.now().tz_convert(ZONE).date()
            for station, s in STATIONS.items():
                for name in s.quantities:
                    time.sleep(self.pause_s if out else 0)
                    page = self.between(station, name, today - dt.timedelta(days=LATE_DAYS), today)
                    out.append({"station": station, "quantity": name, "items": items_of(page, station, name)})
        return json.dumps(out, ensure_ascii=False).encode()

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[SeriesMeta]]:
        return parse(json.loads(payload), fetched_at)


def items_of(page: bytes, station: str, name: str) -> list[dict[str, Any]]:
    """The answer of ``data`` -> [{time, value}]."""
    items = json.loads(page)["data"]
    if other := {i["layer"] for i in items} - {f"{station}/{name}"}:
        raise ValueError(f"asked for {station}/{name}, got {sorted(other)}")
    return [{"time": i["time"], "value": i["value"]} for i in items]


# ------------------------------------------------------------------ history, once
PAUSE_HISTORY_S = 10.0
DAYS = 180  # 4,321 hours: under what one answer holds


def plan(product: str, opts: Options) -> list[Chunk]:
    if product != "history":
        return []
    out = []
    for name, q in QUANTITIES.items():
        for station, s in STATIONS.items():
            if name in s.quantities:
                stem = f"history_{station.lower()}_{q.variable}"
                out += plan_days(
                    max(s.first, opts.start or s.first), opts.end_or_yesterday(), DAYS,
                    name=lambda a, b, open_, stem=stem: f"{stem}_{a:%Y%m%d}", today=opts.today, item=(station, name),
                )  # fmt: skip
    return out


def history(opts: Options, air: Air | None = None) -> list[str]:
    air = air or Air()
    asked = tired = False

    def one(c: Chunk) -> pd.DataFrame:
        nonlocal asked, tired
        station, name = c.item
        path = source_dir(NAME) / "files" / "history" / f"{c.name}_{c.end:%Y%m%d}.json"
        if not path.exists():
            if tired:
                raise StopRun(f"the last answer took over {SLOW_S:.0f} s: go on another time")
            if air.rests():
                raise StopRun("refused less than 24 hours ago")
            time.sleep(PAUSE_HISTORY_S if asked else 0)
            asked, began = True, time.monotonic()
            try:
                page = air.between(station, name, c.start, c.end)
            except Exception as e:  # whatever it is, nothing more is asked in this run
                log.error("[%s] %s: %s: %s", NAME, c.name, type(e).__name__, e)
                raise StopRun("a refusal or a fault") from e
            tired = time.monotonic() - began > SLOW_S
            items_of(page, station, name)  # nothing is kept that is not such an answer
            save_raw(page, NAME, f"history/{path.name}")
        items = items_of(path.read_bytes(), station, name)
        if len(items) >= MOST:
            raise ValueError(f"{len(items)} values: the answer is full, so its beginning may be missing")
        return parse([{"station": station, "quantity": name, "items": items}], air.now())[0]

    def after(c: Chunk, df: pd.DataFrame | None) -> None:
        write_series_meta(NAME, [meta(*c.item)])

    return run_chunks(NAME, plan("history", opts), one, opts, refresh_open_after=NEVER, after=after)


def run(product: str, opts: Options) -> list[str]:
    if product == "history":
        return history(opts)
    return [] if opts.dry_run else Air().run_product(opts.once)
