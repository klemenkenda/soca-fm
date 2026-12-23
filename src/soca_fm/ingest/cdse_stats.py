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

import dataclasses
import datetime as dt
import logging
import re
import time

import pandas as pd

from . import recent
from .chunks import Chunk, StopRun, plan_years, run_chunks
from .common import RateLimiter, get_secret, get_session, parse_date, write_series_meta
from .contract import Alias, Connector, Download, Opt, Options, Product
from .geo import country_geojson, nuts3_regions, region_geojson
from .meta import SeriesMeta
from .meta import period as meta_period

NAME = "cdse_stats"
DOMAIN = "satellite"
DESCRIPTION = "CDSE Sentinel Hub Statistical API: S2 NDVI, S1 backscatter, S5P NO2/CO per statistical region"
AUTH = "CDSE_CLIENT_ID / CDSE_CLIENT_SECRET (OAuth client)"
PROVENANCE = dict(
    publisher="Copernicus Data Space Ecosystem (European Commission / ESA), Sentinel Hub Statistical API",
    landing="https://dataspace.copernicus.eu/",
    endpoints=[
        "https://sh.dataspace.copernicus.eu/api/v1/statistics",
        "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token",
    ],
    licence="Copernicus Sentinel data terms (free, full and open); CDSE terms and conditions",
    licence_short="Copernicus Sentinel terms",
    licence_url="https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice",
    attribution="Contains modified Copernicus Sentinel data[ <years>], processed with the CDSE Sentinel Hub "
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
    "s1_vv": ("sentinel-1-grd", S1, "P6D", 0.00054, "2015-01-01", {"acquisitionMode": "IW", "polarization": "DV"}),
    "s5p_no2": ("sentinel-5p-l2", s5p("NO2"), "P1D", 0.05, "2018-05-01", {}),
    "s5p_co": ("sentinel-5p-l2", s5p("CO"), "P1D", 0.05, "2018-05-01", {}),
}
BACK = 30  # days before our newest that are asked for again
QUIET = 62  # days without a newer value before the job reports it: two runs that brought nothing
_USED_UP = re.compile(r"insufficient.{0,3}processing.{0,3}units|quota.{0,40}(exceeded|exhausted)", re.I)
log = logging.getLogger(__name__)


