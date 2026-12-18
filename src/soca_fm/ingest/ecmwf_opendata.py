"""ECMWF open data (IFS / AIFS forecasts as issued) — public AWS bucket, no auth.

  s3://ecmwf-forecasts (eu-central-1), HTTPS: https://ecmwf-forecasts.s3.eu-central-1.amazonaws.com
  <YYYYMMDD>/<HH>z/ifs/0p25/oper/<YYYYMMDDHH>0000-<step>h-oper-fc.grib2  (+ .index JSON-lines)
  archive from 2023-01-18; data.ecmwf.int keeps only the last ~4 days.

This is the ARCHIVED-AS-ISSUED NWP needed for leakage-free known-future
covariates (PROPOSAL §4.3). Each .index line gives param/step/_offset/_length,
so only the selected surface fields are fetched with HTTP Range requests
(~0.5–1 MB per global field). Fields are stored as raw GRIB2 under
raw/ecmwf_opendata/files/<run>/; point/catchment extraction (cfgrib/eccodes)
happens in the dataset layer, not here.
S3 returns 'SlowDown' when hammered: requests are rate-limited.
License: CC BY 4.0.
"""
from __future__ import annotations

import datetime as dt
import json
import logging

from .common import RateLimiter, get_session, parse_date, source_dir, yesterday

NAME = "ecmwf_opendata"
DOMAIN = "nwp"
DESCRIPTION = "ECMWF IFS/AIFS open-data forecasts as issued (2023-01→), selected surface fields via byte ranges"
AUTH = None

BUCKET = "https://ecmwf-forecasts.s3.eu-central-1.amazonaws.com"
DEFAULT_PARAMS = "2t,2d,tp,10u,10v,msl,sp,tcc,ssrd,sd"
DEFAULT_STEPS = ",".join(str(s) for s in list(range(0, 145, 6)) + list(range(150, 241, 6)))
log = logging.getLogger(__name__)


def run_prefix(day: dt.date, hour: int, model: str, stream: str) -> str:
    return f"{day:%Y%m%d}/{hour:02d}z/{model}/{stream}/"


def file_stem(day: dt.date, hour: int, step: int, stream: str) -> str:
    kind = "ef" if stream == "enfo" else "fc"
    return f"{day:%Y%m%d}{hour:02d}0000-{step}h-{stream}-{kind}"


def parse_index(text: str) -> list[dict]:
    return [json.loads(l) for l in text.splitlines() if l.strip()]


def fetch_fields(sess, lim, url: str, entries: list[dict]) -> bytes:
    out = bytearray()
    for e in entries:
        a, n = int(e["_offset"]), int(e["_length"])
        with lim:
            r = sess.get(url, headers={"Range": f"bytes={a}-{a + n - 1}"}, timeout=120)
        r.raise_for_status()
        out += r.content
    return bytes(out)


def add_arguments(p):
    p.add_argument("--start", default="2023-01-18")
    p.add_argument("--end", default=None)
    p.add_argument("--hours", default="0,12", help="run hours (00/06/12/18; 06/18 are shorter)")
    p.add_argument("--model", default="ifs/0p25", help="ifs/0p25 | ifs/0p4-beta | aifs-single/0p25 ...")
    p.add_argument("--stream", default="oper")
    p.add_argument("--params", default=DEFAULT_PARAMS)
    p.add_argument("--steps", default=DEFAULT_STEPS)
    p.add_argument("--force", action="store_true")


def run(args):
    sess, lim = get_session(), RateLimiter(0.2)
    start, end = parse_date(args.start), parse_date(args.end, yesterday())
    params = set(args.params.split(","))
    steps = [int(s) for s in args.steps.split(",")]
    day = start
    while day <= end:
        for hour in [int(h) for h in args.hours.split(",")]:
            out_dir = source_dir(NAME) / "files" / f"{day:%Y%m%d}{hour:02d}" / args.model.replace("/", "_")
            done = out_dir / "_complete"
            if done.exists() and not args.force:
                continue
            out_dir.mkdir(parents=True, exist_ok=True)
            pref = run_prefix(day, hour, args.model, args.stream)
            for step in steps:
                stem = file_stem(day, hour, step, args.stream)
                target = out_dir / f"{stem}.grib2"
                if target.exists() and not args.force:
                    continue
                with lim:
                    ri = sess.get(f"{BUCKET}/{pref}{stem}.index", timeout=60)
                if ri.status_code in (403, 404):
                    continue  # step not produced for this run/model
                ri.raise_for_status()
                sel = [e for e in parse_index(ri.text) if e.get("param") in params]
                if sel:
                    target.write_bytes(fetch_fields(sess, lim, f"{BUCKET}/{pref}{stem}.grib2", sel))
            done.touch()
            log.info("run %s %02dz done", day, hour)
        day += dt.timedelta(days=1)
