"""Weather in southern Austria: GeoSphere Austria's automatic stations, now and since the 1990s.

API: https://dataset.api.hub.geosphere.at/v1 (JSON, no auth, 5 requests a second and 240 an hour, at most a
  million values an answer). The upper Drava and Mura, the Gail and the Karawanks: rain and snow that reach
  Slovenia as river flow, which ARSO's network does not see.

  live      ``tawes-v1-10min``: every 10 minutes, a few minutes behind, unchecked; holds three months
  history   ``klima-v2-10min``: the climate archive, 10-minute values, checked by the provider

Both write the same series. The provider numbers a station differently in the two data sets, so
``STATIONS`` pairs them by position. On 2026-12-22 three days of all pairs were compared: temperature and
gusts are equal in every value, rain to 0.1 mm, pressure too; humidity differs by at most 1 % (rounding),
snow by up to 3 cm and radiation by a few W/m2 where the archive was corrected.

One month comes from one of them: a month is taken from the archive ``SETTLED`` days after it ended, and
its values replace the live ones. Until then it is live (``live_from``). A value that the archive took away
(false snow in October) stays as the live one had it. The first poll fills the time since ``live_from``.

Times are UTC. A value stands for the ten minutes before its time stamp or is the reading at that time.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from collections.abc import Sequence
from typing import Any, ClassVar

import pandas as pd

from .chunks import Chunk, plan_months, run_chunks
from .common import RateLimiter, get_session, write_series_meta
from .contract import Connector, Download, Options, Product
from .http import fetch
from .meta import SeriesMeta
from .poller import FeedSpec, Poller

NAME = "geosphere"
DOMAIN = "meteo"
DESCRIPTION = "Weather stations in southern Austria (GeoSphere): rain, snow, temperature, wind, 10 min, live and past"
AUTH = None
API = "https://dataset.api.hub.geosphere.at/v1/station/historical"
LIVE, ARCHIVE = "tawes-v1-10min", "klima-v2-10min"
PROVENANCE = dict(
    publisher="GeoSphere Austria (Bundesanstalt für Geologie, Geophysik, Klimatologie und Meteorologie)",
    landing="https://data.hub.geosphere.at/",
    endpoints=[f"{API}/{LIVE}", f"{API}/{ARCHIVE}"],
    docs="https://dataset.api.hub.geosphere.at/v1/docs/",
    licence="CC BY 4.0 for all data that need no login",
    licence_short="CC BY 4.0",
    licence_url="https://creativecommons.org/licenses/by/4.0/",
    attribution="Datenquelle: GeoSphere Austria - https://data.hub.geosphere.at",
    notes="Live values are not checked by the provider; a finished month is replaced by the checked archive.",
    watch=[],
    checked="2026-12-22",
)

FIRST = dt.date(1992, 6, 1)  # the archive begins in May 1992; most stations later
START = dt.date(2021, 1, 1)  # taken without --start: the time for which ARSO's stations have 10-minute values too
SETTLED = dt.timedelta(days=14)  # after the end of a month, before it is taken from the archive
OVERLAP = pd.Timedelta(hours=1)  # how late a live reading may come
QUICK = pd.Timedelta(days=1)  # a poll of at most so much waits 45 s for an answer, a longer one 180 s
SLICE = pd.Timedelta(days=14)  # of the first poll: 51 stations x 8 parameters x 2016 steps, under the limit
PER_REQUEST = 26  # stations in one request for a month: 26 x 8 x 4464 values, under the limit
# (live name, archive name) -> (variable, unit, statistic, label)
VARS: dict[tuple[str, str], tuple[str, str, str, str]] = {
    ("TL", "tl"): ("air_temp_c", "°C", "instant", "Air temperature at 2 m"),
    ("RR", "rr"): ("precipitation_mm", "mm", "sum", "Precipitation in 10 minutes"),
    ("RF", "rf"): ("rh_pct", "%", "instant", "Relative humidity"),
    ("P", "p"): ("pressure_hpa", "hPa", "instant", "Air pressure at station level"),
    ("FFAM", "ffam"): ("wind_speed_ms", "m/s", "mean", "Mean wind speed at 10 m"),
    ("FFX", "ffx"): ("wind_gust_ms", "m/s", "max", "Wind gust at 10 m"),
    ("GLOW", "cglo"): ("global_radiation_wm2", "W/m2", "mean", "Global solar radiation"),
    ("SCHNEE", "sh"): ("snow_depth_cm", "cm", "instant", "Snow depth"),
}
# live number: (archive number, name, lat, lon, altitude); south of 47.1° N, east of 12.9° E
STATIONS: dict[str, tuple[int, str, float, float, float]] = {
    "11148": (15702, "St. Michael im Lungau", 47.09444, 13.62278, 1052),
    "11198": (16702, "Güssing", 47.06250, 16.32194, 215),
    "11206": (18001, "Döllach", 46.95806, 12.90250, 1071),
    "11213": (20123, "Villach Stadt", 46.61806, 13.87389, 493),
    "11214": (18805, "Preitenegg", 46.93833, 14.92028, 1059),
    "11215": (18210, "Millstatt", 46.80806, 13.57278, 721),
    "11216": (20101, "Kanzelhöhe", 46.67722, 13.90194, 1520),
    "11217": (21101, "Loibl Tunnel", 46.44389, 14.24917, 1097),
    "11218": (20002, "Bad Bleiberg", 46.62528, 13.68444, 909),
    "11220": (16015, "Neumarkt", 47.06972, 14.42472, 869),
    "11221": (16308, "Köflach", 47.07028, 15.08722, 465),
    "11222": (18402, "Flattnitz", 46.94083, 14.03611, 1437),
    "11225": (18502, "Weitensfeld", 46.84917, 14.19083, 704),
    "11226": (20011, "Fresach", 46.71528, 13.68528, 683),
    "11227": (20270, "Feldkirchen", 46.72194, 14.09694, 546),
    "11228": (18601, "Friesach", 46.95861, 14.40583, 640),
    "11229": (18705, "St. Andrä im Lavanttal", 46.76417, 14.82806, 403),
    "11232": (20412, "Feistritz ob Bleiburg", 46.55889, 14.76667, 522),
    "11234": (21300, "Bad Eisenkappel", 46.49056, 14.59333, 623),
    "11235": (20202, "Ferlach", 46.53111, 14.31417, 459),
    "11237": (18622, "St. Veit an der Glan", 46.73917, 14.38556, 463),
    "11238": (16413, "Graz Straßgang", 47.04611, 15.41028, 357),
    "11240": (16400, "Graz Thalerhof Flughafen", 46.98056, 15.44000, 340),
    "11244": (19204, "Bad Gleichenberg", 46.87222, 15.90361, 269),
    "11246": (16601, "Fürstenfeld", 47.03083, 16.08083, 271),
    "11255": (19720, "Kötschach-Mauthen", 46.67639, 12.99833, 705),
    "11257": (20411, "Völkermarkt Goldbrunnhof", 46.67083, 14.63917, 466),
    "11259": (19911, "Hermagor", 46.60972, 13.49222, 562),
    "11260": (18111, "Mallnitz", 46.99194, 13.16667, 1197),
    "11262": (18122, "Obervellach", 46.93528, 13.19444, 688),
    "11263": (19821, "Weißensee-Gatschach", 46.71861, 13.28583, 949),
    "11264": (20903, "Bad Radkersburg", 46.69222, 15.99333, 207),
    "11265": (20021, "Villacher Alpe", 46.60361, 13.67278, 2117),
    "11270": (19700, "Dellach", 46.74194, 13.08278, 628),
    "11272": (18225, "Spittal an der Drau", 46.79056, 13.48722, 542),
    "11273": (18231, "Gmünd", 46.90278, 13.53417, 738),
    "11275": (20105, "Arriach", 46.72778, 13.85250, 890),
    "11278": (20220, "Pörtschach", 46.63083, 14.16528, 450),
    "11285": (18906, "Deutschlandsberg", 46.82167, 15.22694, 354),
    "11291": (16414, "Graz Universität/Heinrichstraße", 47.08000, 15.44806, 366),
    "11292": (16511, "Laßnitzhöhe", 47.07361, 15.59222, 530),
    "11296": (19021, "Leibnitz-Wagna", 46.76750, 15.55278, 268),
    "11298": (19205, "Feldbach", 46.94889, 15.87972, 323),
    "11331": (20212, "Klagenfurt Flughafen", 46.64833, 14.31833, 450),
    "11343": (15411, "Sonnblick", 47.05417, 12.95750, 3109),
    "11344": (15430, "Kolm-Saigurn", 47.06944, 12.98472, 1626),
    "11349": (15715, "Katschberg", 47.06056, 13.61472, 1635),
    "8989076": (20209, "Klagenfurt/HTL1-Lastenstraße", 46.61944, 14.31667, 441),
    "8989078": (15640, "Kölnbreinsperre", 47.08306, 13.34611, 1916),
    "8989103": (16430, "Graz Lendplatz", 47.07556, 15.42889, 351),
    "8989104": (16431, "Graz Lendplatz Feuerwehrturm", 47.07528, 15.42944, 351),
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
            every=dt.timedelta(minutes=10),
            job=NAME,
            args="live",
            title="Weather stations in southern Austria",
            feed_limit=dt.timedelta(hours=2),
        ),
        Product("history", mode="backfill"),
    ],
    default=("live",),
    downloads=[Download("history", queue="noauth:geosphere")],
)
COLUMNS = ["series_id", "timestamp", "value"]
log = logging.getLogger(__name__)


def parse(answer: dict, dataset: str) -> tuple[pd.DataFrame, list[SeriesMeta]]:
    """An answer of either data set -> tidy frame and the records of the series in it."""
    live = dataset == LIVE
    station_of = {(s if live else str(v[0])): s for s, v in STATIONS.items()}
    names = {(k[0] if live else k[1]): v for k, v in VARS.items()}
    times = pd.to_datetime(pd.Series(answer["timestamps"], dtype="str"), utc=True, format="ISO8601")
    frames, metas = [], []
    for f in answer["features"]:
        station = station_of.get(str(f["properties"]["station"]))
        if station is None:
            continue
        _, place, lat, lon, altitude = STATIONS[station]
        for name, got in f["properties"]["parameters"].items():
            if name not in names:
                continue
            variable, unit, statistic, label = names[name]
            if got["unit"].replace("²", "2") != unit:
                raise ValueError(f"{dataset} {name}: unit {got['unit']!r}, not {unit!r}")
            values = pd.to_numeric(pd.Series(got["data"], dtype="object"), errors="coerce").astype("float64")
            if len(values) != len(times):
                raise ValueError(f"{dataset} {station} {name}: {len(values)} values for {len(times)} times")
            if values.isna().all():
                continue
            key = f"{NAME}:{station}:{variable}"
            frames.append(pd.DataFrame({"series_id": key, "timestamp": times, "value": values}).dropna())
            instant = statistic == "instant"
            metas.append(
                SeriesMeta(
                    key,
                    domain=DOMAIN,
                    station_id=station,
                    station_name=place,
                    variable=variable,
                    unit=unit,
                    period="10 minutes",
                    statistic=statistic,
                    time_label="instant" if instant else "period_end",
                    time_source="feed",
                    lat=lat,
                    lon=lon,
                    extra={
                        "label": label,
                        "elevation": altitude,
                        "country": "AT",
                        "covariate_type": "past",
                        "archive_station": STATIONS[station][0],
                        "timestamp_note": "UTC; the reading at that time"
                        if instant
                        else "UTC, the end of the 10 minutes",
                        "note": "live values are unchecked until the month is taken from the climate archive",
                    },
                )
            )
    return (pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLUMNS)), metas


def ask(session, limiter: RateLimiter, dataset: str, stations: Sequence[str], start, end) -> dict:
    """One request; both ends are inclusive."""
    live = dataset == LIVE
    params = {
        "parameters": ",".join(k[0] if live else k[1] for k in VARS),
        "station_ids": ",".join(s if live else str(STATIONS[s][0]) for s in stations),
        "start": f"{start:%Y-%m-%dT%H:%M}",
        "end": f"{end:%Y-%m-%dT%H:%M}",
    }
    r = fetch(
        session,
        f"{API}/{dataset}",
        params=params,
        attempts=2,
        backoff=10,
        limiter=limiter,
        timeout=45 if live and end - start <= QUICK else 180,
        quota_wait=lambda r: 900 if r.status_code == 429 and not live else None,
    )
    r.raise_for_status()
    return r.json()


# ------------------------------------------------------------------ which month comes from where
def live_from(today: dt.date) -> dt.date:
    """The first day that is still live: the first of the oldest month not yet settled."""
    return (today - SETTLED).replace(day=1)


def plan(product: str, opts: Options) -> list[Chunk]:
    """One chunk per settled month, ``history_<yyyymm>``, newest first. A chunk never changes."""
    if product != "history":
        return []
    end = min(opts.end or opts.today, live_from(opts.today) - dt.timedelta(days=1))
    start = max(opts.start or START, FIRST).replace(day=1)
    end = (end + dt.timedelta(days=1)).replace(day=1) - dt.timedelta(days=1)  # whole months only
    return plan_months(start, end, open_last=0, today=opts.today, name=lambda a, b, is_open: f"history_{a:%Y%m}")[::-1]


# ------------------------------------------------------------------ live
class Stations(Poller):
    source = NAME
    feeds: ClassVar[dict[str, FeedSpec]] = {"live": FeedSpec(every=dt.timedelta(minutes=10))}

    def __init__(self, session=None):
        self.session, self.limiter = session, RateLimiter(1.0)

    def since(self, feed: str) -> pd.Timestamp:
        """From when to ask: the last good poll less the overlap, and never a month that the archive gives."""
        first = pd.Timestamp(live_from(self.now().date()), tz="UTC")
        got = self.load_state()["feeds"].get(feed, {}).get("got")
        if not got:
            return first
        return max(first, min(pd.Timestamp(got, unit="s", tz="UTC"), self.now()) - OVERLAP)

    def fetch(self, feed: str) -> bytes:
        # no quick retries of the session on top of the two tries in ``ask``: when the server hangs, a poll
        # gives up after two minutes and the next one asks for what is missing
        self.session = self.session or get_session(retries=0)
        start, now, answers = self.since(feed).ceil("10min"), self.now(), []
        while start <= now:
            end = min(start + SLICE - pd.Timedelta(minutes=10), now)
            answers.append(ask(self.session, self.limiter, LIVE, list(STATIONS), start, end))
            start += SLICE
        return json.dumps(answers).encode()

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[Any]]:
        parts = [parse(a, LIVE) for a in json.loads(payload)]
        frames = [df for df, _ in parts if not df.empty]
        metas = {m.series_id: m for _, ms in parts for m in ms}
        return (pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLUMNS)), list(metas.values())


def run(product: str, opts: Options) -> list[str]:
    if product == "history":
        return _history(opts)
    if opts.dry_run:
        return []
    poller = Stations()
    if not opts.once:
        poller.run()  # for ever
    stats = poller.run(once=True)
    if stats and all(n < 0 for n in stats.values()):
        raise RuntimeError("the API could not be read")
    return [f"_polls/{k}" for k, n in stats.items() if n > 0]


def _history(opts: Options) -> list[str]:
    # 180 requests an hour at most: the live feed asks from the same address and needs a few of the 240
    session, limiter, metas = (None if opts.dry_run else get_session()), RateLimiter(20.0), {}
    stations = list(STATIONS)

    def fetch_one(c: Chunk) -> pd.DataFrame:
        a, b = pd.Timestamp(c.start), pd.Timestamp(c.end) + pd.Timedelta(hours=23, minutes=50)
        parts = [
            parse(ask(session, limiter, ARCHIVE, stations[i : i + PER_REQUEST], a, b), ARCHIVE)
            for i in range(0, len(stations), PER_REQUEST)
        ]
        metas[c.name] = [m for _, ms in parts for m in ms]
        return pd.concat([df for df, _ in parts], ignore_index=True)

    def after(c: Chunk, df) -> None:
        write_series_meta(NAME, metas.pop(c.name))

    return run_chunks(NAME, plan("history", opts), fetch_one, opts, after=after)