def token(sess) -> str:
    r = sess.post(
        TOKEN_URL,
        data={
            "grant_type": "client_credentials",
            "client_id": get_secret("CDSE_CLIENT_ID"),
            "client_secret": get_secret("CDSE_CLIENT_SECRET"),
        },
        timeout=60,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def body(product: str, geometry: dict, a: dt.date, b: dt.date) -> dict:
    coll, script, interval, res, _, flt = PRODUCTS[product]
    return {
        "input": {
            "bounds": {"geometry": geometry, "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}},
            "data": [{"type": coll, "dataFilter": flt}],
        },
        "aggregation": {
            "timeRange": {"from": f"{a}T00:00:00Z", "to": f"{b}T23:59:59Z"},
            "aggregationInterval": {"of": interval},
            "resx": res,
            "resy": res,
            "evalscript": script,
        },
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


# The 12 NUTS3 statistical regions of Slovenia (NUTS 2021): the plan must not need the network.
NUTS3_IDS = ("SI031", "SI032", "SI033", "SI034", "SI035", "SI036", "SI037", "SI038", "SI041", "SI042", "SI043", "SI044")
# The chunk of the running year is fetched once and not asked again (as before this was a contract:
# the free tier is about 10k processing units a month); a year of days is long enough to mean "never".
REFRESH_OPEN = dt.timedelta(days=3650)
SETTLE = dt.timedelta(days=10)  # the last interval of a year is over, and its scenes are processed

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product("zonal", mode="backfill"),
        Product(
            "recent",
            mode="periodic",
            every=dt.timedelta(days=30),
            job="cdse_stats_recent",
            args="recent",
            title="Sentinel-2 vegetation index of the regions: new days",
            at="9 13:00",
            timeout=dt.timedelta(hours=2),
            late=dt.timedelta(days=35),
            chunked=False,
        ),
    ],
    default=("zonal",),
    options=[Opt("--regions", default="nuts3", help="nuts3 | SI | comma list of NUTS3 ids")],
    aliases=[Alias("--products", to="only")],  # the Sentinel products: s2_ndvi, s1_vv, s5p_no2, s5p_co,
    # the commands of the scheduler's download queue: NDVI only. Sentinel-1 and 5P come from Earth Engine
    # (gee, D-019); here they would use up the free processing units and never finish.
    downloads=[
        Download("--products s2_ndvi", queue="credentials:cdse"),
    ],
)


def _regions(opts: Options) -> list[str]:
    return list(NUTS3_IDS) if opts.regions == "nuts3" else opts.regions.split(",")


def plan(product: str, opts: Options) -> list[Chunk]:
    """One chunk per Sentinel product, region and year: ``<product>_<region>_<year>``."""
    end = opts.end_or_yesterday()
    out = []
    for prod in opts.items(PRODUCTS):
        if prod not in PRODUCTS:
            raise SystemExit(f"cdse_stats: unknown product {prod!r} (known: {', '.join(PRODUCTS)})")
        start = opts.start or parse_date(PRODUCTS[prod][4])
        for reg in _regions(opts):
            out += plan_years(
                start,
                end,
                today=opts.today,
                item=(prod, reg),
                settle=SETTLE,
                name=lambda a, b, is_open, p=prod, r=reg: f"{p}_{r}_{a.year}",
            )
    return out


def aligned(product: str, start: dt.date, day: dt.date) -> dt.date:
    """The provider counts its intervals from the first day asked for: the days before ``day`` that keep them."""
    step = pd.Timedelta(pd.tseries.frequencies.to_offset(PRODUCTS[product][2].strip("P"))).days
    return start + dt.timedelta(days=(day - start).days // step * step)


def run(product: str, opts: Options) -> list[str]:
    if product != "recent":
        return _run(plan(product, opts), opts, REFRESH_OPEN)
    opts = dataclasses.replace(opts, only=opts.only or ("s2_ndvi",))  # the one the download queue fetches
    chunks = [c for c in plan(product, opts) if c.open]
    failed: list[str] = []
    return recent.watched(
        NAME,
        "cdse_stats_recent",
        opts,
        lambda: _run(chunks, opts, recent.MONTHLY, failed),
        latest=lambda: {"s2_ndvi": recent.newest(NAME, [c.name for c in chunks])},
        quiet={"s2_ndvi": QUIET},
        again=28,
    )


def _run(chunks: list[Chunk], opts: Options, refresh: dt.timedelta, failed: list[str] | None = None) -> list[str]:
    if not opts.dry_run and not opts.force and (why := recent.quota_wait(NAME, "CDSE", opts.today)):
        log.warning("[%s] %s", NAME, why)
        return []
    sess, lim = get_session(), RateLimiter(0.5)
    auth: dict = {}

    def bearer(renew: bool = False) -> str:
        if renew or "tok" not in auth or time.monotonic() - auth["at"] > 480:  # CDSE tokens live 10 min
            auth["tok"], auth["at"] = token(sess), time.monotonic()
        return auth["tok"]

    def fetch_one(c: Chunk):
        prod, reg = c.item
        have = recent.held(NAME, c, opts) if failed is not None else None
        first = c.start if have is None else aligned(prod, c.start, recent.since(c, have, BACK))
        geom = country_geojson() if reg == "SI" else region_geojson(reg)
        tok = bearer()
        for attempt in range(2):
            with lim:
                r = sess.post(
                    STATS_URL,
                    json=body(prod, geom, first, c.end),
                    headers={"Authorization": f"Bearer {tok}"},
                    timeout=600,
                )
            if r.status_code != 401 or attempt:
                break
            tok = bearer(renew=True)  # expired mid-request: renew, retry once
        if r.status_code >= 400 and _USED_UP.search(r.text):
            recent.used_up(NAME, r.text[:200], opts.today)
            log.warning("[%s] %s", NAME, recent.quota_wait(NAME, "CDSE", opts.today))
            raise StopRun("quota used up")
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
        return recent.joined(have, parse(r.json(), prod, reg), first)

    def after(c: Chunk, df):
        prod, reg = c.item
        name = nuts3_regions().get(reg, {}).get("name", "Slovenia")
        write_series_meta(
            NAME,
            [
                SeriesMeta(
                    sid,
                    domain=DOMAIN,
                    station_id=reg,
                    station_name=name,
                    variable=sid.split(":")[-2],
                    period=meta_period(PRODUCTS[prod][2]),
                    statistic=sid.split(":")[-1],
                    time_label="period_start",
                    time_source="feed",
                    aliases={"region": "station_id", "region_name": "station_name"},
                    extra={"product": prod, "freq": PRODUCTS[prod][2]},
                )
                for sid in df["series_id"].unique()
            ],
        )

    if failed is None:
        return run_chunks(NAME, chunks, fetch_one, opts, refresh_open_after=refresh, after=after)
    fetch = recent.counted(fetch_one, failed)
    return recent.all_came(failed, run_chunks(NAME, chunks, fetch, opts, refresh_open_after=refresh, after=after))
