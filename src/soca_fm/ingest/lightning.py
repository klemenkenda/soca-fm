"""Lightning flashes over Slovenia — EUMETSAT MTG Lightning Imager (LI), from 2024-07.

The geostationary Lightning Imager sees the light of lightning from above, day and night:
cloud-to-ground and in-cloud flashes together (it cannot tell them apart). Pixel size over
central Europe is about 7 km. Each 10-minute file (collection EO:EUM:DAT:0691, "LFL") lists
every flash on the Earth disc; we keep those in BOX.

Output
  files/flashes_YYYY-MM.csv   one row per flash in BOX: time, position, duration, size
  lfl_YYYY-MM                 flashes per 10 minutes: lightning:<SI|NUTS3 id>:flash_count
A row exists for each 10 minutes the satellite delivered, so 0 = no lightning seen and a
missing row = no data. The time stamp is the start of the interval (UTC).

Needs a EUMETSAT login (see _eumetsat_auth.py). Each run completes the current and the
previous month, then goes back month by month.
"""
from __future__ import annotations

import datetime as dt
import io
import logging
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import _eumetsat_auth as auth
from .common import get_session, out_path, save_frame, save_raw, source_dir, write_series_meta

NAME = "lightning"
DOMAIN = "meteo"
DESCRIPTION = "EUMETSAT MTG Lightning Imager: flashes over Slovenia, per 10 minutes and region (2024-07 →)"
AUTH = "EUMETSAT login (python -m soca_fm.ingest._eumetsat_auth login)"
PROVENANCE = dict(
    publisher="EUMETSAT",
    landing="https://data.eumetsat.int/data/map/EO:EUM:DAT:0691",
    endpoints=["https://api.eumetsat.int/data/search-products/2.0.0/os",
               "https://api.eumetsat.int/data/download/2.0.0/collections/EO:EUM:DAT:0691"],
    docs="https://user.eumetsat.int/resources/user-guides/mtg-li-level-2-data-guide",
    licence="CC BY 4.0 (EUMETSAT core data)",
    licence_url="https://user.eumetsat.int/resources/user-guides/data-registration-and-licensing",
    attribution="Contains modified EUMETSAT Meteosat data",
    checked="2026-12-19",
)

COLLECTION = "EO:EUM:DAT:0691"
SEARCH = "https://api.eumetsat.int/data/search-products/2.0.0/os"
START = dt.date(2024, 7, 4)          # first file 14:00 UTC
BOX = {"minlat": 45.0, "maxlat": 47.2, "minlon": 13.0, "maxlon": 17.0}
STEP = pd.Timedelta(minutes=10)
EPOCH = pd.Timestamp("2000-01-01", tz="UTC")
COLS = ["slot", "time", "lat", "lon", "duration_ms", "footprint_px", "groups", "events"]
WARNINGS = ("l1b_missing_warning", "l1b_geolocation_warning", "l1b_radiometric_warning")
log = logging.getLogger(__name__)
_token_lock = threading.Lock()
_nc_lock = threading.Lock()         # the netCDF library crashes when threads share it


def _headers() -> dict:
    with _token_lock:      # a renewal replaces both tokens: one thread at a time
        return {"Authorization": "Bearer " + auth.access_token()}


def list_day(sess, day: dt.date) -> dict[pd.Timestamp, str]:
    """{interval start: download address} of one day."""
    r = sess.get(SEARCH, params={"pi": COLLECTION, "format": "json", "c": 400, "sort": "start,time,1",
                                 "dtstart": f"{day}T00:00:00Z", "dtend": f"{day}T23:59:59Z"}, timeout=120)
    r.raise_for_status()
    out = {}
    for f in sorted(r.json().get("features", []), key=lambda f: f["id"]):   # id ends in the creation time: newest wins
        t = pd.Timestamp(f["properties"]["date"].split("/")[0]).floor("10min")
        if t.date() == day:
            out[t] = f["properties"]["links"]["data"][0]["href"]
    return out


