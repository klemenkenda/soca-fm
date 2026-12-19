"""Copernicus Data Space Ecosystem — Sentinel Hub Statistical API (zonal time series).

Per-region (12 NUTS3 statistical regions, or the whole country) aggregated
time series of Sentinel products:
  s2_ndvi   Sentinel-2 L2A NDVI, cloud/shadow-masked via SCL, P10D (2017→)
  s1_vv     Sentinel-1 GRD VV/VH backscatter (dB), P6D (2015→)
  s5p_no2   Sentinel-5P tropospheric NO2 column, P1D (2018→)
  s5p_co    Sentinel-5P CO column, P1D

Auth: OAuth client credentials (create an OAuth client in the CDSE Sentinel Hub
dashboard, https://shapps.dataspace.copernicus.eu/dashboard) → CDSE_CLIENT_ID,
CDSE_CLIENT_SECRET. Free tier ≈ 10k processing units & requests / month,
so resolution is kept coarse (S2 at 60 m, S5P at 5.5 km).
For 212 municipalities use openEO aggregate_spatial batch jobs instead.
"""
from __future__ import annotations

import datetime as dt
import logging

import pandas as pd

from .common import (RateLimiter, already_done, get_secret, get_session, parse_date,
                     save_frame, write_series_meta, yesterday)
from .geo import country_geojson, nuts3_regions, region_geojson

NAME = "cdse_stats"
DOMAIN = "satellite"
DESCRIPTION = "CDSE Sentinel Hub Statistical API: S2 NDVI, S1 backscatter, S5P NO2/CO per statistical region"
AUTH = "CDSE_CLIENT_ID / CDSE_CLIENT_SECRET (OAuth client)"
PROVENANCE = dict(
    publisher="Copernicus Data Space Ecosystem (European Commission / ESA), Sentinel Hub Statistical API",
    landing="https://dataspace.copernicus.eu/",
    endpoints=["https://sh.dataspace.copernicus.eu/api/v1/statistics",
               "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"],
    licence="Copernicus Sentinel data terms (free, full and open); CDSE terms and conditions",
    licence_short="Copernicus Sentinel terms",
    licence_url="https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice",
    attribution="Contains modified Copernicus Sentinel data [year], processed with the CDSE Sentinel Hub "
                "Statistical API",
    notes="CDSE terms: https://dataspace.copernicus.eu/terms-and-conditions",
    checked="2026-12-19",
)

TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
STATS_URL = "https://sh.dataspace.copernicus.eu/api/v1/statistics"

NDVI = """//VERSION=3
function setup(){return {input:[{bands:["B04","B08","SCL","dataMask"]}],
 output:[{id:"ndvi",bands:1,sampleType:"FLOAT32"},{id:"dataMask",bands:1}]};}
function evaluatePixel(s){const bad=[0,1,3,8,9,10,11].includes(s.SCL);
 return {ndvi:[(s.B08-s.B04)/(s.B08+s.B04)],dataMask:[s.dataMask&&!bad?1:0]};}"""
S1 = """//VERSION=3
function setup(){return {input:[{bands:["VV","VH","dataMask"]}],
 output:[{id:"vv",bands:1,sampleType:"FLOAT32"},{id:"vh",bands:1,sampleType:"FLOAT32"},{id:"dataMask",bands:1}]};}
function evaluatePixel(s){return {vv:[10*Math.log10(s.VV)],vh:[10*Math.log10(s.VH)],dataMask:[s.dataMask]};}"""


def s5p(band):
    return f"""//VERSION=3
function setup(){{return {{input:[{{bands:["{band}","dataMask"]}}],
 output:[{{id:"{band.lower()}",bands:1,sampleType:"FLOAT32"}},{{id:"dataMask",bands:1}}]}};}}
function evaluatePixel(s){{return {{{band.lower()}:[s.{band}],dataMask:[s.dataMask]}};}}"""


# product -> (collection type, evalscript, interval, resolution in degrees, start)
PRODUCTS = {
    "s2_ndvi": ("sentinel-2-l2a", NDVI, "P10D", 0.00054, "2017-04-01", {"maxCloudCoverage": 80}),
    "s1_vv": ("sentinel-1-grd", S1, "P6D", 0.00054, "2015-01-01",
              {"acquisitionMode": "IW", "polarization": "DV"}),
    "s5p_no2": ("sentinel-5p-l2", s5p("NO2"), "P1D", 0.05, "2018-05-01", {}),
    "s5p_co": ("sentinel-5p-l2", s5p("CO"), "P1D", 0.05, "2018-05-01", {}),
}
log = logging.getLogger(__name__)


