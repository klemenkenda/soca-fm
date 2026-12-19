"""Sensor.Community (formerly luftdaten.info): citizen air sensors in Slovenia, 15-minute means.

Sensors in Slovenia are found through the live API (country=SI); values come from the public daily archive
(one CSV per sensor and day, a reading every ~2.5 min, UTC). Readings are averaged to 15 minutes, stored at the
interval start:
  pm10, pm25 (ug/m3; SDS011 and similar), temperature (degC), humidity (%), pressure (hPa, station level)

Low-cost sensors without calibration: PM is too high in humid air and fog, temperature is affected by sun and
housing. Positions are rounded by the project. Only sensors that were online in some run are known, so sensors
that stopped before December 2026 are missing.
"""
from __future__ import annotations

import datetime as dt
import gzip
import io
import json
import logging
import time

import pandas as pd
import requests

from .common import (RateLimiter, already_done, get_session, mark_empty, parse_date, save_frame, source_dir,
                     write_series_meta, yesterday)
from .geo import TOWNS

NAME = "sensor_community"
DOMAIN = "aq"
DESCRIPTION = "Sensor.Community citizen sensors in Slovenia: PM10, PM2.5, temperature, humidity, pressure (15-min means)"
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
BOX = (45.4, 46.9, 13.3, 16.7)     # a sensor may have stood in another country before
VARS = {"P1": ("pm10", "µg/m3", 1, "PM10"), "P2": ("pm25", "µg/m3", 1, "PM2.5"),
        "temperature": ("temperature", "°C", 1, "Air temperature"),
        "humidity": ("humidity", "%", 1, "Relative humidity"), "pressure": ("pressure", "hPa", 0.01, "Air pressure")}
# settlement or city district at the (rounded) position, from OpenStreetMap
PLACES = {3627: "Ravne na Koroškem – Tolsti Vrh", 4950: "Ljubljana – Vič", 11115: "Ljubljana – Sostro",
          30315: "Ljubljana – Koseze", 36499: "Gozd Martuljek", 44525: "Deskle", 51963: "Ljubljana – Štepanjsko naselje",
          63169: "Ljubljana – Vevče", 73114: "Seča", 89929: "Maribor", 94619: "Nova Gorica – Rožna Dolina"}
log = logging.getLogger(__name__)


def place_name(location: int, lat: float, lon: float) -> str:
    """Readable site name; a place not in the table is named after the nearest town."""
    near = min(TOWNS, key=lambda t: (t.lat - lat) ** 2 + ((t.lon - lon) * 0.69) ** 2)
    return f"{PLACES.get(location) or 'near ' + near.name} (citizen sensor {location})"


def parse_day(text: str, sensor: int) -> pd.DataFrame:
    """One archive CSV -> 15-min means."""
    df = pd.read_csv(io.StringIO(text), sep=";", low_memory=False)
    df = df[df["lat"].between(*BOX[:2]) & df["lon"].between(*BOX[2:])]
    ts = pd.to_datetime(df["timestamp"], utc=True, errors="coerce", format="ISO8601").dt.floor("15min")
    out = []
    for c, (var, _, scale, _) in VARS.items():
        if c in df.columns:
            m = pd.to_numeric(df[c], errors="coerce").groupby(ts).mean().dropna() * scale
            out.append(pd.DataFrame({"series_id": f"{NAME}:{sensor}:{var}", "timestamp": m.index,
                                     "value": m.round(3).to_numpy()}))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["series_id", "timestamp", "value"])


class Archive:
    def __init__(self):
        self.sess, self.lim = get_session(), RateLimiter(0.5)

    def sensors(self) -> dict[int, dict]:
        """Sensors seen now or in an earlier run."""
        path = source_dir(NAME) / "sensors.json"
        known = {int(k): v for k, v in json.loads(path.read_text("utf-8")).items()} if path.exists() else {}
        with self.lim:
            r = self.sess.get(LIVE, timeout=60)
        r.raise_for_status()
        for x in r.json():
            loc = x["location"]
            if loc.get("indoor"):
                continue
            known[x["sensor"]["id"]] = {"type": x["sensor"]["sensor_type"]["name"], "lat": float(loc["latitude"]),
                                        "lon": float(loc["longitude"]), "elevation": loc.get("altitude"),
                                        "location": loc["id"]}
        path.write_text(json.dumps(known, indent=1), "utf-8")
        return known

    def _get(self, url: str):
        for attempt in range(6):   # the archive sometimes cuts a file short
            try:
                with self.lim:
                    return self.sess.get(url, timeout=60)
            except (requests.exceptions.ChunkedEncodingError, requests.exceptions.ConnectionError) as e:
                if attempt == 5:
                    raise
                log.warning("%s: %s, retrying", url.rsplit("/", 1)[-1], type(e).__name__)
                time.sleep(10 * (attempt + 1))

    def day(self, sid: int, kind: str, day: dt.date) -> str | None:
        f = f"{day}_{kind.lower()}_sensor_{sid}.csv"
        # finished years are moved into a folder of their own, most of them gzipped
        urls = [f"{ARCHIVE}/{day}/{f}"] if day.year == dt.date.today().year else [
            f"{ARCHIVE}/{day.year}/{day}/{f}.gz", f"{ARCHIVE}/{day.year}/{day}/{f}", f"{ARCHIVE}/{day}/{f}"]
        for u in urls:
            r = self._get(u)
            if r.status_code == 404:
                continue
            r.raise_for_status()
            b = r.content
            return (gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b).decode("utf-8", "replace")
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


def add_arguments(p):
    p.add_argument("--start", default=FIRST.isoformat())
    p.add_argument("--force", action="store_true")


def run(args):
    arc, end = Archive(), yesterday()
    sensors = arc.sensors()
    log.info("%s: %d sensors", NAME, len(sensors))
    months = list(pd.period_range(max(parse_date(args.start), FIRST), end, freq="M"))[::-1]
    for sid, s in sensors.items():
        seen, gap = set(), 0
        for i, m in enumerate(months):   # newest first; 12 empty months in a row = before the sensor existed
            name, last = f"{sid}_{m}", m.end_time.date()
            refresh = last >= end - dt.timedelta(days=3)
            if already_done(NAME, name) and not refresh and not args.force:
                continue
            days = [d.date() for d in pd.date_range(m.start_time, min(last, end))]
            df = arc.month(sid, s["type"], days, probe=gap > 0)
            if df.empty:
                gap += 1
                if not refresh:
                    mark_empty(NAME, name)
                if gap >= 12:
                    for rest in months[i + 1:]:
                        mark_empty(NAME, f"{sid}_{rest}")
                    break
                continue
            gap = 0
            seen |= set(df["series_id"])
            save_frame(df, NAME, name)
        write_series_meta(NAME, [
            {"series_id": f"{NAME}:{sid}:{var}", "domain": DOMAIN, "freq": "15min", "unit": unit, "variable": var,
             "label": f"{label}, citizen sensor {sid}", "station_id": str(s["location"]),
             "station_name": place_name(s["location"], s["lat"], s["lon"]), "lat": s["lat"], "lon": s["lon"],
             "elevation": s["elevation"], "sensor_type": s["type"], "region": "SI", "covariate_type": "past",
             "statistic": "mean", "timestamp_note": "UTC start of the 15-min interval",
             "provenance": f"Sensor.Community, {ARCHIVE}"}
            for var, unit, _, label in VARS.values() if f"{NAME}:{sid}:{var}" in seen])
