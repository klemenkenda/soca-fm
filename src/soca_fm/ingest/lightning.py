"""Lightning flashes over Slovenia — EUMETSAT MTG Lightning Imager (LI), from 2024-07.

The geostationary Lightning Imager sees the light of lightning from above, day and night:
cloud-to-ground and in-cloud flashes together (it cannot tell them apart). Pixel size over
central Europe is about 7 km. Each 10-minute file (collection EO:EUM:DAT:0691, "LFL") lists
every flash on the Earth disc; we keep those in BOX.

Output
  files/flashes_YYYY-MM.csv   one row per flash in BOX: time, position, duration, size
  files/unreadable_YYYY-MM.json  files that came but could not be read, and in how many runs
  lfl_YYYY-MM                 flashes per 10 minutes: lightning:<SI|NUTS3 id>:flash_count
A row exists for each 10 minutes the satellite delivered, so 0 = no lightning seen and a
missing row = no data. The time stamp is the start of the interval (UTC).
A file that came but could not be read in GIVE_UP runs is not asked for again: its interval stays
missing. A newer file of the interval, or its line removed from unreadable_YYYY-MM.json, starts anew.

Needs a EUMETSAT login (see _eumetsat_auth.py). Each run completes the current and the
previous month, then goes back month by month.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import limits
from . import _eumetsat_auth as auth
from .chunks import SAVED, Chunk, plan_months, run_chunks
from .common import get_session, out_path, save_frame, save_raw, source_dir, write_series_meta
from .contract import Connector, Opt, Options, Product
from .http import FetchError
from .http import fetch as http_fetch
from .meta import SeriesMeta, period

NAME = "lightning"
DOMAIN = "meteo"
DESCRIPTION = "EUMETSAT MTG Lightning Imager: flashes over Slovenia, per 10 minutes and region (2024-07 →)"
AUTH = "EUMETSAT login (python -m soca_fm.ingest._eumetsat_auth login)"
PROVENANCE = dict(
    publisher="EUMETSAT",
    landing="https://data.eumetsat.int/data/map/EO:EUM:DAT:0691",
    endpoints=[
        "https://api.eumetsat.int/data/search-products/2.0.0/os",
        "https://api.eumetsat.int/data/download/2.0.0/collections/EO:EUM:DAT:0691",
    ],
    docs="https://user.eumetsat.int/resources/user-guides/mtg-li-level-2-data-guide",
    licence="CC BY 4.0 (EUMETSAT core data)",
    licence_url="https://user.eumetsat.int/resources/user-guides/data-registration-and-licensing",
    attribution="Contains modified EUMETSAT Meteosat data",
    checked="2026-12-19",
)

COLLECTION = "EO:EUM:DAT:0691"
SEARCH = "https://api.eumetsat.int/data/search-products/2.0.0/os"
START = dt.date(2024, 7, 4)  # first file 14:00 UTC
BOX = {"minlat": 45.0, "maxlat": 47.2, "minlon": 13.0, "maxlon": 17.0}
STEP = pd.Timedelta(minutes=10)
EPOCH = pd.Timestamp("2000-01-01", tz="UTC")
COLS = ["slot", "time", "lat", "lon", "duration_ms", "footprint_px", "groups", "events"]
WARNINGS = ("l1b_missing_warning", "l1b_geolocation_warning", "l1b_radiometric_warning")
log = logging.getLogger(__name__)
_token_lock = threading.Lock()
_nc_lock = threading.Lock()  # the netCDF library crashes when threads share it

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "flashes",
            mode="periodic",
            every=dt.timedelta(minutes=60),
            job="lightning",
            title="Lightning over Slovenia (EUMETSAT satellite)",
            timeout=dt.timedelta(minutes=2880),
            late=dt.timedelta(minutes=4500),
        )
    ],
    options=[Opt("--workers", type=int, default=4, help="parallel downloads (EUMETSAT allows 15)")],
)
GIVE_UP = 24  # runs (hourly) in which a file came but could not be read
UNREADABLE = "unreadable"
RECENT_MONTHS = 2  # the current and the previous month are completed at every run


def _headers() -> dict:
    with _token_lock:  # a renewal replaces both tokens: one thread at a time
        return {"Authorization": "Bearer " + auth.access_token()}


def list_day(sess, day: dt.date) -> dict[pd.Timestamp, str]:
    """{interval start: download address} of one day."""
    r = sess.get(
        SEARCH,
        params={
            "pi": COLLECTION,
            "format": "json",
            "c": 400,
            "sort": "start,time,1",
            "dtstart": f"{day}T00:00:00Z",
            "dtend": f"{day}T23:59:59Z",
        },
        timeout=120,
    )
    r.raise_for_status()
    out = {}
    for f in sorted(r.json().get("features", []), key=lambda f: f["id"]):  # id ends in the creation time: newest wins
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
    raw = limits.member(z, body[0])
    with _nc_lock, netCDF4.Dataset("lfl.nc", memory=raw) as d:
        warn = any(int(np.ma.filled(d[k][...], 0)) for k in WARNINGS if k in d.variables)

        def col(k):
            return np.ma.filled(np.ma.asarray(d[k][:], dtype=float), np.nan)

        lat, lon = col("latitude"), col("longitude")
        i = (lat >= BOX["minlat"]) & (lat <= BOX["maxlat"]) & (lon >= BOX["minlon"]) & (lon <= BOX["maxlon"])
        df = pd.DataFrame(
            {
                "slot": slot,
                "time": EPOCH + pd.to_timedelta(np.round(col("flash_time")[i], 3), unit="s"),
                "lat": lat[i].round(4),
                "lon": lon[i].round(4),
                "duration_ms": col("flash_duration")[i],
                "footprint_px": col("flash_footprint")[i],
                "groups": col("number_of_groups")[i],
                "events": col("number_of_events")[i],
            }
        )
    return df, warn


def fetch(sess, slot: pd.Timestamp, url: str):
    """(slot, flashes, warning), UNREADABLE if the file came but cannot be read, or None if it cannot be had now.
    Three tries, 5 and 10 s apart: a bad status (not 404) and a file that cannot be read are tried again."""
    got: dict = {}

    def check(r):
        if r.status_code == 404:
            return False
        if r.status_code != 200:
            return f"HTTP {r.status_code}"
        try:
            got["res"] = (slot, *parse(r.content, slot))
        except (OSError, ValueError, zipfile.BadZipFile) as e:
            return type(e).__name__
        return False

    try:
        r = http_fetch(
            sess, url, attempts=3, backoff=lambda n: 5 * (n + 1), retry_if=check, headers=_headers(), timeout=180
        )
    except FetchError as e:
        log.warning("[%s] %s: %s", NAME, slot, e)
        return None
    if "res" in got:
        return got["res"]
    log.warning("[%s] %s: no usable answer (HTTP %d)", NAME, slot, r.status_code)
    return UNREADABLE if r.status_code == 200 else None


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
        frames.append(
            pd.DataFrame(
                {
                    "series_id": f"{NAME}:{rid}:flash_count",
                    "timestamp": idx,
                    "value": n.to_numpy(float),
                    "quality_flag": flags,
                }
            )
        )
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
    save_raw(out.to_csv(index=False), NAME, f"flashes_{month}.csv")  # events first: load_month needs both
    save_frame(counts(flashes, slots), NAME, f"lfl_{month}")


def load_unreadable(month: str) -> dict[str, dict]:
    """{interval start: {"url", "runs"}} of the files that came but could not be read."""
    p = source_dir(NAME) / "files" / f"unreadable_{month}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _given_up(bad: dict[str, dict], slot: pd.Timestamp, url: str) -> bool:
    b = bad.get(slot.isoformat())
    return b is not None and b["url"] == url and b["runs"] >= GIVE_UP


def _count_unreadable(bad: dict[str, dict], slot: pd.Timestamp, url: str) -> None:
    """One more run in which this file could not be read; says it once when it was the last."""
    b = bad.get(slot.isoformat())
    runs = b["runs"] + 1 if b is not None and b["url"] == url else 1
    bad[slot.isoformat()] = {"url": url, "runs": runs}
    if runs == GIVE_UP:
        log.warning("[%s] %s: could not be read in %d runs, not asked for again: stays missing", NAME, slot, runs)


def _month(sess, first: dt.date, start: dt.date, workers: int, end: dt.date | None = None) -> tuple[int, int, int]:
    """Fetch what is missing of one month: (new files, files listed by the provider, listed but not fetched)."""
    month = f"{first:%Y-%m}"
    flashes, slots = load_month(month)
    bad = load_unreadable(month)
    before = dict(bad)
    last = end or dt.datetime.now(dt.timezone.utc).date()
    day, stop = max(first, start), min((first + dt.timedelta(days=32)).replace(day=1), last + dt.timedelta(days=1))
    parts, new, listed, failed = [flashes] if len(flashes) else [], 0, 0, 0
    with ThreadPoolExecutor(workers) as pool:
        while day < stop:
            expected = pd.date_range(pd.Timestamp(day, tz="UTC"), periods=144, freq=STEP)
            if any(t not in slots for t in expected):
                everything = list_day(sess, day)
                listed += len(everything)
                todo = {t: u for t, u in everything.items() if t not in slots and not _given_up(bad, t, u)}
                for (t, u), res in zip(todo.items(), pool.map(lambda kv: fetch(sess, *kv), todo.items())):
                    if res == UNREADABLE:
                        _count_unreadable(bad, t, u)
                        failed += not _given_up(bad, t, u)
                    elif res:
                        slot, df, warn = res
                        slots[slot] = warn
                        bad.pop(slot.isoformat(), None)
                        new += 1
                        if len(df):
                            parts.append(df)
                    else:
                        failed += 1
            day += dt.timedelta(days=1)
    if new:
        save_month(month, pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=COLS), slots)
    if bad != before:
        save_raw(json.dumps(bad, indent=1, sort_keys=True), NAME, f"unreadable_{month}.json")
    log.info("[%s] %s: %d new files, %d intervals", NAME, month, new, len(slots))
    return new, listed, failed


def run_month(sess, first: dt.date, start: dt.date, workers: int, end: dt.date | None = None) -> int:
    """Fetch what is missing of one month; returns the number of new files."""
    return _month(sess, first, start, workers, end)[0]


def write_meta() -> None:
    from .geo import nuts3_regions, region_centroids

    sites = [("SI", "Slovenia", 46.12, 14.82)] + [
        (p.id, nuts3_regions()[p.id]["name"], p.lat, p.lon) for p in region_centroids()
    ]
    write_series_meta(
        NAME,
        [
            SeriesMeta(
                f"{NAME}:{rid}:flash_count",
                domain=DOMAIN,
                station_id=rid,
                station_name=f"Lightning \u2013 {name}",
                variable="flash_count",
                unit="flashes/10min",
                period=period("10min"),
                time_label="period_start",
                time_source="feed",
                lat=lat,
                lon=lon,
                coord_source="approximate (centre of the area)",
                aliases={"region": "station_id", "region_name": "station_name"},
                extra={
                    "freq": "10min",
                    "description": "Flashes seen by the MTG Lightning Imager, cloud-to-ground and in-cloud together; "
                    "0 = none seen, missing = no satellite data",
                    "timestamp_note": "start of the 10-minute interval, UTC",
                    "covariate_type": "past",
                },
            )
            for rid, name, lat, lon in sites
        ],
    )


def plan(product: str, opts: Options) -> list[Chunk]:
    """One chunk per calendar month from ``--start`` to today, named ``lfl_YYYY-MM``. The current and the
    previous month are open: they are completed at every run; older months are fetched once."""
    return plan_months(
        opts.start or START,
        opts.end or opts.today,
        open_last=RECENT_MONTHS,
        today=opts.today,
        name=lambda a, b, is_open: f"lfl_{a:%Y-%m}",
    )


def run(product: str, opts: Options) -> list[str]:
    chunks = plan(product, opts)
    sess = None
    if not opts.dry_run:
        sess = get_session()
        auth.access_token()  # fail at once, with a clear message, if a login is needed
        write_meta()

    def fetch_one(c: Chunk):
        new, listed, failed = _month(sess, c.start.replace(day=1), c.start, opts.workers, c.end)
        if new:
            return SAVED  # save_month stored both files
        if failed and not c.open:  # not empty: the provider lists files that could not be fetched
            raise RuntimeError(f"{failed} of {listed} files could not be fetched")
        return None  # nothing (yet): a closed month is marked empty

    # the recent months are completed at every run (hourly): half an hour is "fresh", an hour is not
    return run_chunks(NAME, chunks, fetch_one, opts, refresh_open_after=dt.timedelta(minutes=30))