def token(sess) -> str:
    r = sess.post(TOKEN_URL, data={"grant_type": "client_credentials",
                                   "client_id": get_secret("CDSE_CLIENT_ID"),
                                   "client_secret": get_secret("CDSE_CLIENT_SECRET")}, timeout=60)
    r.raise_for_status()
    return r.json()["access_token"]


def body(product: str, geometry: dict, a: dt.date, b: dt.date) -> dict:
    coll, script, interval, res, _, flt = PRODUCTS[product]
    return {
        "input": {"bounds": {"geometry": geometry,
                             "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}},
                  "data": [{"type": coll, "dataFilter": flt}]},
        "aggregation": {"timeRange": {"from": f"{a}T00:00:00Z", "to": f"{b}T23:59:59Z"},
                        "aggregationInterval": {"of": interval}, "resx": res, "resy": res,
                        "evalscript": script},
        "calculations": {"default": {"statistics": {"default": {"percentiles": {"k": [10, 50, 90]}}}}},
    }


def parse(js: dict, product: str, region: str) -> pd.DataFrame:
    rows = []
    for item in js.get("data", []):
        ts = item["interval"]["from"]
        for out_id, out in item.get("outputs", {}).items():
            st = out["bands"]["B0"]["stats"]
            for k in ("mean", "stDev", "sampleCount", "noDataCount"):
                rows.append((f"cdse:{product}:{region}:{out_id}:{k}", ts, st.get(k)))
            for p, v in st.get("percentiles", {}).items():
                rows.append((f"cdse:{product}:{region}:{out_id}:p{float(p):g}", ts, v))
    return pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])


def add_arguments(p):
    p.add_argument("--products", default=",".join(PRODUCTS))
    p.add_argument("--regions", default="nuts3", help="nuts3 | SI | comma list of NUTS3 ids")
    p.add_argument("--start", default=None)
    p.add_argument("--end", default=None)
    p.add_argument("--force", action="store_true")


def run(args):
    sess, lim = get_session(), RateLimiter(0.5)
    tok, tok_t = token(sess), dt.datetime.now()
    regs = (list(nuts3_regions()) if args.regions == "nuts3" else args.regions.split(","))
    end = parse_date(args.end, yesterday())
    for product in args.products.split(","):
        start = parse_date(args.start or PRODUCTS[product][4])
        for reg in regs:
            geom = country_geojson() if reg == "SI" else region_geojson(reg)
            for y in range(start.year, end.year + 1):
                name = f"{product}_{reg}_{y}"
                if already_done(NAME, name) and not args.force:
                    continue
                if (dt.datetime.now() - tok_t).total_seconds() > 480:   # CDSE tokens live 10 min
                    tok, tok_t = token(sess), dt.datetime.now()
                a, b = max(start, dt.date(y, 1, 1)), min(end, dt.date(y, 12, 31))
                for attempt in range(2):
                    with lim:
                        r = sess.post(STATS_URL, json=body(product, geom, a, b),
                                      headers={"Authorization": f"Bearer {tok}"}, timeout=600)
                    if r.status_code != 401 or attempt:
                        break
                    tok, tok_t = token(sess), dt.datetime.now()   # expired mid-request: renew, retry once
                if r.status_code >= 400:
                    log.error("%s %s %s: %s", product, reg, y, r.text[:300])
                    continue
                df = parse(r.json(), product, reg)
                save_frame(df, NAME, name)
                if not df.empty:
                    write_series_meta(NAME, [
                        {"series_id": sid, "domain": DOMAIN, "product": product, "region": reg,
                         "region_name": nuts3_regions().get(reg, {}).get("name", "Slovenia"),
                         "statistic": sid.split(":")[-1], "freq": PRODUCTS[product][2]}
                        for sid in df["series_id"].unique()])


def progress(args) -> tuple[int, int]:
    """(chunks done, chunks planned) for a run with these arguments — read by the dashboard.
    Mirrors the chunk naming of run(); touches only the local archive."""
    from .common import already_done as _done
    regs = (list(nuts3_regions()) if args.regions == "nuts3" else args.regions.split(","))
    end = parse_date(args.end, yesterday())
    names = []
    for product in args.products.split(","):
        start = parse_date(args.start or PRODUCTS[product][4])
        names += [f"{product}_{reg}_{y}" for reg in regs for y in range(start.year, end.year + 1)]
    return sum(_done(NAME, n) for n in names), len(names)