def parse(content: bytes, slot: pd.Timestamp) -> tuple[pd.DataFrame, bool]:
    """Flashes in BOX, and whether the file carries an input-data warning."""
    import netCDF4
    z = zipfile.ZipFile(io.BytesIO(content))
    body = [n for n in z.namelist() if "CHK-BODY" in n and n.endswith(".nc")]
    if not body:
        raise ValueError("no flash file in the product")
    raw = z.read(body[0])
    with _nc_lock, netCDF4.Dataset("lfl.nc", memory=raw) as d:
        warn = any(int(np.ma.filled(d[k][...], 0)) for k in WARNINGS if k in d.variables)

        def col(k):
            return np.ma.filled(np.ma.asarray(d[k][:], dtype=float), np.nan)
        lat, lon = col("latitude"), col("longitude")
        i = (lat >= BOX["minlat"]) & (lat <= BOX["maxlat"]) & (lon >= BOX["minlon"]) & (lon <= BOX["maxlon"])
        df = pd.DataFrame({
            "slot": slot, "time": EPOCH + pd.to_timedelta(np.round(col("flash_time")[i], 3), unit="s"),
            "lat": lat[i].round(4), "lon": lon[i].round(4), "duration_ms": col("flash_duration")[i],
            "footprint_px": col("flash_footprint")[i], "groups": col("number_of_groups")[i],
            "events": col("number_of_events")[i]})
    return df, warn


def fetch(sess, slot: pd.Timestamp, url: str):
    """(slot, flashes, warning), or None if the file cannot be had now; the next run asks again."""
    for attempt in range(3):
        try:
            r = sess.get(url, headers=_headers(), timeout=180)
            if r.status_code == 200:
                return (slot, *parse(r.content, slot))
            log.warning("[%s] %s: HTTP %d", NAME, slot, r.status_code)
            if r.status_code == 404:
                return None
        except auth.LoginNeeded:
            raise
        except (OSError, ValueError, zipfile.BadZipFile) as e:
            log.warning("[%s] %s: %s", NAME, slot, type(e).__name__)
        time.sleep(5 * (attempt + 1))
    return None


def regions_of(lat, lon) -> np.ndarray:
    """NUTS3 id of each point, '' outside Slovenia (geo.point_region for many points)."""
    from .geo import nuts3_regions
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    out = np.full(len(lat), "", dtype=object)

    def inside(ring):
        a = np.asarray([p[:2] for p in ring], float)
        b, hit = np.roll(a, 1, axis=0), np.zeros(len(lat), bool)
        for (xi, yi), (xj, yj) in zip(a, b):
            if yi != yj:
                hit ^= ((yi > lat) != (yj > lat)) & (lon < (xj - xi) * (lat - yi) / (yj - yi) + xi)
        return hit
    for rid, r in nuts3_regions().items():
        for poly in r["polygons"]:
            hit = inside(poly[0])
            for hole in poly[1:]:
                hit &= ~inside(hole)
            out[hit] = rid
    return out


def counts(flashes: pd.DataFrame, slots: dict[pd.Timestamp, bool]) -> pd.DataFrame:
    """Tidy flash counts of every delivered interval, zeros included. ``slots``: interval -> warning."""
    from .geo import nuts3_regions
    idx = pd.DatetimeIndex(sorted(slots), name="timestamp")
    reg = regions_of(flashes["lat"], flashes["lon"])
    flags = np.where([slots[t] for t in idx], "suspect", None)
    frames = []
    for rid in ["SI", *sorted(nuts3_regions())]:
        hit = flashes.loc[reg != "" if rid == "SI" else reg == rid, "slot"]
        n = hit.value_counts().reindex(idx, fill_value=0)
        frames.append(pd.DataFrame({"series_id": f"{NAME}:{rid}:flash_count", "timestamp": idx,
                                    "value": n.to_numpy(float), "quality_flag": flags}))
    return pd.concat(frames, ignore_index=True)


