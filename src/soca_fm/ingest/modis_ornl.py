"""MODIS / VIIRS land products at points — ORNL DAAC MODIS Web Service, no auth.

  https://modis.ornl.gov/rst/api/v1/<product>/subset?latitude=&longitude=&band=&startDate=A2024001&endDate=..
     &kmAboveBelow=0&kmLeftRight=0     (Accept: application/json; keep ≤10 dates per request)
Products (46 available, list: /rst/api/v1/products): NDVI/EVI (MOD13Q1, 250 m, 16-day),
LST (MOD11A2, 1 km, 8-day), LAI/FPAR (MOD15A2H), ET (MOD16A2GF), GPP (MOD17A2H),
VIIRS NDVI (VNP13A1), SMAP soil moisture (SPL3SMP_E). Raw integer values are stored;
the per-band scale factor is recorded in series metadata.
Daily MOD11A1 / MOD10A1 (snow) are not in this service → AppEEARS (Earthdata login).
"""
from __future__ import annotations

import logging

import pandas as pd

from . import chunks as chunklib
from .chunks import Chunk
from .common import RateLimiter, get_session, mark_empty, save_frame, write_series_meta
from .contract import Alias, Connector, Opt, Options, Product
from .geo import resolve_points
from .http import fetch
from .meta import SeriesMeta

NAME = "modis_ornl"
DOMAIN = "satellite"
DESCRIPTION = "MODIS/VIIRS point series (NDVI, EVI, LST, LAI, ET, GPP) via ORNL DAAC web service (2000→)"
AUTH = None
PROVENANCE = dict(
    publisher="ORNL DAAC (NASA), MODIS/VIIRS subsetting web service",
    landing="https://modis.ornl.gov/",
    endpoints=["https://modis.ornl.gov/rst/api/v1"],
    licence="NASA open data, no use restrictions; cite the products",
    licence_short="NASA open data",
    licence_url="https://www.earthdata.nasa.gov/engage/open-data-services-software-policies/data-use-guidance",
    attribution="ORNL DAAC TESViS Global Subsets Tool; cite the MODIS product DOIs (see gee.PROVENANCE)",
    citations=["ORNL DAAC (2018). Terrestrial Ecology Subsetting & Visualization Services (TESViS) Global Subsets "
               "Tool. ORNL DAAC, Oak Ridge, Tennessee, USA. https://doi.org/10.3334/ORNLDAAC/1379"],
    notes="ORNL refused bulk requests on 2026-12-18; replaced by gee (D-019). One partial file is kept.",
    checked="2026-12-19",
)

API = "https://modis.ornl.gov/rst/api/v1"
DEFAULT = {
    "MOD13Q1": ["250m_16_days_NDVI", "250m_16_days_EVI"],
    "MOD11A2": ["LST_Day_1km", "LST_Night_1km"],
    "MOD15A2H": ["Lai_500m", "Fpar_500m"],
    "MOD16A2GF": ["ET_500m"],
    "MOD17A2H": ["Gpp_500m"],
}
FROM_YEAR = 2000
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME, domain=DOMAIN, title=DESCRIPTION, auth=AUTH, provenance=PROVENANCE,
    products=[Product("points", mode="backfill")],
    options=[Opt("--points", default="towns,regions", help="towns | regions | grid:0.25 | all (comma-combinable)"),
             Opt("--workers", type=int, default=3, help="ORNL allows max 10 concurrent requests per host")],
    aliases=[Alias("--products", to="only"),                      # MOD13Q1,MOD11A2,...: the items of the run
             Alias("--from-year", to="start", year=True)],        # the first year of the dates asked for
)




class _Tries:
    """A limiter for ``fetch`` that also counts the tries (a 400 is retried on the first two only)."""

    def __init__(self, limiter=None):
        self.n, self.limiter = 0, limiter

    def __enter__(self):
        self.n += 1
        if self.limiter is not None:
            self.limiter.__enter__()
        return self

    def __exit__(self, *exc):
        return False


def _get(sess, url, params, lim=None):
    """ORNL returns 503 (and sometimes a spurious 400) when overloaded: back off generously.
    Six tries, 30 s x try number between them; a 400 is believed from the third try on."""
    tries = _Tries(lim)
    r = fetch(sess, url, params=params, headers={"Accept": "application/json"}, timeout=180, attempts=6,
              backoff=lambda n: 30 * (n + 1), retry_on=(429, 500, 502, 503, 504),
              retry_if=lambda resp: resp.status_code == 400 and tries.n <= 2, limiter=tries)
    r.raise_for_status()
    return r


