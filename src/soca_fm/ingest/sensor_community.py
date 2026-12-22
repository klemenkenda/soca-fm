"""Sensor.Community (formerly luftdaten.info): citizen air sensors in Slovenia, 15-minute means.

Sensors in Slovenia are found through the live API (country=SI); values come from the public daily archive
(one CSV per sensor and day, a reading every ~2.5 min, UTC), and, while it is current, from the live API
itself (product ``live``, every 5 minutes, the readings of the last 5 minutes, about 2 kB). Both go to the
same series: the archive's whole day, which comes the day after, replaces the live means. Readings are
averaged to 15 minutes, stored at the interval start:
  pm10, pm25 (ug/m3; SDS011 and similar), temperature (degC), humidity (%), pressure (hPa, station level)

Low-cost sensors without calibration: PM is too high in humid air and fog, temperature is affected by sun and
housing. So PM is flagged ``invalid`` (hidden from readers and alerts, kept in the raw files) where the humidity
sensor of the same place reads ``HUMID`` % or more in that quarter hour, and at the top of the sensor's range
(``PM_TOP``, the SDS011's 999.9 ug/m3), where it no longer measures. A weather chip that has failed (loose
wire, moisture) sends numbers no air has, such as -149 degC with 650 hPa and 0 or 100 % humidity: everything it
sent in that quarter hour is ``invalid`` (``mask_broken``), and its humidity judges no PM. Positions are rounded by the project. Only sensors that were online in some run are known, so sensors
that stopped before December 2026 are missing.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
from typing import Any

import pandas as pd

from . import limits
from .chunks import Chunk, run_chunks
from .common import RateLimiter, get_session, source_dir, write_series_meta
from .contract import Connector, Options, Product
from .geo import TOWNS
from .http import fetch
from .meta import SeriesMeta, period
from .poller import FeedSpec, Poller

NAME = "sensor_community"
DOMAIN = "aq"
DESCRIPTION = (
    "Sensor.Community citizen sensors in Slovenia: PM10, PM2.5, temperature, humidity, pressure (15-min means)"
)
AUTH = None
LIVE = "https://data.sensor.community/airrohr/v1/filter/country=SI"
ARCHIVE = "https://archive.sensor.community"
PROVENANCE = dict(
    publisher="Sensor.Community and its contributors",
    landing="https://sensor.community/",
    endpoints=[LIVE, ARCHIVE],
    licence="Database Contents License (DbCL) 1.0",
    licence_url="https://opendatacommons.org/licenses/dbcl/1-0/",
    attribution="Data: Sensor.Community contributors, https://sensor.community",
    notes="Uncalibrated low-cost sensors run by volunteers.",
    watch=["uncalibrated low-cost sensors: not comparable with reference stations"],
    checked="2026-12-19",
)
FIRST = dt.date(2015, 10, 1)
BOX = (45.4, 46.9, 13.3, 16.7)  # a sensor may have stood in another country before
VARS = {
    "P1": ("pm10", "µg/m3", 1, "PM10"),
    "P2": ("pm25", "µg/m3", 1, "PM2.5"),
    "temperature": ("temperature", "°C", 1, "Air temperature"),
    "humidity": ("humidity", "%", 1, "Relative humidity"),
    "pressure": ("pressure", "hPa", 0.01, "Air pressure"),
}
# settlement or city district at the (rounded) position, from OpenStreetMap
PLACES = {
    3627: "Ravne na Koroškem – Tolsti Vrh",
    4950: "Ljubljana – Vič",
    11115: "Ljubljana – Sostro",
    30315: "Ljubljana – Koseze",
    36499: "Gozd Martuljek",
    44525: "Deskle",
    51963: "Ljubljana – Štepanjsko naselje",
    63169: "Ljubljana – Vevče",
    73114: "Seča",
    89929: "Maribor",
    94619: "Nova Gorica – Rožna Dolina",
}
PM = ("pm10", "pm25")
HUMID = 95.0  # % relative humidity: water droplets are counted as particles
PM_TOP = 999.9  # ug/m3: the top of the SDS011's range (also the PMS sensors'), not a measurement
# what the air here can be, as in semantics.csv; outside it the chip has failed, and all it says with it
POSSIBLE = {"temperature": (-40.0, 60.0), "pressure": (800.0, 1100.0)}  # degC, hPa
log = logging.getLogger(__name__)


def impossible(var: pd.Series, value: pd.Series) -> pd.Series:
    """Which readings no air here can have (``POSSIBLE``)."""
    out = pd.Series(False, index=value.index)
    for name, (lo, hi) in POSSIBLE.items():
        out |= (var == name) & ~value.between(lo, hi) & value.notna()
    return out


def mask_broken(df: pd.DataFrame, broken: set[tuple[str, pd.Timestamp]]) -> pd.DataFrame:
    """All a sensor said in the quarter hours in which it said something impossible: ``invalid``.
    ``broken``: (sensor, quarter hour). One such reading is enough, for it is in the mean."""
    if df.empty or not broken:
        return df
    sensor = df["series_id"].str.split(":").str[1]
    df = df.copy()
    df.loc[[k in broken for k in zip(sensor, df["timestamp"], strict=True)], "quality_flag"] = "invalid"
    return df


def humidity_of(df: pd.DataFrame) -> pd.Series:
    """The humidity in ``df`` that can be believed, by quarter hour."""
    ok = df["series_id"].str.endswith(":humidity")
    if "quality_flag" in df.columns:
        ok &= df["quality_flag"] != "invalid"
    return df[ok].set_index("timestamp")["value"]


def place_name(location: int, lat: float, lon: float) -> str:
    """Readable site name; a place not in the table is named after the nearest town."""
    near = min(TOWNS, key=lambda t: (t.lat - lat) ** 2 + ((t.lon - lon) * 0.69) ** 2)
    return f"{PLACES.get(location) or 'near ' + near.name} (citizen sensor {location})"


def parse_day(text: str, sensor: int) -> pd.DataFrame:
    """One archive CSV -> 15-min means."""
    df = pd.read_csv(io.StringIO(text), sep=";", low_memory=False)
    df = df[df["lat"].between(*BOX[:2]) & df["lon"].between(*BOX[2:])]
    ts = pd.to_datetime(df["timestamp"], utc=True, errors="coerce", format="ISO8601").dt.floor("15min")
    out: list[pd.DataFrame] = []
    broken: set[tuple[str, pd.Timestamp]] = set()
    for c, (var, _, scale, _) in VARS.items():
        if c in df.columns:
            v = pd.to_numeric(df[c], errors="coerce") * scale
            broken |= {(str(sensor), t) for t in ts[impossible(pd.Series(var, index=v.index), v)].dropna()}
            m = v.groupby(ts).mean().dropna()
            out.append(
                pd.DataFrame(
                    {"series_id": f"{NAME}:{sensor}:{var}", "timestamp": m.index, "value": m.round(3).to_numpy()}
                )
            )
    if not out:
        return pd.DataFrame(columns=["series_id", "timestamp", "value", "quality_flag"])
    df = pd.concat(out, ignore_index=True)
    top = df["series_id"].str.rsplit(":", n=1).str[-1].isin(PM) & (df["value"] >= PM_TOP)
    df["quality_flag"] = top.map({True: "invalid", False: ""})
    return mask_broken(df, broken)


def mask_humid(pm: pd.DataFrame, humidity: pd.Series | None) -> pd.DataFrame:
    """PM of the quarter hours in which the same place's humidity was ``HUMID`` % or more: ``invalid``."""
    if humidity is None or pm.empty:
        return pm
    wet = set(humidity.index[humidity >= HUMID])
    hit = pm["series_id"].str.rsplit(":", n=1).str[-1].isin(PM) & pm["timestamp"].isin(wet)
    pm = pm.copy()
    pm.loc[hit, "quality_flag"] = "invalid"
    return pm