def load_month(month: str) -> tuple[pd.DataFrame, dict[pd.Timestamp, bool]]:
    """What an earlier run saved for this month."""
    p, ev = out_path(NAME, f"lfl_{month}"), source_dir(NAME) / "files" / f"flashes_{month}.csv"
    if not (p.exists() and ev.exists()):
        return pd.DataFrame(columns=COLS), {}
    df = pd.read_parquet(p) if p.suffix == ".parquet" else pd.read_csv(p)
    df = df[df["series_id"] == f"{NAME}:SI:flash_count"]
    slots = dict(zip(pd.to_datetime(df["timestamp"], utc=True), df["quality_flag"].eq("suspect")))
    old = pd.read_csv(ev)
    for c in ("slot", "time"):
        old[c] = pd.to_datetime(old[c], utc=True, format="ISO8601")
    return old, slots


def save_month(month: str, flashes: pd.DataFrame, slots: dict[pd.Timestamp, bool]) -> None:
    flashes = flashes[COLS].sort_values(["slot", "time"])
    out = flashes.copy()
    for c, f in (("slot", "%Y-%m-%dT%H:%MZ"), ("time", "%Y-%m-%dT%H:%M:%S.%fZ")):
        out[c] = pd.to_datetime(out[c], utc=True).dt.strftime(f)
    save_raw(out.to_csv(index=False), NAME, f"flashes_{month}.csv")   # events first: load_month needs both
    save_frame(counts(flashes, slots), NAME, f"lfl_{month}")


def run_month(sess, first: dt.date, start: dt.date, workers: int) -> int:
    """Fetch what is missing of one month; returns the number of new files."""
    month = f"{first:%Y-%m}"
    flashes, slots = load_month(month)
    day, stop = max(first, start), min((first + dt.timedelta(days=32)).replace(day=1),
                                       dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(days=1))
    parts, new = [flashes] if len(flashes) else [], 0
    with ThreadPoolExecutor(workers) as pool:
        while day < stop:
            expected = pd.date_range(pd.Timestamp(day, tz="UTC"), periods=144, freq=STEP)
            if any(t not in slots for t in expected):
                todo = {t: u for t, u in list_day(sess, day).items() if t not in slots}
                for res in pool.map(lambda kv: fetch(sess, *kv), todo.items()):
                    if res:
                        slot, df, warn = res
                        slots[slot] = warn
                        new += 1
                        if len(df):
                            parts.append(df)
            day += dt.timedelta(days=1)
    if new:
        save_month(month, pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=COLS), slots)
    log.info("[%s] %s: %d new files, %d intervals", NAME, month, new, len(slots))
    return new


def write_meta() -> None:
    from .geo import nuts3_regions, region_centroids
    sites = [("SI", "Slovenia", 46.12, 14.82)] + [(p.id, nuts3_regions()[p.id]["name"], p.lat, p.lon)
                                                   for p in region_centroids()]
    write_series_meta(NAME, [{
        "series_id": f"{NAME}:{rid}:flash_count", "domain": DOMAIN, "freq": "10min", "unit": "flashes/10min",
        "region": rid, "region_name": f"Lightning – {name}", "lat": lat, "lon": lon,
        "coord_source": "approximate (centre of the area)", "variable": "flash_count",
        "description": "Flashes seen by the MTG Lightning Imager, cloud-to-ground and in-cloud together; "
                       "0 = none seen, missing = no satellite data",
        "timestamp_note": "start of the 10-minute interval, UTC", "covariate_type": "past"}
        for rid, name, lat, lon in sites])


def add_arguments(p):
    p.add_argument("--start", type=dt.date.fromisoformat, default=START, help="first day (default 2024-07-04)")
    p.add_argument("--workers", type=int, default=4, help="parallel downloads (EUMETSAT allows 15)")


def run(args):
    sess = get_session()
    auth.access_token()          # fail at once, with a clear message, if a login is needed
    write_meta()
    first = dt.datetime.now(dt.timezone.utc).date().replace(day=1)
    recent = {first, (first - dt.timedelta(days=1)).replace(day=1)}
    while first >= args.start.replace(day=1):
        if first in recent or not out_path(NAME, f"lfl_{first:%Y-%m}").exists():   # older months: once
            run_month(sess, first, args.start, args.workers)
        first = (first - dt.timedelta(days=1)).replace(day=1)
