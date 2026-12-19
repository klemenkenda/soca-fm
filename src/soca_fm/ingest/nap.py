"""NAP (nap.si) B2B poller: builds our own archive of Slovenian live road data.

The National Access Point publishes only the *current* state of each feed, so the
history exists only if we poll it. Each poll fetches every selected dataset, parses
it to the tidy schema and writes a small staging table under
``raw/nap/_polls/<YYYYMMDD>/``. At the first poll of a new day the previous days
are merged into one table per dataset and day (``<dataset>_<YYYYMMDD>.parquet``),
with duplicates (the same measurement seen in two polls) removed.

Parsers (DATEX II v3 unless noted):

  quantity    ElaboratedDataPublication / physicalQuantity: road weather, wind,
              motorway travel times, FCD segment travel times. One series per
              station (sourceIdentification or predefined location) and quantity.
  parking     ParkingStatusPublication: vacant spaces / vehicles / occupancy per
              facility (public parking, truck parking).
  ev          Prometej IDACS energy-infrastructure status: per site and nationally,
              the number of charging points in each status, at poll time.
  situations  SituationPublication (events, TISA events, roadworks): number of
              active situation records per record type, nationally, at poll time.
  geojson     Border delays (GeoJSON): numeric feature properties per crossing.
  raw         Kept only as gzip payloads (VMS status, TMP active strategies).

A gzip copy of the payload is also kept for the small feeds (``raw_every`` polls),
so categorical content (road-surface state, event descriptions, VMS texts) can be
re-parsed later. The counters feed keeps running in ``traffic --what nap``.

Credentials: NAP_USERNAME / NAP_PASSWORD plus the dataset permissions in the NAP
profile (granted 2026-12-18 until 2029-12-18). See DATA-CATALOGUE.md §7b.
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import logging
import os
import re
import shutil
import time
from collections import Counter
from xml.etree import ElementTree as ET

import pandas as pd

from .common import get_session, out_path, record_retrieval, save_frame, save_raw, source_dir, write_series_meta
from .traffic_si import NapAuth

NAME = "nap"
DOMAIN = "mobility"
DESCRIPTION = "NAP live road data poller: road weather, wind, travel times, FCD, parking, EV charging, events"
AUTH = "NAP_USERNAME/NAP_PASSWORD + per-dataset permission"
PROVENANCE = dict(
    publisher="NAP, Nacionalna točka dostopa (Slovenian National Access Point for road traffic data); data from "
              "DARS, DRSI and others",
    landing="https://www.nap.si/en",
    endpoints=["https://b2b.nap.si/data/", "https://b2b.nap.si/uc/user/token"],
    licence="terms accepted at NAP B2B registration; no public licence page found",
    licence_short="NAP B2B terms",
    licence_url="https://www.nap.si/en",
    attribution="NAP, Nacionalna točka dostopa, https://www.nap.si (data owners: DARS, DRSI and others)",
    notes="Access granted per dataset on 2026-12-18 until 2029-12-18. Keep a copy of the accepted terms with the "
          "project records. Dataset codes: DATA-CATALOGUE.md section 7b.",
    watch=["NAP B2B registration terms; no public licence"],
    checked="2026-12-19",
)

DATA_URL = "https://b2b.nap.si/data/"
LOCAL_TZ = "Europe/Ljubljana"
log = logging.getLogger(__name__)

# key → (B2B code, parser, keep raw every N polls (0 = never), domain note)
DATASETS: dict[str, tuple[str, str, int]] = {
    "weather_dars": ("b2b.weather.dars.datexii33", "quantity", 1),
    "weather_drsi1": ("b2b.weather.drsi1.datexii33", "quantity", 1),
    "weather_drsi2": ("b2b.weather.drsi2.datexii33", "quantity", 1),
    "wind": ("b2b.wind.datexii33", "quantity", 1),
    "traveltimes": ("b2b.traveltimes.promet.datexii33", "quantity", 0),
    "fcd": ("b2b.fcd.datexii33.status", "quantity", 0),
    "parking": ("b2b.sipark.datexii33.status", "parking", 1),
    "truckparking": ("b2b.truckparking.datexii3.status", "parking", 1),
    "ev": ("b2b.prometej.energyInfrastructureStatusPublication", "ev", 0),
    "events": ("b2b.events.datexii33", "situations", 1),
    "events_tisa": ("b2b.srti.datexii33", "situations", 1),
    "roadworks": ("b2b.roadworks.datexii33", "situations", 1),
    "borderdelays": ("b2b.borderdelays.geojson", "geojson", 1),
    "vms": ("b2b.dars.vms.datexii3.status", "raw", 4),
    "tmp": ("b2b.dars.tmp.datexii3.operations", "raw", 1),
}
# FCD segments: keep only the travel time (free-flow time is static, delay is derivable)
KEEP_PARAMS = {"fcd": {"travelTime"}}
UNITS = {"duration": "s", "speed": "km/h", "windSpeed": "km/h", "percentage": "%", "temperature": "°C",
         "millimetresPerHourIntensity": "mm/h", "precipitationIntensity": "mm/h", "metres": "m",
         "distance": "m", "directionBearing": "deg", "depth": "m", "numberOfVacantSpaces": "count",
         "numberOfVehicles": "count", "occupancy": "%"}
_GENERIC_LEAVES = set(UNITS) | {"value", "dewPointTemperature"}


def _tag(e) -> str:
    return e.tag.rsplit("}", 1)[-1]


def _xml(payload: bytes) -> ET.Element:
    if payload[:2] == b"\x1f\x8b":          # some feeds are served gzip-compressed
        payload = gzip.decompress(payload)
    # sipark declares utf-16 but sends utf-8: drop the declaration
    payload = re.sub(rb"^\s*<\?xml[^>]*\?>", b"", payload, count=1)
    return ET.fromstring(payload)


def _ts(s: str | None, fallback: pd.Timestamp) -> pd.Timestamp:
    if not s:
        return fallback
    t = pd.Timestamp(s)
    if t.tzinfo is None:                     # FCD and some feeds send local time without offset
        t = t.tz_localize(LOCAL_TZ, ambiguous="NaT", nonexistent="NaT")
    return t.tz_convert("UTC") if not pd.isna(t) else fallback


def _child(e, *names):
    for c in e.iter():
        if _tag(c) in names:
            return c
    return None


def _num(text: str | None) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- parsers
def parse_quantity(root, key, fetched, meta):
    rows = []
    keep = KEEP_PARAMS.get(key)
    for pq in root.iter():
        if _tag(pq) != "physicalQuantity":
            continue
        src = _child(pq, "sourceIdentification")
        ref = _child(pq, "predefinedLocationReference")
        station = (src.text.strip() if src is not None and src.text else
                   ref.get("id") if ref is not None else None)
        if station is None:
            loc = _child(pq, "specificLocation")
            station = f"alertc{loc.text.strip()}" if loc is not None and loc.text else None
        bd = _child(pq, "basicData")
        if station is None or bd is None:
            continue
        tv = _child(bd, "timeValue")
        ts = _ts(tv.text.strip() if tv is not None and tv.text else None, fetched)
        dtype = (bd.get("{http://www.w3.org/2001/XMLSchema-instance}type") or "").split(":")[-1]

        def walk(e, path):
            name = _tag(e)
            if name in ("measurementOrCalculationTime", "pertinentLocation", "source"):
                return
            idx = e.get("index")
            here = path + [name + (f"_{idx}" if idx is not None else "")]
            kids = list(e)
            if not kids:
                v = _num(e.text)
                if v is None:
                    return
                parts = here[1:]  # drop 'basicData'
                param = parts[-2] if len(parts) >= 2 and name in _GENERIC_LEAVES else parts[-1]
                if len(parts) >= 3 and "_" in parts[-3]:   # indexed container, e.g. sensor depth
                    param = f"{parts[-3]}.{param}"
                if keep and param not in keep:
                    return
                sid = f"nap:{key}:{station}:{param}"
                rows.append((sid, ts, v))
                if sid not in meta:
                    lat, lon = _child(pq, "latitude"), _child(pq, "longitude")
                    nm = _child(pq, "value") if _child(pq, "sourceName") is not None else None
                    meta[sid] = {"series_id": sid, "domain": DOMAIN, "dataset": key, "station": station,
                                 "param": param, "datex_type": dtype, "unit": UNITS.get(name, name),
                                 "lat": _num(lat.text) if lat is not None else None,
                                 "lon": _num(lon.text) if lon is not None else None,
                                 "name": nm.text.strip() if nm is not None and nm.text else None,
                                 "region": "SI", "covariate_type": "past"}
                return
            for c in kids:
                walk(c, here)

        walk(bd, [])
    return rows


def parse_parking(root, key, fetched, meta):
    rows = []
    pub = _child(root, "publicationTime")
    pub_ts = _ts(pub.text.strip() if pub is not None and pub.text else None, fetched)
    for psi in root.iter():
        if _tag(psi) != "parkingStatusInformation":
            continue
        ref = _child(psi, "reference")
        if ref is None:
            continue
        lu = _child(psi, "lastUpdated")
        ts = _ts(lu.text.strip(), pub_ts) if lu is not None and lu.text else pub_ts
        occ = _child(psi, "occupancy")
        for leaf in (occ.iter() if occ is not None else []):
            if list(leaf):
                continue
            v = _num(leaf.text)
            if v is None:
                continue
            param = _tag(leaf)
            sid = f"nap:{key}:{ref.get('id')}:{param}"
            rows.append((sid, ts, v))
            meta.setdefault(sid, {"series_id": sid, "domain": DOMAIN, "dataset": key, "station": ref.get("id"),
                                  "param": param, "unit": UNITS.get(param, ""), "region": "SI",
                                  "covariate_type": "past"})
    return rows


def parse_ev(root, key, fetched, meta):
    national: Counter = Counter()
    rows = []
    for site in root.iter():
        if _tag(site) != "energyInfrastructureSiteStatus":
            continue
        ref = _child(site, "reference")
        sid_site = ref.get("id") if ref is not None else None
        c: Counter = Counter()
        for rp in site.iter():
            if _tag(rp) == "refillPointStatus":
                st = _child(rp, "status")
                c[(st.text or "unknown").strip() if st is not None else "unknown"] += 1
        c["total"] = sum(c.values())
        national.update(c)
        for status, n in c.items():
            rows.append((f"nap:ev:{sid_site}:{status}", fetched, float(n)))
    for status, n in national.items():
        rows.append((f"nap:ev:SI:{status}", fetched, float(n)))
    for sid, _, _ in rows:
        if sid not in meta:
            _, _, site, status = sid.split(":", 3)
            meta[sid] = {"series_id": sid, "domain": DOMAIN, "dataset": key, "station": site,
                         "param": f"charging_points_{status}", "unit": "count", "region": "SI",
                         "covariate_type": "past"}
    return rows


def parse_situations(root, key, fetched, meta):
    xsi = "{http://www.w3.org/2001/XMLSchema-instance}type"
    c: Counter = Counter()
    for rec in root.iter():
        if _tag(rec) == "situationRecord":
            c[(rec.get(xsi) or "unknown").split(":")[-1]] += 1
    c["total"] = sum(c.values())
    rows = [(f"nap:{key}:SI:{t}", fetched, float(n)) for t, n in c.items()]
    for sid, _, _ in rows:
        meta.setdefault(sid, {"series_id": sid, "domain": DOMAIN, "dataset": key, "station": "SI",
                              "param": "active_" + sid.rsplit(":", 1)[-1], "unit": "count",
                              "region": "SI", "covariate_type": "past"})
    return rows


def parse_geojson(payload, key, fetched, meta):
    js = json.loads(payload)
    rows = []
    for i, f in enumerate(js.get("features", [])):
        props = f.get("properties") or {}
        fid = props.get("id") or props.get("Id") or props.get("name") or props.get("Title") or i
        for k, v in props.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool) and k.lower() not in ("id",):
                sid = f"nap:{key}:{fid}:{k}"
                rows.append((sid, fetched, float(v)))
                meta.setdefault(sid, {"series_id": sid, "domain": DOMAIN, "dataset": key, "station": str(fid),
                                      "param": k, "region": "SI", "covariate_type": "past"})
    rows.append((f"nap:{key}:SI:n_features", fetched, float(len(js.get("features", [])))))
    return rows


PARSERS = {"quantity": parse_quantity, "parking": parse_parking, "ev": parse_ev,
           "situations": parse_situations}


def parse(key: str, payload: bytes, fetched: pd.Timestamp, meta: dict) -> pd.DataFrame:
    kind = DATASETS[key][1]
    if kind == "raw":
        return pd.DataFrame()
    rows = (parse_geojson(payload, key, fetched, meta) if kind == "geojson"
            else PARSERS[kind](_xml(payload), key, fetched, meta))
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    df["fetched"] = fetched
    return df


# --------------------------------------------------------------------------- storage
def _poll_dir(day: dt.date):
    return source_dir(NAME) / "_polls" / f"{day:%Y%m%d}"


def compact(before: dt.date) -> None:
    """Merge staging tables of each finished day into one table per dataset and day."""
    root = source_dir(NAME) / "_polls"
    if not root.exists() or os.environ.get("SOCA_FM_NO_COMPACT"):   # the backup on atena keeps single polls
        return
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        day = dt.datetime.strptime(d.name, "%Y%m%d").date()
        if day >= before:
            continue
        for key in sorted({f.name.rsplit("_", 1)[0] for f in d.glob("*.parquet")}):
            parts = [pd.read_parquet(f) for f in sorted(d.glob(f"{key}_*.parquet"))]
            if out_path(NAME, f"{key}_{day:%Y%m%d}").exists():   # polls that arrived late (from the backup)
                parts.append(pd.read_parquet(out_path(NAME, f"{key}_{day:%Y%m%d}")))
            df = pd.concat(parts, ignore_index=True)
            df = df.sort_values("fetched").drop_duplicates(["series_id", "timestamp"], keep="first")
            save_frame(df, NAME, f"{key}_{day:%Y%m%d}")
        shutil.rmtree(d)
        log.info("[nap] compacted polls of %s", day)


def poll_once(sess, auth, keys, n_poll, meta) -> dict:
    fetched = pd.Timestamp.now(tz="UTC").floor("s")
    stamp = f"{fetched:%H%M%S}"
    day = fetched.date()
    stats = {}
    for key in keys:
        code, kind, raw_every = DATASETS[key]
        try:
            r = sess.get(DATA_URL + code, headers=auth.header(), timeout=180)
            if r.status_code == 401:
                r = sess.get(DATA_URL + code, headers=auth.header(force=True), timeout=180)
            if r.status_code in (401, 403):
                raise RuntimeError(f"{r.status_code}: permission for {code} not granted?")
            r.raise_for_status()
            payload = r.content
            if raw_every and n_poll % raw_every == 0:
                body = payload if payload[:2] == b"\x1f\x8b" else gzip.compress(payload)
                save_raw(body, NAME, f"{day:%Y%m%d}/{key}_{fetched:%Y%m%dT%H%M%S}.gz")
            df = parse(key, payload, fetched, meta)
            if not df.empty:
                out = _poll_dir(day)
                out.mkdir(parents=True, exist_ok=True)
                tmp = out / f"{key}_{stamp}.parquet.part"
                df.to_parquet(tmp, index=False)
                tmp.replace(out / f"{key}_{stamp}.parquet")
                record_retrieval(NAME, out / f"{key}_{stamp}.parquet", chunk=f"_polls/{key}_{stamp}", df=df,
                                 nap_code=code)
            stats[key] = len(df)
        except Exception as e:  # one broken feed must not stop the others
            log.error("[nap] %s failed: %s", key, e)
            stats[key] = -1
    return stats


# --------------------------------------------------------------------------- CLI
def add_arguments(p):
    p.add_argument("--datasets", default=",".join(DATASETS),
                   help=f"comma list of {', '.join(DATASETS)}")
    p.add_argument("--loop-minutes", type=float, default=None,
                   help="keep polling every N minutes (otherwise one poll)")


def run(args):
    keys = [k.strip() for k in args.datasets.split(",") if k.strip()]
    bad = set(keys) - set(DATASETS)
    if bad:
        raise SystemExit(f"unknown datasets: {sorted(bad)}")
    sess, n = get_session(retries=3), 0
    auth = NapAuth(sess)
    meta: dict[str, dict] = {}
    written: set[str] = set()
    while True:
        t0 = time.time()
        compact(before=pd.Timestamp.now(tz="UTC").date())
        stats = poll_once(sess, auth, keys, n, meta)
        new = [m for sid, m in meta.items() if sid not in written]
        if new:
            write_series_meta(NAME, new)
            written.update(m["series_id"] for m in new)
        log.info("[nap] poll %d: %s (%.0f s)", n, " ".join(f"{k}={v}" for k, v in stats.items()),
                 time.time() - t0)
        n += 1
        if not args.loop_minutes:
            break
        time.sleep(max(0.0, args.loop_minutes * 60 - (time.time() - t0)))