LIVE_EVERY = dt.timedelta(minutes=5)  # the live API gives the readings of the last 5 minutes
SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "archive",
            mode="periodic",
            every=dt.timedelta(days=1),
            job="sensor_community",
            title="Sensor.Community citizen sensors",
            timeout=dt.timedelta(minutes=2880),
            late=dt.timedelta(minutes=4500),
        ),  # planned from the sensors of the last run (sensors.json)
        # the present, minutes behind; the archive brings the same the day after, so a gap is not lost
        # a loop, not a job per poll: the readings of the last half hour are kept in memory
        Product(
            "live",
            mode="poll",
            every=LIVE_EVERY,
            job="sensor_community_live",
            args="live",
            title="Sensor.Community citizen sensors, live",
            feeds={"live": dt.timedelta(minutes=30)},
        ),
    ],
    default=("archive",),
)
REFRESH_OPEN = dt.timedelta(hours=20)  # a month still being written is asked again once a day
EMPTY_MONTHS = 12  # this many empty months in a row: the sensor did not exist before


def known_sensors() -> dict[int, dict]:
    """The sensors seen in an earlier run (the cache beside the data); nothing is asked of the provider."""
    path = source_dir(NAME) / "sensors.json"
    return {int(k): v for k, v in json.loads(path.read_text("utf-8")).items()} if path.exists() else {}