def dates(sess, product: str, lat: float, lon: float, lim=None) -> list[str]:
    r = _get(sess, f"{API}/{product}/dates", {"latitude": lat, "longitude": lon}, lim)
    return [d["modis_date"] for d in r.json()["dates"]]


def subset(sess, product, band, lat, lon, d0, d1, lim=None) -> dict:
    r = _get(sess, f"{API}/{product}/subset", {
        "latitude": lat, "longitude": lon, "band": band, "startDate": d0, "endDate": d1,
        "kmAboveBelow": 0, "kmLeftRight": 0}, lim)
    return r.json()


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per product and point: ``<product>_<point>``."""
    products = opts.items(DEFAULT)
    unknown = [p for p in products if p not in DEFAULT]
    if unknown:
        raise SystemExit(f"modis_ornl: unknown product {unknown[0]!r} (known: {', '.join(DEFAULT)})")
    return [Chunk(f"{prod}_{pt.id}", item=(pt, prod))
            for pt in resolve_points(opts.get("points", "towns,regions")) for prod in products]


def run(product: str, opts: Options) -> list[str]:
    from concurrent.futures import ThreadPoolExecutor

    left = chunklib.todo(NAME, plan(product, opts), force=opts.force)
    if opts.dry_run:
        return [c.name for c in left]
    lim = RateLimiter(0.5)
    from_year = opts.start.year if opts.start else FROM_YEAR
    with ThreadPoolExecutor(max_workers=opts.get("workers", 3)) as ex:  # ORNL is slow (~5 s/request), not strict
        results = list(ex.map(lambda c: _safe(c, from_year, lim), left))
    written = [c.name for c, ok in zip(left, results) if ok]
    failed = sum(1 for ok in results if ok is None)
    if failed and not written:
        raise RuntimeError(f"[{NAME}] {failed} chunk(s) failed and nothing was written")
    if failed:
        log.warning("[%s] %d chunk(s) failed, %d written", NAME, failed, len(written))
    return written


def _safe(c: Chunk, from_year: int, lim) -> bool | None:
    try:
        return _one(c, from_year, lim)
    except Exception as e:          # one chunk must not end the others; the error is counted
        log.error("[%s] %s failed: %s: %s", NAME, c.name, type(e).__name__, e)
        return None


def _one(c: Chunk, from_year: int, lim) -> bool | None:
    """True: stored; False: nothing there (marked empty); None: failed (logged)."""
    pt, product = c.item
    sess = get_session()
    try:
        all_dates = [d for d in dates(sess, product, pt.lat, pt.lon, lim) if int(d[1:5]) >= from_year]
    except Exception as e:
        log.error("%s %s: dates failed (%s) — skipping, re-run to resume", product, pt.id, e)
        return None
    rows, meta, failed = [], {}, False
    for band in DEFAULT.get(product, []):
        for i in range(0, len(all_dates), 10):
            part = all_dates[i:i + 10]
            try:
                js = subset(sess, product, band, pt.lat, pt.lon, part[0], part[-1], lim)
            except Exception as e:
                log.error("%s %s %s %s: %s", product, pt.id, band, part[0], e)
                failed = True
                continue
            sid = f"modis:{product}:{pt.id}:{band}"
            meta[sid] = {"scale": js.get("scale"), "unit": js.get("units")}
            for s in js.get("subset", []):
                rows.append((sid, s["calendar_date"], s["data"][0] if s["data"] else None))
    df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    if failed:  # save under a partial name so a re-run retries the full set
        save_frame(df, NAME, c.name + "_partial")
        return None
    if df.empty:
        mark_empty(NAME, c.name)
        return False
    save_frame(df, NAME, c.name)
    chunklib.remove_replaced(NAME, c.name, c.name + "_partial")      # the file of an earlier, failed try
    write_series_meta(NAME, [
        SeriesMeta(sid, domain=DOMAIN, station_id=pt.id, station_name=pt.name, lat=pt.lat, lon=pt.lon,
                   variable=sid.split(":")[-1], unit=m["unit"], time_source="feed",
                   aliases={"point_id": "station_id", "point_name": "station_name", "band": "variable"},
                   extra={"product": product, "raw_integer": True, "scale": m["scale"]})
        for sid, m in meta.items()])
    return True
