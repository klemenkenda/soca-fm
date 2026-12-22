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
import re
import threading

import pandas as pd

from .chunks import SKIPPED, Chunk, remove_replaced, run_chunks
from .common import RateLimiter, get_session, save_frame, source_dir, write_series_meta
from .contract import Connector, Opt, Options, Product
from .geo import SI_BBOX
from .http import fetch as http_fetch
from .meta import SeriesMeta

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
START = dt.date(2023, 1, 18)
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    # one product: the archive since 2023 and the scheduled run are the same command; a run that is on
    # disk is not fetched again, so the scheduled run only takes what has been issued since
    # Asked every half hour, because the forecasts of plan 13 read the newest run and are issued
    # soon after it comes: the 00 UTC run is in the bucket at about 07:35 UTC, the 12 UTC run at
    # 19:35 (measured 2026-12-20 and 21). A run that is not there yet costs a few requests.
    products=[
        Product(
            "runs",
            mode="periodic",
            every=dt.timedelta(minutes=30),
            job="ecmwf_opendata",
            title="ECMWF open forecasts (kept for a few days)",
            timeout=dt.timedelta(minutes=360),
            late=dt.timedelta(hours=6),
            args="--hours 0 --recent-hours 12 --params 2t,tp,10u,10v,msl,ssrd,tcc --steps "
            "0,6,12,18,24,30,36,42,48,54,60,66,72,84,96,120,144,168,192,216,240",
        )
    ],
    options=[
        Opt("--hours", default="0,12", help="run hours (00/06/12/18; 06/18 are shorter)"),
        Opt(
            "--recent-hours",
            default="",
            help="more run hours, taken only for today and the two days before (no archive of them is built)",
        ),
        Opt("--model", default="auto", help="auto (best IFS layout per run) | ifs/0p25 | aifs-single/0p25 ..."),
        Opt("--stream", default="oper"),
        Opt("--params", default=DEFAULT_PARAMS),
        Opt("--steps", default=DEFAULT_STEPS),
        Opt("--keep-grib", action="store_true", help="also keep raw global GRIB2 fields"),
        Opt("--workers", type=int, default=6, help="runs fetched in parallel (S3 handles it; SlowDown -> backoff)"),
    ],
)


# bucket layout changed over time: 0p4-beta/ (2023) → ifs/0p4-beta/ → ifs/0p25/ (2024-02→)
LAYOUT_PREFERENCE = ["ifs/0p25", "ifs/0p4-beta", "0p4-beta"]


def get(sess, lim, url, **kw):
    """GET with S3 'SlowDown' (503) backoff: eight tries, 1, 2, 4 ... 60 s apart."""
    r = http_fetch(
        sess, url, attempts=8, backoff=lambda n: min(60, 2**n), retry_on=(503,), limiter=lim, timeout=120, **kw
    )
    if r.status_code == 503:
        r.raise_for_status()
    return r


def detect_model_path(sess, lim, day: dt.date, hour: int, wanted: str) -> str | None:
    """Return the model sub-path present for this run (``wanted`` or a fallback)."""
    r = get(
        sess, lim, f"{BUCKET}/", params={"list-type": "2", "prefix": f"{day:%Y%m%d}/{hour:02d}z/", "delimiter": "/"}
    )
    tops = set(re.findall(r"<Prefix>[^<]*?/\d\dz/([^<]+?)/</Prefix>", r.text))
    if wanted.split("/")[0] in tops and wanted != "auto":
        return wanted
    if "ifs" in tops:
        r2 = get(
            sess,
            lim,
            f"{BUCKET}/",
            params={"list-type": "2", "prefix": f"{day:%Y%m%d}/{hour:02d}z/ifs/", "delimiter": "/"},
        )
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
        if blob[off : off + 4] != b"GRIB":
            nxt = blob.find(b"GRIB", off + 1)
            if nxt < 0:
                break
            off = nxt
        length = int.from_bytes(blob[off + 8 : off + 16], "big")
        h = eccodes.codes_new_from_message(blob[off : off + length])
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
            rows.append(
                pd.DataFrame(
                    {
                        "param": g("shortName"),
                        "lat": la.ravel().round(3),
                        "lon": lo.ravel().round(3),
                        "value": vals.ravel(),
                        "issue_time": issue,
                        "timestamp": valid,
                        "units": g("units"),
                    }
                )
            )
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


_GRIB_LOCK = threading.Lock()  # ecCodes decoding is serialised (cheap) to stay thread-safe
_TLS = threading.local()


def _session():
    if not hasattr(_TLS, "sess"):
        _TLS.sess = get_session()
    return _TLS.sess


RECENT = dt.timedelta(days=2)  # --recent-hours: today and this many days before
MISSING_AFTER = dt.timedelta(days=7)  # a run not in the bucket by then does not come any more


def _late(day: dt.date, opts) -> bool:
    """The run of ``day`` is old enough that its absence is final: the runner marks it empty."""
    return day < (getattr(opts, "today", None) or dt.date.today()) - MISSING_AFTER