class Archive:
    def __init__(self, today: dt.date | None = None):
        self.sess, self.lim = get_session(), RateLimiter(0.5)
        self.today = today or dt.date.today()

    def sensors(self) -> dict[int, dict]:
        """Sensors seen now or in an earlier run."""
        path = source_dir(NAME) / "sensors.json"
        known = known_sensors()
        with self.lim:
            r = self.sess.get(LIVE, timeout=60)
        r.raise_for_status()
        for x in r.json():
            loc = x["location"]
            if loc.get("indoor"):
                continue
            known[x["sensor"]["id"]] = {
                "type": x["sensor"]["sensor_type"]["name"],
                "lat": float(loc["latitude"]),
                "lon": float(loc["longitude"]),
                "elevation": loc.get("altitude"),
                "location": loc["id"],
            }
        path.write_text(json.dumps(known, indent=1), "utf-8")
        return known

    def _get(self, url: str):
        # the archive sometimes cuts a file short: six tries, 10 s longer each time; a status is no reason to retry
        return fetch(self.sess, url, attempts=6, backoff=10, retry_on=(), limiter=self.lim, timeout=60)

    def day(self, sid: int, kind: str, day: dt.date) -> str | None:
        f = f"{day}_{kind.lower()}_sensor_{sid}.csv"
        # finished years are moved into a folder of their own, most of them gzipped
        urls = (
            [f"{ARCHIVE}/{day}/{f}"]
            if day.year == self.today.year
            else [f"{ARCHIVE}/{day.year}/{day}/{f}.gz", f"{ARCHIVE}/{day.year}/{day}/{f}", f"{ARCHIVE}/{day}/{f}"]
        )
        for u in urls:
            r = self._get(u)
            if r.status_code == 404:
                continue
            r.raise_for_status()
            b = r.content
            return (limits.gunzip(b) if b[:2] == b"\x1f\x8b" else b).decode("utf-8", "replace")
        return None

    def month(self, sid: int, kind: str, days: list[dt.date], probe: bool) -> pd.DataFrame:
        """All days of a month; with probe, ask for a few days first and give up if none exists."""
        got = {}
        if probe:
            got = {d: self.day(sid, kind, d) for d in days[::9]}
            if not any(got.values()):
                return pd.DataFrame()
        texts = [got[d] if d in got else self.day(sid, kind, d) for d in days]
        frames = [parse_day(t, sid) for t in texts if t]
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def plan(product: str, opts: Options, sensors: dict[int, dict] | None = None) -> list[Chunk]:
    """Per sensor and month ``<sensor>_<yyyy-mm>``, newest month first. The sensors are those in the
    cache (``sensors.json``); a run refreshes it first. A month that ends within three days of the
    end is open."""
    sensors = known_sensors() if sensors is None else sensors
    end = opts.end_or_yesterday()
    start = max(opts.start or FIRST, FIRST)
    months = list(pd.period_range(start, end, freq="M"))[::-1]
    out = []
    # the sensors with humidity before those with PM: a place's humidity is at hand when its PM is judged
    for sid, s in sorted(sensors.items(), key=lambda kv: kv[1]["type"] in PM_TYPES):
        for m in months:
            last = m.end_time.date()
            out.append(
                Chunk(
                    f"{sid}_{m}",
                    m.start_time.date(),
                    min(last, end),
                    last >= end - dt.timedelta(days=3),
                    item=(sid, s["type"]),
                )
            )
    return out


