"""ARSO meteorological archive (WebMet "Arhiv"), no auth.

  locations.xml?d1=..&d2=..&type=<station types>&lang=si          station list
  data.xml?lang=si&vars=<pids>&group=<gid>&type=<dataset>&id=<ids>&d1=..&d2=..

Datasets (station types: 4 automatic, 3 main, 2 climatological, 1 precipitation):
  halfhourly  automatic stations — 30-min until 2020, 10-min from 2021 (type 4)
  daily       1948→ (types 1,2,3)
  monthly     1948→ (types 1,2,3)
  main        the daily values of the main stations that still report (MAIN), kept up to date by the job
              arso_meteo_main: one request per station and day, only for the days not yet whole (D-151)

Payload is a JS object literal inside XML CDATA (``AcademaPUJS.set({...})``).
Time keys = minutes since 1800-01-01 00:00 in FIXED CET (UTC+1, no DST).
A half-hourly mean, sum, highest or lowest value belongs to the interval that ENDS at its time stamp; the values "termin"
are of that moment. ARSO's word for it we do not have; what our data show (24 December 2026):
- means of temperature fit the momentary values before the stamp at every station, in five periods from 2016 to 2026;
- the middle of the sun's energy on clear days lies 15 minutes after true noon for half hours, and the stamps are those of live;
- rain against the daily amounts: "end" is nearer in 70 % of 5,715 station days. Open: at Rateče only in 18 %.
The registry sets the label (``normalise._time_label``).
The backend times out after ~15 s (HTTP 502): chunk 10-min data by ≤1 month
and daily data by ≤5 years, requests sequential. Lag ≈ 1 day.
Politeness: one worker by default and a pause of --pause seconds (default 15, so at
most 4 requests a minute) after every response; a failed chunk is retried once, at the
same pace. After OUTAGE_AFTER consecutive failures the run pauses OUTAGE_PAUSE_MIN
minutes and sends one request; each further failure doubles the pause, up to
OUTAGE_PAUSE_MAX_MIN. How much is asked for at once follows the time ARSO needs, after errors it is left in
peace for a day, and after a refusal until a person lets it go on (_arso_calm). All requests also pass the gate shared by every ARSO job
(_arso_net: 20 s apart, daily limit, fallback through atena) (the backend was down most of 2026-12-18, and ARSO then stopped
answering sentinel altogether), rather than walking through every station.
Order: newest years first, for all stations, then back in time; daily and monthly are
fetched BLOCK_YEARS years per request. The station list depends on d1 and d2: a station is asked only for
the periods (PERIOD_YEARS) in which it is listed. ``id`` takes two stations, no more: the server answers for the
first two and leaves the others out without a word (measured 2026-12-24).
A block of years with any failed chunk is neither saved nor marked empty, so the next
run fetches it again: saved years are complete, empty markers mean "no data".
License: free reuse with attribution "Vir: ARSO" (ZDMHOSS čl. 14).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache, partial
from pathlib import Path

import pandas as pd
import requests

from . import chunks
from ._arso_calm import Calm
from ._arso_net import arso_session, backfill, long_sleep, turn
from .chunks import Chunk
from .common import (
    mark_empty,
    out_path,
    pending_requests,
    restore_requests,
    save_frame,
    source_dir,
    write_series_meta,
)
from .contract import Alias, Connector, Download, Opt, Options, Product
from .meta import SeriesMeta
from .textutil import to_number
from .timeutil import cet_to_utc, local_day_label

NAME = "arso_meteo"
DOMAIN = "meteo"
DESCRIPTION = "ARSO station archive: 10/30-min automatic stations (1990s→), daily/monthly climate (1948→)"
AUTH = None
PROVENANCE = dict(
    publisher="Agencija Republike Slovenije za okolje (ARSO, Slovenian Environment Agency)",
    landing="https://meteo.arso.gov.si/met/sl/archive/",
    endpoints=["https://meteo.arso.gov.si/webmet/archive"],
    licence="CC BY 4.0 (ARSO lists its monitoring data on OPSI as 'Priznanje avtorstva (CC BY 4.0)', "
    "no restrictions, cite the source); the ARSO pages themselves state no licence",
    licence_url="https://podatki.gov.si/dataset/podatki-o-meritvah-na-samodejnih-meteoroloskih-postajah",
    attribution="Vir: ARSO",
    checked="2026-12-19",
)

BASE = "https://meteo.arso.gov.si/webmet/archive"
EPOCH = pd.Timestamp("1800-01-01")

# dataset -> (group, default var pids, default station types, chunk days, default start)
DATASETS = {
    # p mean, T2m inst/mean/min/max, RH inst, precip, wind mean/dir/max, global/diffuse rad
    "halfhourly": ("halfhourlyData0", "12,2,15,16,17,4,26,21,23,24,27,28", "4", 31, "1991-01-01"),
    # Tmean, Tmax, Tmin, Tmin5cm, precip 24h@07, snow total, new snow, sunshine, cloud, RH, p, wind
    "daily": ("dailyData0", "35,38,36,37,85,88,89,41,46,40,33,43", "1,2,3", 5 * 366, "1948-01-01"),
    # Tmean, mean Tmax, mean Tmin, abs Tmax, abs Tmin, precip total, max daily precip, sunshine, cloud, max snow
    "monthly": ("monthlyData0", "101,105,106,108,110,136,137,129,133,140", "1,2,3", 200 * 366, "1948-01-01"),
}
# Years fetched together per station (files stay one per year). Measured 2026-12-19: daily 5 years
# 5.7 s (1 year: 1.5 s), 10-min 1 month 6.7 s; the backend gives up at ~15 s. 2026-12-24: daily 12 years of a
# precipitation station 9.5 s, monthly 35 years of two main stations 1.9 s.
BLOCK_YEARS = {"halfhourly": 1, "daily": 5, "monthly": None}  # None: all years
PERIOD_YEARS = 5  # one station list for each: 1950-1954, 1955-1959, ...
LIST_AGE = {
    True: dt.timedelta(days=30),
    False: dt.timedelta(days=365),
}  # a list is asked again; True: the running period
OUTAGE_AFTER = 5  # consecutive failed requests that count as a backend outage
OUTAGE_PAUSE_MIN = 15  # minutes to wait before trying again; doubles while the outage lasts
OUTAGE_PAUSE_MAX_MIN = 240
RECHECK_DAYS = 30  # a still-open year without data (closed station) is asked again after this
TIMEOUT_S = 60.0
PAIR_YEARS = 2  # daily: two stations in a request only for so many years (2 s; five years: 7 to 15 s)
ATTEMPTS = 2  # per chunk, each paced like any other request
STATION_TYPES = {"1": "precipitation", "2": "climatological", "3": "main", "4": "automatic"}
log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
def js_literal_to_obj(text: str):
    """Parse the ``AcademaPUJS.set({...})`` JS object literal into Python."""
    m = re.search(r"AcademaPUJS\.set\(\s*(\{.*\})\s*\)", text, re.S)
    if not m:
        raise ValueError("unexpected WebMet payload: " + text[:200])
    src, out, i, n = m.group(1), [], 0, len(m.group(1))
    while i < n:  # quote bare keys outside of string literals
        c = src[i]
        if c == '"':
            j = i + 1
            while src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            out.append(src[i : j + 1])
            i = j + 1
        elif c.isalpha() or c == "_":
            j = i
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            k = j
            while k < n and src[k].isspace():
                k += 1
            word = src[i:j]
            out.append(f'"{word}"' if k < n and src[k] == ":" else word)
            i = j
        else:
            out.append(c)
            i += 1
    return json.loads("".join(out))


def _station_cache(d1, d2, types):
    from .common import CACHE_DIR

    return CACHE_DIR / f"arso_meteo_stations_{types.replace(',', '+')}_{d1:%Y%m%d}_{d2:%Y}.json"


def stations(sess, d1: dt.date, d2: dt.date, types: str, timeout: float = 120) -> pd.DataFrame:
    r = sess.get(
        f"{BASE}/locations.xml",
        params={"d1": d1.isoformat(), "d2": d2.isoformat(), "type": types, "lang": "si"},
        timeout=timeout,
        allow_redirects=False,
    )
    _sent_elsewhere(r)
    r.raise_for_status()
    r.encoding = "utf-8"
    pts = js_literal_to_obj(r.text).get("points", {})
    df = pd.DataFrame([{"id": k.lstrip("_"), **v} for k, v in pts.items()])
    try:  # station ids for plan() (the dashboard), so it need not ask the slow WebMet backend
        f = _station_cache(d1, d2, types)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(sorted(df["id"].astype(str))) if len(df) else "[]")
    except OSError as e:  # the list is a convenience for the dashboard
        log.warning("station list not kept: %s", e)
    return df


def station_ids_cached(d1: dt.date, d2: dt.date, types: str, dataset: str = "*") -> list[str]:
    """Station ids without asking WebMet: the list kept by the last run with these arguments, else
    the ids already in the archive. (A run asks WebMet and renews the list.)"""
    f = _station_cache(d1, d2, types)
    if f.exists():
        return json.loads(f.read_text())
    d = source_dir(NAME)
    seen = {p.name.split(".")[0].split("_")[1] for p in d.glob(f"{dataset}_*_*.*")}
    seen |= {p.name.split("_")[1] for p in (d / "_empty").glob(f"{dataset}_*_*")}
    seen |= {p.name.split("_")[1] for p in (d / "_empty_open").glob(f"{dataset}_*_*")}
    return sorted(seen)


def _periods(start: dt.date, end: dt.date) -> list[int]:
    """The first years of the periods from ``start`` to ``end``, the newest first."""
    return list(range(end.year - end.year % PERIOD_YEARS, start.year - PERIOD_YEARS, -PERIOD_YEARS))


def _list_file(types: str, y0: int) -> Path:
    from .common import CACHE_DIR

    return CACHE_DIR / f"arso_meteo_listed_{'4' if types == '4' else '1+2+3'}_{y0}.json"


def _listed_cached(types: str, y0: int, today: dt.date | None = None) -> list[dict] | None:
    """The stations listed in a period, as kept; None when not kept or, with ``today``, too old."""
    try:
        kept = json.loads(_list_file(types, y0).read_text("utf-8"))
        asked = dt.date.fromisoformat(kept["asked"])
    except (OSError, ValueError, KeyError):
        return None
    if today and today - asked > LIST_AGE[asked.year < y0 + PERIOD_YEARS]:
        return None
    return [s for s in kept["stations"] if str(s.get("type")) in types.split(",")]


def _ask_listed(sess, types: str, y0: int, today: dt.date) -> list[dict]:
    """An empty list is not kept: the next run asks again."""
    last = min(dt.date(y0 + PERIOD_YEARS - 1, 12, 31), today - dt.timedelta(days=1))
    df = stations(sess, dt.date(y0, 1, 1), last, "4" if types == "4" else "1,2,3")
    if df.empty:
        log.warning("no station is listed from %d on; the period is left out in this run", y0)
        return []
    f = _list_file(types, y0)
    part = f.with_name(f.name + ".part")
    part.write_text(json.dumps({"asked": today.isoformat(), "stations": df.to_dict("records")}, default=str), "utf-8")
    part.replace(f)
    return _listed_cached(types, y0) or []


def parse_data(obj: dict, dataset: str) -> pd.DataFrame:
    params = obj.get("params", {})
    rows = []
    for sid, recs in obj.get("points", {}).items():
        st = sid.lstrip("_")
        for tkey, vals in recs.items():
            minutes = int(tkey.lstrip("_"))
            for pk, v in vals.items():
                if pk in params:
                    rows.append((st, minutes, params[pk]["name"], v))
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["station", "minutes", "var", "value"])
    local_cet = EPOCH + pd.to_timedelta(df["minutes"], unit="min")
    if dataset == "halfhourly":  # instantaneous → true UTC (fixed CET all year, D-004)
        df["timestamp"] = cet_to_utc(local_cet)
    else:  # daily/monthly: period label (local calendar day/month)
        df["timestamp"] = local_day_label(local_cet)
    df["series_id"] = f"arso:meteo:{dataset}:" + df["station"] + ":" + df["var"]
    return df[["series_id", "timestamp", "value"]]


NO_GUST = 999.0  # m/s: what the half-hourly archive has for a gust that was not measured
MEAN_LIMIT = 60.0  # m/s: no mean wind of ten minutes or half an hour here comes near it
# Times in which nobody can tell the right gusts of a station from the wrong ones: (station, from, to, why), in UTC and with
# both ends. Only the gusts; the mean wind shows nothing odd. To undo one: take its line out and take the mark
# "invalid" from the gusts of that time in the files (``quality_flag``) and in the store (``loader.set_flags``).
BAD_GUSTS = [
    ("1859", "2018-05-05 17:30", "2018-05-05 22:00", "Ptuj (Terme): up to 48.9 m/s with a mean wind of 0.3 m/s or less"),
    ("1859", "2019-05-19 00:00", "2019-09-25 23:59", "Ptuj (Terme): up to 50 m/s in calm air, to the end of the series"),
    ("2299", "2016-04-25 00:00", "2016-05-15 23:59", "Lendava - Terme: up to 37.1 m/s with a mean wind of 3 m/s"),
    ("1836", "2015-08-18 00:00", "2015-09-03 23:59", "Maribor - Tabor: up to 27 m/s with a mean wind of 0.3 m/s"),
]
# Times in which the wind sensor was dead: gust and mean are exactly 0 all the time. Only these zeros; undone the same way.
DEAD_WIND = [
    ("2299", "2016-05-15 10:30", "2016-05-26 08:00", "Lendava - Terme: 0 for eleven days, then no values until 15 June"),
]


@lru_cache
def single_gusts() -> pd.DataFrame:
    """Single false gusts (``assets/arso_gusts.csv``: station, time in UTC, value, reason), with their series. A list and no
    rule: the gust of a thunderstorm can look much like them. One whose value ARSO has corrected since is left alone."""
    with (Path(__file__).parent / "assets" / "arso_gusts.csv").open(encoding="utf-8", newline="") as f:
        t = pd.read_csv(f, dtype={"station": str})
    key = "arso:meteo:halfhourly:" + t["station"] + ":veter_max_hitrost"
    return t.assign(series_id=key, timestamp=pd.to_datetime(t["time"], utc=True))


def mark_wind(df: pd.DataFrame) -> pd.DataFrame:
    """Half-hourly gusts that are no measurement, marked ``invalid``: 999, and those of ``BAD_GUSTS``, and
    the zeros of ``DEAD_WIND``, the mean too, and the ``single_gusts``. The mean wind beside
    a 999 is marked only where it is spoilt: above ``MEAN_LIMIT``, or three times the nearest mean within an hour
    that has no 999 beside it (ten minutes in which one reading of many was 999 can have a mean of 14)."""
    parts = df["series_id"].str.extract(r"^arso:meteo:halfhourly:([^:]+):(veter_max_hitrost|veter_hitrost)$")
    station, gust, mean = parts[0], parts[1].eq("veter_max_hitrost"), parts[1].eq("veter_hitrost")
    value, ts = pd.to_numeric(df["value"], errors="coerce"), pd.to_datetime(df["timestamp"], utc=True)
    none = gust & value.eq(NO_GUST)
    wrong, here_too = none.copy(), set(station[gust].unique())
    for sid, a, b, _ in BAD_GUSTS:
        wrong |= gust & station.eq(sid) & value.notna() & ts.between(pd.Timestamp(a, tz="UTC"), pd.Timestamp(b, tz="UTC"))
    for sid, a, b, _ in DEAD_WIND:
        dead = (gust | mean) & station.eq(sid) & value.eq(0)
        wrong |= dead & ts.between(pd.Timestamp(a, tz="UTC"), pd.Timestamp(b, tz="UTC"))
    for g in single_gusts().itertuples():
        if g.station in here_too:
            wrong |= gust & station.eq(g.station) & ts.eq(g.timestamp) & value.eq(g.value)
    for sid in station[none].unique():
        here = pd.DataFrame({"ts": ts, "value": value, "row": range(len(df))})[mean & station.eq(sid) & value.notna()]
        beside = here["ts"].isin(ts[none & station.eq(sid)])
        near = pd.merge_asof(
            here[beside].sort_values("ts"),
            here[~beside].sort_values("ts")[["ts", "value"]].rename(columns={"value": "near"}),
            on="ts",
            direction="nearest",
            tolerance=pd.Timedelta("1h"),
        )
        spoilt = near["value"].gt(MEAN_LIMIT) | near["value"].gt(3 * near["near"].clip(lower=1.0))
        wrong.iloc[near.loc[spoilt, "row"].to_numpy(dtype=int)] = True
    if not wrong.any():
        return df
    flags = df["quality_flag"] if "quality_flag" in df else pd.Series(None, index=df.index, dtype=object)
    return df.assign(quality_flag=flags.astype(object).mask(wrong, "invalid"))


class Pacer:
    """Serialises requests, sleeps `pause` s after each response, and waits out outages:
    after OUTAGE_AFTER consecutive failures every worker pauses OUTAGE_PAUSE_MIN minutes,
    doubling up to OUTAGE_PAUSE_MAX_MIN until a request succeeds."""

    def __init__(self, pause: float):
        self.pause = pause
        self.fails = 0
        self.took = 0.0  # seconds of the last answer, without the pauses
        self.outage_min = OUTAGE_PAUSE_MIN
        self.lock = threading.Lock()

    def __enter__(self):
        self.lock.acquire()
        if self.fails >= OUTAGE_AFTER:
            log.warning("WebMet: %d consecutive failures — backend down? pausing %d min", self.fails, self.outage_min)
            long_sleep(self.outage_min * 60, "WebMet does not answer")
            self.outage_min = min(self.outage_min * 2, OUTAGE_PAUSE_MAX_MIN)
            self.fails = OUTAGE_AFTER - 1  # one more failure pauses again
        return self

    def __exit__(self, exc_type, *exc):
        if exc_type:
            self.fails += 1
        else:
            self.fails, self.outage_min = 0, OUTAGE_PAUSE_MIN
        time.sleep(self.pause)
        self.lock.release()
        return False


def fetch(sess, lim, dataset: str, vars_: str, station: str, a: dt.date, b: dt.date):
    group = DATASETS[dataset][0]
    with lim:
        lim.took = TIMEOUT_S  # until there is an answer
        r = sess.get(
            f"{BASE}/data.xml",
            params={
                "lang": "si",
                "vars": vars_,
                "group": group,
                "type": dataset,
                "id": station,
                "d1": a.isoformat(),
                "d2": b.isoformat(),
            },
            timeout=TIMEOUT_S,
            allow_redirects=False,
        )
        lim.took = r.elapsed.total_seconds()
        if r.status_code == 502:
            raise TimeoutError(f"502 for {station} {a}..{b} (backend timeout or outage)")
        _sent_elsewhere(r)
        r.raise_for_status()
    r.encoding = "utf-8"
    obj = js_literal_to_obj(r.text)
    return obj, parse_data(obj, dataset)


def _sent_elsewhere(r: requests.Response) -> None:
    """A redirect is not followed: the archive answers by itself, a page that turns us away does not."""
    if 300 <= r.status_code < 400:
        raise requests.HTTPError(f"HTTP {r.status_code}: sent elsewhere", response=r)


# --------------------------------------------------------------------------- #
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    lane="arso",
    products=[
        *[Product(d, mode="backfill") for d in DATASETS],
        # the archives above read an open year once; the main stations are kept up to date (D-151)
        Product(
            "main",
            mode="periodic",
            every=dt.timedelta(minutes=30),  # looks whether a station was not yet asked today
            job="arso_meteo_main",
            # early: ARSO's archive often gives up between 11:00 and 17:00 local time (D-151, changed 28 December 2026)
            args="--dataset main --between 03:30-06:00",
            title="ARSO main weather stations: daily values",
            timeout=dt.timedelta(hours=10),  # each request waits for a unit of the archive that is running
            late=dt.timedelta(days=2),  # after MAIN_QUIET
            chunked=False,
        ),
    ],
    default=("halfhourly",),
    options=[
        Opt("--stations", default="all", help="'all' or comma-separated WebMet ids"),
        Opt("--station-types", help="override, e.g. '3' for main stations"),
        Opt("--vars", help="override var pids, comma-separated"),
        Opt("--chunk-days", type=int),
        Opt(
            "--workers",
            type=int,
            default=1,
            help="parallel stations; requests stay serialised, so >1 only overlaps parsing",
        ),
        Opt("--pause", type=float, default=15.0, help="seconds to wait after each response"),
        Opt("--list-stations", action="store_true"),
        Opt("--between", help="main: ask only between these times of the day (UTC), 03:30-06:00"),
    ],
    aliases=[Alias("--dataset", to="product")],
    # the commands of the scheduler's download queue, in this order: half-hourly needs by far the most requests
    downloads=[
        Download("--dataset daily --station-types 3", queue="noauth:arso_meteo"),
        Download("--dataset daily --station-types 1,2 --start 2015-01-01", queue="noauth:arso_meteo"),
        Download("--dataset monthly", queue="noauth:arso_meteo"),
        Download("--dataset daily --station-types 1,2 --end 2014-12-31", queue="noauth:arso_meteo"),
        Download("--dataset halfhourly --start 2015-01-01", queue="noauth:arso_meteo"),
        Download("--dataset halfhourly --start 1991-01-01 --end 2014-12-31", queue="noauth:arso_meteo"),
    ],
)
RECHECK = dt.timedelta(days=RECHECK_DAYS)
OVERLAP = dt.timedelta(days=7)  # asked again before the newest value we have: what came late, or was corrected
SETTLE = dt.timedelta(days=31)  # a year is open as long (``_blocks``)
PERIOD = {"halfhourly": None, "daily": "1 day", "monthly": "1 month"}  # halfhourly: 30 min, 10 min from 2021
TIME_LABEL = {"halfhourly": None, "daily": "local_day", "monthly": "period_start"}
FREQ = {"halfhourly": "10min (2021→) / 30min", "daily": "1D", "monthly": "1M"}


def _span(product: str, opts: Options) -> tuple[dt.date, dt.date, str]:
    """(first day, last day, station types) of a run."""
    _, _, types, _, dstart = DATASETS[product]
    return opts.start or dt.date.fromisoformat(dstart), opts.end_or_yesterday(), opts.get("station_types") or types


def _blocks(
    product: str, listed: dict[str, set[int]], start: dt.date, end: dt.date, today: dt.date
) -> list[list[Chunk]]:
    """One block per station and BLOCK_YEARS years (one request series), one chunk (file) per year:
    newest years first, for all stations, then back in time. ``listed``: the periods of each station; years
    outside them are not asked for.

    A year is open while it ends less than 30 days before yesterday. An open year on disk is not
    fetched again; one that had no data is asked again after RECHECK_DAYS."""
    size = BLOCK_YEARS[product] or end.year + 1  # one block from the year 0
    cutoff = today - dt.timedelta(days=31)
    out = []
    for first in range(end.year - end.year % size, start.year - size, -size):
        y0, y1 = max(first, start.year), min(first + size - 1, end.year)
        for sid, periods in listed.items():
            years = [y for y in range(y0, y1 + 1) if y - y % PERIOD_YEARS in periods]
            if not years:
                continue
            out.append(
                [
                    Chunk(
                        f"{product}_{sid}_{y}",
                        max(start, dt.date(y, 1, 1)),
                        min(end, dt.date(y, 12, 31)),
                        min(end, dt.date(y, 12, 31)) >= cutoff,
                        (sid, y),
                        settle=SETTLE,
                    )
                    for y in years
                ]
            )
    return out


def plan(product: str, opts: Options) -> list[Chunk]:
    """The files of a run, from the station list of the last run (or the stations in the archive)."""
    if product == "main":  # adds to the files of "daily"; what is due is told by ``_run_main``
        return []
    start, end, types = _span(product, opts)
    periods = _periods(start, end)
    kept = {y0: _listed_cached(types, y0) for y0 in periods}
    if all(k is not None for k in kept.values()):
        listed = _by_station(kept)
    else:  # not asked by period yet
        listed = {i: set(periods) for i in station_ids_cached(start, end, types, product)}
    return [c for b in _blocks(product, _wanted(listed, opts), start, end, opts.today) for c in b]


def _by_station(lists: dict[int, list[dict] | None]) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    for y0, rows in lists.items():
        for s in rows or []:
            out.setdefault(str(s["id"]), set()).add(y0)
    return out


def _wanted(listed: dict[str, set[int]], opts: Options) -> dict[str, set[int]]:
    if opts.get("stations", "all") == "all":
        return listed
    return {i: p for i, p in listed.items() if i in opts.stations.split(",")}


def _pairs(product: str, blocks: list[list[Chunk]], light: set[str]) -> list[list[list[Chunk]]]:
    """Blocks that go into one request: two stations with the same years. Monthly: any two that began and ended at
    about the same time. Daily: only stations that measure little (``light``) and PAIR_YEARS at most, so that no answer takes long."""
    out: list[list[list[Chunk]]] = []
    open_: dict[object, list[list[Chunk]]] = {}
    if product == "monthly":
        blocks = sorted(blocks, key=lambda b: (-b[-1].item[1], -b[0].item[1]))
    for b in blocks:
        years = (b[0].item[1], b[-1].item[1])
        alone = b[0].item[0] not in light or years[1] - years[0] >= PAIR_YEARS
        if product == "halfhourly" or (product == "daily" and alone):
            out.append([b])
        elif (same := "any" if product == "monthly" else years) in open_:
            open_.pop(same).append(b)
        else:
            open_[same] = [b]
            out.append(open_[same])
    return out


def _todo(cs: list[Chunk], opts: Options) -> list[Chunk]:
    return chunks.todo(
        NAME, cs, force=opts.force, refresh_open_after=chunks.NEVER, recheck_empty_after=RECHECK, today=opts.today
    )


def _begun(todo: list[Chunk], opts: Options) -> pd.DataFrame:
    """What is on disk of the one year to fetch; empty when there is none, or it is fetched anew (--force)."""
    p = out_path(NAME, todo[0].name)
    if len(todo) > 1 or opts.force or not p.exists():
        return pd.DataFrame()
    df = pd.read_parquet(p) if p.suffix == ".parquet" else pd.read_csv(p)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df


# The main stations that had values in December 2026 (Kredarica is 1890). A list, not a rule: the daily
# files of the other stations are filled by the archive and must not be asked for every day.
MAIN = ("1890", "1893", "1894", "1895", "1896", "1897", "1899", "1900", "1902", "1923", "2253", "2482", "3049")
MAIN_FAILS = 3  # failures in a row after which the rest is left for the next day
MAIN_QUIET = dt.timedelta(days=2)  # without a new value from any station: from then on the job reports failure


def _within(span: str | None, now: dt.datetime | None = None) -> bool:
    """Whether it is between two times of the day in UTC, "03:30-06:00"."""
    if not span:
        return True
    a, b = span.split("-")
    return a <= f"{now or dt.datetime.now(dt.timezone.utc):%H:%M}" < b


def _daily_file(sid: str, year: int) -> pd.DataFrame:
    p = out_path(NAME, f"daily_{sid}_{year}")
    if not p.exists():
        return pd.DataFrame()
    df = pd.read_parquet(p) if p.suffix == ".parquet" else pd.read_csv(p)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df


def first_missing(df: pd.DataFrame) -> dt.date:
    """The first day that is not whole. ARSO has rain and snow of a day before its temperature, so the
    newest day is often half there. A variable silent for a week has ended and holds nothing back."""
    last = df.dropna(subset=["value"]).groupby("series_id")["timestamp"].max()
    return (last[last >= last.max() - OVERLAP].min() + pd.Timedelta(days=1)).date()


def _save_asked(path: Path, asked: dict[str, str]) -> None:
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(asked), "utf-8")
    tmp.replace(path)


def _run_main(opts: Options) -> list[str]:
    """One request per station of ``MAIN`` and day. A station is noted before it is asked, so that one
    that fails, or a job that is ended and started again, does not ask twice: its turn is the next day,
    which brings the days that were lost too. The runs between, with nothing to ask, must not look like
    good ones while ARSO is silent: ``new`` keeps the last day that brought something (at first the day of the first round)."""
    today, end, span = opts.today.isoformat(), opts.end_or_yesterday(), opts.get("between")
    notes = source_dir(NAME) / "_asked" / "main.json"
    try:
        asked = json.loads(notes.read_text("utf-8"))
    except (OSError, ValueError):
        asked = {}
    wanted = MAIN if opts.get("stations", "all") == "all" else tuple(opts.stations.split(","))
    todo = [s for s in MAIN if s in wanted and asked.get(s) != today]
    if opts.dry_run:
        return []

    def note(**days: str) -> None:
        asked.update(days)
        _save_asked(notes, asked)

    if not todo or not _within(span):
        if "new" in asked and opts.today - dt.date.fromisoformat(asked["new"]) > MAIN_QUIET:
            raise RuntimeError(f"[{NAME}] main: no station has had a new value since {asked['new']}")
        return []
    calm = Calm("main")
    if calm.hold()[0]:  # after a refusal /ops says so (jobs/supervisor.py)
        log.warning("main: nothing is asked: %s", calm.hold()[1])
        return []
    if "new" not in asked:  # the first round: counted from today, or a job that never brings anything stays unnoticed
        note(new=today)
    pause = opts.get("pause", 15.0)
    sess, lim = arso_session(wait=True, pause=pause), Pacer(0)  # the session paces; it keeps the daily limit
    written: list[str] = []
    failed, in_a_row = 0, 0
    for sid in todo:
        if not _within(span):
            log.info("main: the time of the day is over, %s and later stations wait for tomorrow", sid)
            break
        if calm.hold()[0]:
            break
        with turn(NAME, yield_after=True):  # waits for one unit of work of the archive, not for its end
            note(**{sid: today})
            have = {y: _daily_file(sid, y) for y in (end.year - 1, end.year)}
            files = [d for d in have.values() if not d.empty]
            if not files:
                log.warning("main: station %s has no daily file yet, the archive comes first", sid)
                continue
            held = pd.concat(files)
            first = first_missing(held)
            if first > end:
                continue
            try:
                obj, df = calm.ask(partial(fetch, sess, lim, "daily", DATASETS["daily"][1], sid, first, end))
            except Exception as e:
                failed, in_a_row = failed + 1, in_a_row + 1
                log.error("main: station %s %s..%s: %s", sid, first, end, e)
                if in_a_row >= MAIN_FAILS:
                    log.error("main: %d stations failed in a row, the others wait for tomorrow", in_a_row)
                    note(**dict.fromkeys(todo, today))
                    break
                continue
            in_a_row = 0
            if not df.empty:
                df["value"] = pd.to_numeric(df["value"], errors="coerce")
                df = df.dropna(subset=["value"])
            if df.empty:
                log.info("main: station %s has nothing new since %s", sid, first)
                continue
            reqs = pending_requests()
            for year, part in df.groupby(df["timestamp"].dt.year):
                old = have.get(year, pd.DataFrame())
                whole = part if old.empty else pd.concat([old, part])
                restore_requests(reqs)
                name = f"daily_{sid}_{year}"
                save_frame(whole.drop_duplicates(["series_id", "timestamp"], keep="last"), NAME, name)
                chunks.note_fetched(NAME, Chunk(name, end=dt.date(year, 12, 31)), opts.today)
                written.append(name)
            restore_requests([])
            _main_meta(sid, set(df["series_id"]) - set(held["series_id"]), obj.get("params", {}))
            if df["timestamp"].max() > held["timestamp"].max():
                note(new=today)
    if failed and not written:
        raise RuntimeError(f"[{NAME}] main: {failed} station(s) failed and nothing was written")
    return written


def _main_meta(sid: str, new: set[str], params: dict) -> None:
    """A variable the station did not have before; the others were described by the archive."""
    if new:
        by = {f"arso:meteo:daily:{sid}:{p['name']}": p for p in params.values()}
        write_series_meta(
            NAME,
            [
                SeriesMeta(
                    k,
                    domain=DOMAIN,
                    station_id=sid,
                    unit=by.get(k, {}).get("unit"),
                    period=PERIOD["daily"],
                    time_label=TIME_LABEL["daily"],
                    time_source="feed",
                    extra={"dataset": "daily", "station_type": "main", "freq": FREQ["daily"]},
                )
                for k in sorted(new)
            ],
        )


def run(product: str, opts: Options) -> list[str] | None:
    if product == "main":  # a live service: it does not queue behind the archives, only for its turn
        return _run_main(opts)
    if opts.dry_run:
        return [c.name for c in _todo(plan(product, opts), opts)]
    with backfill(NAME):
        return _run(product, opts)


def _run(product: str, opts: Options) -> list[str] | None:
    group, vars_, _, chunk, _ = DATASETS[product]
    vars_ = opts.get("vars") or vars_
    chunk = opts.get("chunk_days") or chunk
    start, end, types = _span(product, opts)
    pause = opts.get("pause", 15.0)
    sess = arso_session(wait=True, pause=pause)  # shared gate, atena fallback, daily limit
    lim = Pacer(pause)
    if opts.get("list_stations"):
        with turn(NAME):
            print(stations(sess, start, end, types).to_string())
        return None
    calm = Calm(product)
    lists: dict[int, list[dict] | None] = {}
    for y0 in _periods(start, end):
        wait = OUTAGE_PAUSE_MIN
        while (kept := _listed_cached(types, y0, opts.today)) is None:  # from WebMet too: wait out an outage
            try:
                with turn(NAME):
                    kept = calm.ask(partial(_ask_listed, sess, types, y0, opts.today))
                break
            except Exception as e:
                log.warning("WebMet station list unavailable (%s); retrying in %d min", str(e)[:120], wait)
                long_sleep(wait * 60, "WebMet station list unavailable")
                wait = min(wait * 2, OUTAGE_PAUSE_MAX_MIN)
        lists[y0] = kept
    write_series_meta(NAME, [])  # ensure file exists
    rows = {str(r["id"]): r for y0 in sorted(lists) for r in lists[y0] or []}  # as last listed
    blocks = _blocks(product, _wanted(_by_station(lists), opts), start, end, opts.today)
    left = {c.name for c in _todo([c for b in blocks for c in b], opts)}  # one look at the disk for all
    blocks = [b for b in ([c for c in b if c.name in left] for b in blocks) if b]
    light = {i for i, r in rows.items() if str(r.get("type")) == "1"}
    groups = _pairs(product, blocks, light)
    log.info("%d stations, %s → %s: %d files in %d requests or more", len(rows), start, end, len(left), len(groups))
    kinds = {i: calm.kind(str(r.get("type"))) for i, r in rows.items()}
    written: list[str] = []
    failed_blocks = [0]
    meta_lock = threading.Lock()

    def do_group(group: list[list[Chunk]]):
        """The years that are missing of one station or two."""
        if len(group) == 2 and calm.pairs(kinds[group[0][0].item[0]]) and all(_begun(todo, opts).empty for todo in group):
            a = max(start, dt.date(min(todo[0].item[1] for todo in group), 1, 1))
            b = min(end, dt.date(max(todo[-1].item[1] for todo in group), 12, 31))
            sids = [todo[0].item[0] for todo in group]
            with turn(NAME, yield_after=True):
                try:
                    ask = partial(fetch, sess, lim, product, vars_, ",".join(sids), a, b)
                    obj, df = calm.ask(ask, lambda: lim.took, kinds[sids[0]], pair=True)
                except Exception as e:  # each by itself then, with the second try there
                    log.error("stations %s %s..%s: %s", " and ".join(sids), a, b, e)
                    obj, df = {}, pd.DataFrame()
            of = df["series_id"].str.split(":").str[3] if not df.empty else None
            reqs = pending_requests()  # the request belongs to the files of both
            for sid, todo in zip(sids, group, strict=True):
                mine = df[of == sid] if of is not None else df
                restore_requests(reqs)
                # one that is not in the answer is asked by itself: only its own answer can say that there is nothing
                do_block(todo, None if mine.empty else (obj, mine))
        else:
            for todo in group:
                do_block(todo, None)

    def do_block(todo: list[Chunk], got: tuple[dict, pd.DataFrame] | None):
        """One station, years y0..y1: fetch what is missing, unless it is there (``got``), save one file per year."""
        sid, meta = todo[0].item[0], {}
        row = rows[sid]
        years = [c.item[1] for c in todo]
        with turn(NAME, yield_after=True):
            cur, last = max(start, dt.date(years[0], 1, 1)), min(end, dt.date(years[-1], 12, 31))
            have = _begun(todo, opts)
            if not have.empty:  # a year that went on after it was fetched: only the days since
                cur = max(cur, (have["timestamp"].max() - OVERLAP).date())
            parts, failed = [], 0

            def note(obj: dict, df: pd.DataFrame) -> None:
                parts.append(df)
                here = set(df["series_id"])
                for p in obj.get("params", {}).values():
                    if (key := f"arso:meteo:{product}:{sid}:{p['name']}") in here:
                        meta[key] = (p.get("unit"), p.get("l"), p.get("pid"))

            if got is not None:
                note(*got)
            while got is None and cur <= last:
                nxt = min(cur + dt.timedelta(days=chunk - 1), calm.until(kinds[sid], cur), last)
                for attempt in range(1, ATTEMPTS + 1):
                    try:
                        ask = partial(fetch, sess, lim, product, vars_, sid, cur, nxt)
                        obj, df = calm.ask(ask, lambda: lim.took, kinds[sid])
                        break
                    except Exception as e:
                        log.error("station %s %s..%s (attempt %d/%d): %s", sid, cur, nxt, attempt, ATTEMPTS, e)
                else:
                    df, obj = pd.DataFrame(), {}
                    failed += 1
                if not df.empty:
                    note(obj, df)
                cur = nxt + dt.timedelta(days=1)
            if failed:  # incomplete: keep nothing, the next run refetches the block
                log.warning(
                    "station %s %d-%d: %d chunk(s) failed — not saved, will retry", sid, years[0], years[-1], failed
                )
                failed_blocks[0] += 1
                return
            df = pd.concat(parts) if parts else pd.DataFrame()
            if not have.empty and not df.empty:
                df = pd.concat([have, df]).drop_duplicates(["series_id", "timestamp"], keep="last")
            if not df.empty:
                df = mark_wind(df.reset_index(drop=True))
            if got is not None and (more := set(df["timestamp"].dt.year) - set(years)):
                log.warning("station %s has values in years not asked for: %s", sid, sorted(more))
            reqs = pending_requests()  # the same requests belong to every year of the block
            for c in todo:
                y = c.item[1]
                # half-hourly, a block is one year and is kept whole: its first hour (CET) is the previous year in UTC
                part = df if df.empty or product == "halfhourly" else df[df["timestamp"].dt.year == y]
                restore_requests(reqs)
                if not part.empty:
                    save_frame(part, NAME, c.name)
                    chunks.note_fetched(NAME, c, opts.today)
                    written.append(c.name)
                elif not c.open:
                    mark_empty(NAME, c.name)  # don't re-query closed years without data
                    chunks.note_fetched(NAME, c, opts.today)
                else:
                    chunks.mark_open_empty(NAME, c.name)
            restore_requests([])
            if meta:
                with meta_lock:
                    write_series_meta(
                        NAME,
                        [
                            SeriesMeta(
                                k,
                                domain=DOMAIN,
                                station_id=sid,
                                station_name=row.get("name"),
                                lat=to_number(row.get("lat")),
                                lon=to_number(row.get("lon")),
                                unit=u,
                                period=PERIOD[product],
                                time_label=TIME_LABEL[product],
                                time_source="feed",
                                extra={
                                    "dataset": product,
                                    "station_type": STATION_TYPES.get(str(row.get("type"))),
                                    "elevation": row.get("alt"),
                                    "description": l,
                                    "pid": pid,
                                    "freq": FREQ[product],
                                },
                            )
                            for k, (u, l, pid) in meta.items()
                        ],
                    )

    with ThreadPoolExecutor(max_workers=opts.get("workers", 1)) as ex:
        for _ in ex.map(do_group, groups):
            pass
    if failed_blocks[0] and not written:
        raise RuntimeError(f"[{NAME}] {failed_blocks[0]} block(s) failed and nothing was written")
    return written