COLUMNS = ["series_id", "timestamp", "value", "issue_time", "lat", "lon", "param", "units", "model"]


class Incomplete(RuntimeError):
    """Some steps of a run failed: what came is kept as ``<name>_partial`` and the run is asked again."""


def process_run(day: dt.date, hour: int, opts, params, steps, lim):
    """Fetch one run. Returns its frame; ``SKIPPED`` when the bucket has nothing for it yet (it is
    asked again, not marked); or None when it is older than ``MISSING_AFTER`` and still not there
    (the runner marks it empty, so the many runs the bucket never had are not asked at every run). A failed listing or a failed step raises; with some steps
    stored, what came is kept under ``<name>_partial`` first."""
    sess = _session()
    name = f"run_{day:%Y%m%d}{hour:02d}"
    try:
        model = detect_model_path(sess, lim, day, hour, opts.model)
    except Exception as e:
        raise RuntimeError(f"run {day} {hour:02d}z: listing failed ({e})") from e
    if model is None:
        if not _late(day, opts):  # asked every half hour until it comes: not worth a warning
            log.info("run %s %02dz: not in the bucket yet", day, hour)
            return SKIPPED
        log.warning("run %s %02dz: no IFS data in bucket", day, hour)
        return None
    pref = run_prefix(day, hour, model, opts.stream)
    parts, n_err = [], 0
    for step in steps:
        stem = file_stem(day, hour, step, opts.stream)
        try:
            ri = get(sess, lim, f"{BUCKET}/{pref}{stem}.index")
            if ri.status_code in (403, 404):
                continue  # step not produced for this run/model
            ri.raise_for_status()
            sel = [e for e in parse_index(ri.text) if e.get("param") in params]
            if not sel:
                continue
            blob = fetch_fields(sess, lim, f"{BUCKET}/{pref}{stem}.grib2", sel)
            if opts.keep_grib:
                d = source_dir(NAME) / "files" / name / model.replace("/", "_")
                d.mkdir(parents=True, exist_ok=True)
                (d / f"{stem}.grib2").write_bytes(blob)
            with _GRIB_LOCK:
                parts.append(crop_grib(blob))
        except Exception as e:
            n_err += 1
            log.error("run %s %02dz step %s: %s", day, hour, step, e)
    if not parts:
        if n_err:
            raise RuntimeError(f"run {day} {hour:02d}z: all {n_err} steps failed")
        log.warning("run %s %02dz: no step there yet", day, hour)
        return None if _late(day, opts) else SKIPPED
    df = pd.concat(parts, ignore_index=True)
    df["series_id"] = (
        "ecmwf:" + df["lat"].map("{:.2f}".format) + "_" + df["lon"].map("{:.2f}".format) + ":" + df["param"]
    )
    df["model"] = model
    df = df[COLUMNS]
    if n_err:  # kept under a partial name; the next run asks for the full set
        save_frame(df, NAME, name + "_partial")
        raise Incomplete(f"{len(parts)} steps ok, {n_err} failed; kept as {name}_partial")
    log.info("run %s %02dz (%s): %d steps, %d rows", day, hour, model, len(parts), len(df))
    return df


def series_meta(df: pd.DataFrame) -> list[SeriesMeta]:
    """One record per grid point and parameter of a stored run."""
    one = df.drop_duplicates("series_id")
    return [
        SeriesMeta(
            r.series_id,
            domain=DOMAIN,
            variable=r.param,
            unit=r.units if isinstance(r.units, str) and r.units else None,
            lat=float(r.lat),
            lon=float(r.lon),
            time_source="feed",
            extra={"kind": "forecast", "model": r.model},
        )
        for r in one.itertuples(index=False)
    ]


def plan(product: str, opts: Options) -> list[Chunk]:
    """One chunk per run (day and hour): ``run_<YYYYMMDD><HH>``. A run is stored as issued and never
    changes, so every chunk is closed, and has no end: it is whole on its own day."""
    # to today: a run of today that is not in the bucket yet is asked again at the next run (SKIPPED)
    start, end = opts.start or START, opts.end or opts.today
    hours = [int(h) for h in opts.hours.split(",")]
    recent = [int(h) for h in (getattr(opts, "recent_hours", "") or "").split(",") if h.strip()]
    out, day = [], start
    while day <= end:
        fresh = recent if day >= opts.today - RECENT else []
        out += [Chunk(f"run_{day:%Y%m%d}{h:02d}", day, None, False, (day, h)) for h in sorted({*hours, *fresh})]
        day += dt.timedelta(days=1)
    return out


def run(product: str, opts: Options) -> list[str]:
    lim = RateLimiter(0.05)
    params = set(opts.params.split(","))
    steps = [int(x) for x in opts.steps.split(",")]

    def fetch_one(c: Chunk):
        return process_run(*c.item, opts, params, steps, lim)

    def after(c: Chunk, df) -> None:
        remove_replaced(NAME, c.name, c.name + "_partial")  # the file of an earlier try with failed steps
        write_series_meta(NAME, series_meta(df))

    return run_chunks(NAME, plan(product, opts), fetch_one, opts, after=after, workers=opts.workers)
