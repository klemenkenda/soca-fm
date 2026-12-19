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
import time

import pandas as pd

from .common import (RateLimiter, already_done, get_session, save_frame, write_series_meta)
from .geo import resolve_points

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
log = logging.getLogger(__name__)


def _get(sess, url, params):
    """ORNL returns 503 (and sometimes a spurious 400) when overloaded: back off generously."""
    for attempt in range(6):
        r = sess.get(url, params=params, headers={"Accept": "application/json"}, timeout=180)
        if r.status_code not in (400, 429, 500, 502, 503, 504) or (r.status_code == 400 and attempt >= 2):
            break
        time.sleep(30 * (attempt + 1))
    r.raise_for_status()
    return r


def dates(sess, product: str, lat: float, lon: float) -> list[str]:
    r = _get(sess, f"{API}/{product}/dates", {"latitude": lat, "longitude": lon})
    return [d["modis_date"] for d in r.json()["dates"]]


def subset(sess, product, band, lat, lon, d0, d1) -> dict:
    r = _get(sess, f"{API}/{product}/subset", {
        "latitude": lat, "longitude": lon, "band": band, "startDate": d0, "endDate": d1,
        "kmAboveBelow": 0, "kmLeftRight": 0})
    return r.json()


def add_arguments(p):
    p.add_argument("--products", default=",".join(DEFAULT))
    p.add_argument("--points", default="towns,regions")
    p.add_argument("--from-year", type=int, default=2000)
    p.add_argument("--workers", type=int, default=3, help="ORNL allows max 10 concurrent requests per host")
    p.add_argument("--force", action="store_true")


def run(args):
    from concurrent.futures import ThreadPoolExecutor

    lim = RateLimiter(0.5)
    jobs = [(pt, product) for pt in resolve_points(args.points) for product in args.products.split(",")]
    with ThreadPoolExecutor(max_workers=args.workers) as ex:  # ORNL is slow (~5 s/request), not strict
        for f in [ex.submit(_one, pt, product, args, lim) for pt, product in jobs]:
            f.result()


def _one(pt, product, args, lim):
    sess = get_session()
    if True:
        if True:
            name = f"{product}_{pt.id}"
            if already_done(NAME, name) and not args.force:
                return
            try:
                with lim:
                    all_dates = [d for d in dates(sess, product, pt.lat, pt.lon)
                                 if int(d[1:5]) >= args.from_year]
            except Exception as e:
                log.error("%s %s: dates failed (%s) — skipping, re-run to resume", product, pt.id, e)
                return
            rows, meta, failed = [], {}, False
            for band in DEFAULT.get(product, []):
                for i in range(0, len(all_dates), 10):
                    chunk = all_dates[i:i + 10]
                    try:
                        with lim:
                            js = subset(sess, product, band, pt.lat, pt.lon, chunk[0], chunk[-1])
                    except Exception as e:
                        log.error("%s %s %s %s: %s", product, pt.id, band, chunk[0], e)
                        failed = True
                        continue
                    sid = f"modis:{product}:{pt.id}:{band}"
                    meta[sid] = {"scale": js.get("scale"), "unit": js.get("units")}
                    for s in js.get("subset", []):
                        rows.append((sid, s["calendar_date"], s["data"][0] if s["data"] else None))
            df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
            if failed:  # save under a partial name so a re-run retries the full set
                save_frame(df, NAME, name + "_partial")
                return
            save_frame(df, NAME, name)
            write_series_meta(NAME, [
                {"series_id": sid, "domain": DOMAIN, "product": product, "point_id": pt.id,
                 "point_name": pt.name, "lat": pt.lat, "lon": pt.lon, "band": sid.split(":")[-1],
                 "raw_integer": True, **m} for sid, m in meta.items()])