PM_TYPES = ("SDS011", "SDS021", "PMS1003", "PMS3003", "PMS5003", "PMS6003", "PMS7003", "HPM", "SPS30", "NextPM")


def meta_of(sid: int, s: dict, series: set[str]) -> list[SeriesMeta]:
    return [
        SeriesMeta(
            f"{NAME}:{sid}:{var}",
            domain=DOMAIN,
            station_id=str(s["location"]),
            station_name=place_name(s["location"], s["lat"], s["lon"]),
            variable=var,
            unit=unit,
            period=period("15min"),
            statistic="mean",
            time_label="period_start",
            time_source="feed",
            lat=s["lat"],
            lon=s["lon"],
            coord_source="Sensor.Community, rounded by the project",
            extra={
                "freq": "15min",
                "label": f"{label}, citizen sensor {sid}",
                "elevation": s["elevation"],
                "sensor_type": s["type"],
                "region": "SI",
                "covariate_type": "past",
                "timestamp_note": "UTC start of the 15-min interval",
                "provenance": f"Sensor.Community, {ARCHIVE}",
            },
        )
        for var, unit, _, label in VARS.values()
        if f"{NAME}:{sid}:{var}" in series
    ]


def parse_live(records: list[dict]) -> tuple[pd.DataFrame, dict[int, dict]]:
    """The live API's records -> readings (sensor, location, timestamp, var, value) and the sensors in them."""
    rows, sensors = [], {}
    for x in records:
        loc, sen = x.get("location") or {}, x.get("sensor") or {}
        try:
            lat, lon, sid = float(loc["latitude"]), float(loc["longitude"]), int(sen["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if loc.get("indoor") or not (BOX[0] <= lat <= BOX[1] and BOX[2] <= lon <= BOX[3]):
            continue
        sensors[sid] = {
            "type": sen.get("sensor_type", {}).get("name"),
            "lat": lat,
            "lon": lon,
            "elevation": loc.get("altitude"),
            "location": loc["id"],
        }
        ts = pd.to_datetime(x.get("timestamp"), utc=True, errors="coerce")
        for v in x.get("sensordatavalues") or ():
            if v.get("value_type") in VARS and not pd.isna(ts):
                var, _, scale, _ = VARS[v["value_type"]]
                try:
                    rows.append((sid, loc["id"], ts, var, float(v["value"]) * scale))
                except (TypeError, ValueError):
                    continue
    return pd.DataFrame(rows, columns=["sensor", "location", "ts", "var", "value"]), sensors


class Live(Poller):
    """The live API, every 5 minutes. A 15-minute mean is made of the readings of the polls in it: the
    readings of the last half hour are kept in memory, and each poll writes again the means of the
    quarter hours it touched (the last poll wins). After a restart a quarter hour may be short of a poll."""

    source = NAME
    feeds = {"live": FeedSpec(every=LIVE_EVERY)}
    log_feeds = False
    KEEP = pd.Timedelta(minutes=30)

    def __init__(self, session=None):
        self.session = session
        self.recent = pd.DataFrame(columns=["sensor", "location", "ts", "var", "value"])

    def fetch(self, feed: str) -> bytes:
        self.session = self.session or get_session()
        r = self.session.get(LIVE, timeout=60)
        r.raise_for_status()
        return r.content

    def parse(self, feed: str, payload: bytes, fetched_at: pd.Timestamp) -> tuple[pd.DataFrame, list[Any]]:
        new, sensors = parse_live(json.loads(payload))
        if new.empty:
            return pd.DataFrame(columns=["series_id", "timestamp", "value", "quality_flag"]), []
        new["q"] = new["ts"].dt.floor("15min")
        old = self.recent[self.recent["ts"] > fetched_at - self.KEEP] if not self.recent.empty else self.recent
        both = new if old.empty else pd.concat([old, new], ignore_index=True)
        self.recent = both.drop_duplicates(["sensor", "var", "ts"], keep="last").reset_index(drop=True)
        touched = set(zip(new["sensor"], new["q"], strict=True))
        r = self.recent.assign(q=self.recent["ts"].dt.floor("15min"))
        r = r[[k in touched for k in zip(r["sensor"], r["q"], strict=True)]]
        m = r.groupby(["sensor", "location", "var", "q"], as_index=False)["value"].mean()
        m["series_id"] = NAME + ":" + m["sensor"].astype(str) + ":" + m["var"]
        m["value"] = m["value"].round(3)
        m["quality_flag"] = (m["var"].isin(PM) & (m["value"] >= PM_TOP)).map({True: "invalid", False: ""})
        bad = r[impossible(r["var"], r["value"])]
        broken = set(zip(bad["sensor"].astype(str), bad["q"], strict=True))
        out = []
        for _, g in m.groupby("location"):
            df = g.rename(columns={"q": "timestamp"})[["series_id", "timestamp", "value", "quality_flag"]]
            df = mask_broken(df, broken)
            rh = humidity_of(df)
            out.append(mask_humid(df, rh if not rh.empty else None))
        df = pd.concat(out, ignore_index=True)
        metas = [x for sid, s in sensors.items() for x in meta_of(sid, s, set(df["series_id"]))]
        return df, metas


def run(product: str, opts: Options) -> list[str] | None:
    if product == "live":
        if opts.dry_run:
            return []
        poller = Live()
        if not opts.once:
            poller.run()  # for ever
        stats = poller.run(once=True)
        if stats and all(n < 0 for n in stats.values()):
            raise RuntimeError("the live API could not be read")
        return [f"_polls/{k}" for k, n in stats.items() if n > 0]
    if opts.dry_run:
        return run_chunks(NAME, plan(product, opts), None, opts, refresh_open_after=REFRESH_OPEN)
    arc = Archive(opts.today)
    sensors = arc.sensors()
    log.info("%s: %d sensors", NAME, len(sensors))
    gap: dict[int, int] = {}  # per sensor: empty months in a row (newest first)
    seen: dict[int, set[str]] = {}  # per sensor: series stored in this run, for its metadata
    humid: dict[tuple[int, str], pd.Series] = {}  # (place, month): humidity by quarter hour, for the PM there

    def flush(only_others_than: int | None = None):
        for sid in [k for k in seen if k != only_others_than]:
            write_series_meta(NAME, meta_of(sid, sensors[sid], seen.pop(sid)))

    def fetch_one(c: Chunk):
        sid, kind = c.item
        if gap.get(sid, 0) >= EMPTY_MONTHS:  # before the sensor existed: marked empty without asking
            return None
        days = [d.date() for d in pd.date_range(c.start, c.end)]
        df = arc.month(sid, kind, days, probe=gap.get(sid, 0) > 0)
        if df.empty:
            gap[sid] = gap.get(sid, 0) + 1
            return None
        gap[sid] = 0
        place, month = sensors[sid]["location"], c.name.rsplit("_", 1)[-1]
        rh = humidity_of(df)
        if not rh.empty:
            humid[(place, month)] = rh
        df = mask_humid(df, humid.get((place, month)))
        seen.setdefault(sid, set()).update(df["series_id"])
        return df

    def after(c: Chunk, df):
        flush(only_others_than=c.item[0])  # the sensors before this one are finished

    try:
        return run_chunks(
            NAME, plan(product, opts, sensors), fetch_one, opts, refresh_open_after=REFRESH_OPEN, after=after
        )
    finally:
        flush()
