"""ECMWF open data (IFS / AIFS forecasts as issued) — public AWS bucket, no auth.

  s3://ecmwf-forecasts (eu-central-1), HTTPS: https://ecmwf-forecasts.s3.eu-central-1.amazonaws.com
  <YYYYMMDD>/<HH>z/ifs/0p25/oper/<YYYYMMDDHH>0000-<step>h-oper-fc.grib2  (+ .index JSON-lines)
  archive from 2023-01-18; data.ecmwf.int keeps only the last ~4 days.

This is the ARCHIVED-AS-ISSUED NWP needed for leakage-free known-future
covariates (PROPOSAL §4.3). Each .index line gives param/step/_offset/_length,
so only the selected surface fields are fetched with HTTP Range requests
(~0.7 MB per global field). Each field is decoded with eccodes and CROPPED to
Slovenia ±0.5° (16×9 points at 0.25°) at download time, giving one parquet per
run in the future-covariate schema (PROPOSAL §4.2):
    series_id = ecmwf:<lat>_<lon>:<param> | timestamp = valid time | value | issue_time
Raw global GRIB2 is kept only with --keep-grib (≈100 MB/run otherwise ≈150 GB).
Requires ``pip install eccodes`` (binary wheels include the ecCodes library).
S3 returns 'SlowDown' when hammered: requests are rate-limited.
License: CC BY 4.0.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import re
import time

import pandas as pd

from .common import (RateLimiter, already_done, get_session, parse_date, save_frame, source_dir,
                     write_series_meta, yesterday)
from .geo import SI_BBOX

NAME = "ecmwf_opendata"
DOMAIN = "nwp"
DESCRIPTION = "ECMWF IFS/AIFS open-data forecasts as issued (2023-01→), selected surface fields via byte ranges"
AUTH = None
PROVENANCE = dict(
    publisher="European Centre for Medium-Range Weather Forecasts (ECMWF)",
    landing="https://www.ecmwf.int/en/forecasts/datasets/open-data",
    endpoints=["https://ecmwf-forecasts.s3.eu-central-1.amazonaws.com"],
    licence="CC BY 4.0 and the ECMWF Terms of Use",
    licence_short="CC BY 4.0",
    licence_url="https://www.ecmwf.int/en/terms-use",
    attribution="Source: ECMWF open data, https://www.ecmwf.int (CC BY 4.0); fields cropped to Slovenia and "
                "converted to time series",
    checked="2026-12-19",
)

BUCKET = "https://ecmwf-forecasts.s3.eu-central-1.amazonaws.com"
DEFAULT_PARAMS = "2t,2d,tp,10u,10v,msl,sp,tcc,ssrd,sd"
DEFAULT_STEPS = ",".join(str(s) for s in list(range(0, 145, 6)) + list(range(150, 241, 6)))
log = logging.getLogger(__name__)


# bucket layout changed over time: 0p4-beta/ (2023) → ifs/0p4-beta/ → ifs/0p25/ (2024-02→)
LAYOUT_PREFERENCE = ["ifs/0p25", "ifs/0p4-beta", "0p4-beta"]


def get(sess, lim, url, **kw):
    """GET with S3 'SlowDown' (503) backoff."""
    for attempt in range(8):
        with lim:
            r = sess.get(url, timeout=120, **kw)
        if r.status_code != 503:
            return r
        time.sleep(min(60, 2 ** attempt))
    r.raise_for_status()
    return r


def detect_model_path(sess, lim, day: dt.date, hour: int, wanted: str) -> str | None:
    """Return the model sub-path present for this run (``wanted`` or a fallback)."""
    r = get(sess, lim, f"{BUCKET}/", params={"list-type": "2", "prefix": f"{day:%Y%m%d}/{hour:02d}z/",
                                             "delimiter": "/"})
    tops = set(re.findall(r"<Prefix>[^<]*?/\d\dz/([^<]+?)/</Prefix>", r.text))
    if wanted.split("/")[0] in tops and wanted != "auto":
        return wanted
    if "ifs" in tops:
        r2 = get(sess, lim, f"{BUCKET}/", params={"list-type": "2", "prefix": f"{day:%Y%m%d}/{hour:02d}z/ifs/",
                                                  "delimiter": "/"})
        subs = set(re.findall(r"<Prefix>[^<]*?/ifs/([^<]+?)/</Prefix>", r2.text))
        for cand in LAYOUT_PREFERENCE:
            if cand.startswith("ifs/") and cand[4:] in subs:
                return cand
    return "0p4-beta" if "0p4-beta" in tops else None


def run_prefix(day: dt.date, hour: int, model: str, stream: str) -> str:
    return f"{day:%Y%m%d}/{hour:02d}z/{model}/{stream}/"


def file_stem(day: dt.date, hour: int, step: int, stream: str) -> str:
    kind = "ef" if stream == "enfo" else "fc"
    return f"{day:%Y%m%d}{hour:02d}0000-{step}h-{stream}-{kind}"


BOX = (SI_BBOX[0] - 0.5, SI_BBOX[1] - 0.5, SI_BBOX[2] + 0.5, SI_BBOX[3] + 0.5)


def crop_grib(blob: bytes, box=BOX) -> pd.DataFrame:
    """Decode concatenated GRIB2 messages and keep grid points inside ``box``."""
    import eccodes
    import numpy as np

    rows = []
    off = 0
    while off < len(blob):
        # each GRIB message starts with 'GRIB' and declares its total length (bytes 8–15, GRIB2)
        if blob[off:off + 4] != b"GRIB":
            nxt = blob.find(b"GRIB", off + 1)
            if nxt < 0:
                break
            off = nxt
        length = int.from_bytes(blob[off + 8:off + 16], "big")
        h = eccodes.codes_new_from_message(blob[off:off + length])
        off += length
        try:
            g = lambda k: eccodes.codes_get(h, k)
            if g("gridType") != "regular_ll":
                continue
            ni, nj = g("Ni"), g("Nj")
            lat0, lon0 = g("latitudeOfFirstGridPointInDegrees"), g("longitudeOfFirstGridPointInDegrees")
            dlat, dlon = g("jDirectionIncrementInDegrees"), g("iDirectionIncrementInDegrees")
            sign = -1 if g("jScansPositively") == 0 else 1
            lats = lat0 + sign * dlat * np.arange(nj)
            lons = ((lon0 + dlon * np.arange(ni) + 180) % 360) - 180
            jj = np.where((lats >= box[1]) & (lats <= box[3]))[0]
            ii = np.where((lons >= box[0]) & (lons <= box[2]))[0]
            vals = eccodes.codes_get_values(h).reshape(nj, ni)[np.ix_(jj, ii)]
            issue = pd.Timestamp(f"{g('dataDate')}{g('dataTime'):04d}", tz="UTC")
            valid = issue + pd.Timedelta(hours=int(g("step")))
            la, lo = np.meshgrid(lats[jj], lons[ii], indexing="ij")
            rows.append(pd.DataFrame({"param": g("shortName"), "lat": la.ravel().round(3),
                                      "lon": lo.ravel().round(3), "value": vals.ravel(),
                                      "issue_time": issue, "timestamp": valid, "units": g("units")}))
        finally:
            eccodes.codes_release(h)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def parse_index(text: str) -> list[dict]:
    return [json.loads(l) for l in text.splitlines() if l.strip()]


def fetch_fields(sess, lim, url: str, entries: list[dict]) -> bytes:
    out = bytearray()
    for e in entries:
        a, n = int(e["_offset"]), int(e["_length"])
        r = get(sess, lim, url, headers={"Range": f"bytes={a}-{a + n - 1}"})
        r.raise_for_status()
        out += r.content
    return bytes(out)


def add_arguments(p):
    p.add_argument("--start", default="2023-01-18")
    p.add_argument("--end", default=None)
    p.add_argument("--hours", default="0,12", help="run hours (00/06/12/18; 06/18 are shorter)")
    p.add_argument("--model", default="auto",
                   help="auto (best IFS layout per run) | ifs/0p25 | aifs-single/0p25 ...")
    p.add_argument("--stream", default="oper")
    p.add_argument("--params", default=DEFAULT_PARAMS)
    p.add_argument("--steps", default=DEFAULT_STEPS)
    p.add_argument("--keep-grib", action="store_true", help="also keep raw global GRIB2 fields")
    p.add_argument("--workers", type=int, default=6, help="runs fetched in parallel (S3 handles it; SlowDown → backoff)")
    p.add_argument("--force", action="store_true")


_GRIB_LOCK = threading.Lock()  # ecCodes decoding is serialised (cheap) to stay thread-safe
_TLS = threading.local()


def _session():
    if not hasattr(_TLS, "sess"):
        _TLS.sess = get_session()
    return _TLS.sess


def process_run(day: dt.date, hour: int, args, params, steps, lim) -> None:
    sess = _session()
    name = f"run_{day:%Y%m%d}{hour:02d}"
    if already_done(NAME, name) and not args.force:
        return
    try:
        model = detect_model_path(sess, lim, day, hour, args.model)
    except Exception as e:
        log.error("run %s %02dz: listing failed (%s)", day, hour, e)
        return
    if model is None:
        log.warning("run %s %02dz: no IFS data in bucket", day, hour)
        return
    pref = run_prefix(day, hour, model, args.stream)
    parts, n_err = [], 0
    for step in steps:
        stem = file_stem(day, hour, step, args.stream)
        try:
            ri = get(sess, lim, f"{BUCKET}/{pref}{stem}.index")
            if ri.status_code in (403, 404):
                continue  # step not produced for this run/model
            ri.raise_for_status()
            sel = [e for e in parse_index(ri.text) if e.get("param") in params]
            if not sel:
                continue
            blob = fetch_fields(sess, lim, f"{BUCKET}/{pref}{stem}.grib2", sel)
            if args.keep_grib:
                d = source_dir(NAME) / "files" / name / model.replace("/", "_")
                d.mkdir(parents=True, exist_ok=True)
                (d / f"{stem}.grib2").write_bytes(blob)
            with _GRIB_LOCK:
                parts.append(crop_grib(blob))
        except Exception as e:
            n_err += 1
            log.error("run %s %02dz step %s: %s", day, hour, step, e)
    if not parts or n_err:
        log.warning("run %s %02dz: %d steps ok, %d errors — not marked done", day, hour, len(parts), n_err)
        if not parts:
            return
    df = pd.concat(parts, ignore_index=True)
    df["series_id"] = ("ecmwf:" + df["lat"].map("{:.2f}".format) + "_" + df["lon"].map("{:.2f}".format)
                       + ":" + df["param"])
    df["model"] = model
    save_frame(df[["series_id", "timestamp", "value", "issue_time", "lat", "lon", "param", "units", "model"]],
               NAME, name if not n_err else name + "_partial")
    log.info("run %s %02dz (%s): %d steps, %d rows", day, hour, model, len(parts), len(df))


def run(args):
    from concurrent.futures import ThreadPoolExecutor

    lim = RateLimiter(0.05)
    start, end = parse_date(args.start), parse_date(args.end, yesterday())
    params = set(args.params.split(","))
    steps = [int(s) for s in args.steps.split(",")]
    jobs = []
    day = start
    while day <= end:
        jobs += [(day, int(h)) for h in args.hours.split(",")]
        day += dt.timedelta(days=1)
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for f in [ex.submit(process_run, d, h, args, params, steps, lim) for d, h in jobs]:
            f.result()
