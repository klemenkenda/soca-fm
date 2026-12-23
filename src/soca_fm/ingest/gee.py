"""Google Earth Engine zonal statistics: MODIS, Sentinel-1 and Sentinel-5P.

Replaces two blocked routes: MODIS from ORNL DAAC (refuses bulk requests) and
Sentinel-1/5P from the CDSE Statistical API (free-tier processing units used up).
Earth Engine computes the statistics server-side; we download only the numbers.

Zones
  regions   the 12 NUTS3 statistical regions (polygons) → mean over the region
  towns     the 20 representative towns of geo.TOWNS → mean in a small buffer
            (MODIS only; buffer radius = 1.5 native pixels, so a pixel centre always falls inside)

Each image is reduced to ``mean`` and ``count`` (valid pixels) per zone. Values are
stored in physical units (scale factors applied); ``n_pixels`` is kept as an extra
column so cloud-/snow-masked composites can be weighted or filtered later
(quality is recorded, never used to drop rows).

Products (key → collection, bands)
  mod13q1   MODIS/061/MOD13Q1   NDVI, EVI                         16-day, 250 m
  mod11a1   MODIS/061/MOD11A1   LST_Day_1km, LST_Night_1km (°C)   daily, 1 km
  mcd15a3h  MODIS/061/MCD15A3H  Lai, Fpar                         4-day, 500 m
  mod16a2   MODIS/061/MOD16A2GF ET, PET (kg/m²/8 d)                8-day, 500 m
  mod17a2h  MODIS/061/MOD17A2H  Gpp (kgC/m²/8 d)                   8-day, 500 m
  mod10a1   MODIS/061/MOD10A1   NDSI_Snow_Cover (%)               daily, 500 m
  s1        COPERNICUS/S1_GRD   VV, VH (dB), IW mode, per orbit pass  ~6-12 days
  s5p_no2   COPERNICUS/S5P/OFFL/L3_NO2  tropospheric NO2 (mol/m²) daily
  s5p_co    COPERNICUS/S5P/OFFL/L3_CO   CO column (mol/m²)          daily
  s5p_o3    COPERNICUS/S5P/OFFL/L3_O3   O3 column (mol/m²)          daily
  s5p_so2   COPERNICUS/S5P/OFFL/L3_SO2  SO2 column (mol/m²)         daily
  s5p_hcho  COPERNICUS/S5P/OFFL/L3_HCHO HCHO column (mol/m²)        daily
  s5p_aer   COPERNICUS/S5P/OFFL/L3_AER_AI absorbing aerosol index   daily

Credentials: an Earth Engine login on the machine (``earthengine authenticate``,
stored in ~/.config/earthengine/credentials) and EE_PROJECT, a Google Cloud
project registered for Earth Engine (noncommercial use is free).
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import time

import pandas as pd

from . import recent
from .chunks import NEVER, Chunk, StopRun, run_chunks
from .common import chunk_dates, get_secret, note_request, parse_date, source_dir, write_series_meta
from .contract import Alias, Connector, Download, Opt, Options, Product
from .geo import SI_BBOX, TOWNS, nuts3_regions, region_geojson
from .meta import SeriesMeta

NAME = "gee"
DOMAIN = "earth_observation"
DESCRIPTION = "Google Earth Engine zonal stats: MODIS (NDVI, LST, LAI, ET, GPP, snow), Sentinel-1, Sentinel-5P"
AUTH = "Earth Engine login + EE_PROJECT"
PROVENANCE = dict(
    publisher="Google Earth Engine (processing platform); data: NASA LP DAAC and NSIDC (MODIS), ESA/Copernicus "
    "(Sentinel-1, Sentinel-5P)",
    landing="https://developers.google.com/earth-engine/datasets/catalog",
    endpoints=["https://earthengine-highvolume.googleapis.com"],
    licence="MODIS: NASA open data, no restrictions. Sentinel: Copernicus Sentinel data terms (free, full and "
    "open). Platform: Earth Engine terms of service (noncommercial project)",
    licence_short="NASA open data; Copernicus Sentinel terms",
    licence_url="https://earthengine.google.com/terms/",
    attribution="Contains modified Copernicus Sentinel data[ <years:s1,s2,s5p>] processed in Google Earth Engine. MODIS: "
    "NASA, each product with its DOI on the page Data and licences",
    products={
        "MODIS/061/MOD13Q1": "Didan, K. (2021). MODIS/Terra Vegetation Indices 16-Day L3 Global 250m SIN Grid V061. "
        "NASA EOSDIS LP DAAC. https://doi.org/10.5067/MODIS/MOD13Q1.061",
        "MODIS/061/MOD11A1": "Wan, Z., Hook, S., Hulley, G. (2021). MODIS/Terra Land Surface Temperature/Emissivity "
        "Daily L3 Global 1km SIN Grid V061. NASA EOSDIS LP DAAC. "
        "https://doi.org/10.5067/MODIS/MOD11A1.061",
        "MODIS/061/MCD15A3H": "Myneni, R., Knyazikhin, Y., Park, T. (2021). MODIS/Terra+Aqua Leaf Area Index/FPAR "
        "4-Day L4 Global 500m SIN Grid V061. NASA EOSDIS LP DAAC. "
        "https://doi.org/10.5067/MODIS/MCD15A3H.061",
        "MODIS/061/MOD16A2GF": "Running, S., Mu, Q., Zhao, M. et al. (2021). MODIS/Terra Net Evapotranspiration "
        "Gap-Filled 8-Day L4 Global 500m SIN Grid V061. NASA EOSDIS LP DAAC. "
        "https://doi.org/10.5067/MODIS/MOD16A2GF.061",
        "MODIS/061/MOD17A2H": "Running, S., Mu, Q., Zhao, M. (2021). MODIS/Terra Gross Primary Productivity 8-Day L4 "
        "Global 500m SIN Grid V061. NASA EOSDIS LP DAAC. "
        "https://doi.org/10.5067/MODIS/MOD17A2H.061",
        "MODIS/061/MOD10A1": "Hall, D. K., Riggs, G. A. (2021). MODIS/Terra Snow Cover Daily L3 Global 500m SIN "
        "Grid, Version 61. NASA NSIDC DAAC. https://doi.org/10.5067/MODIS/MOD10A1.061",
        "COPERNICUS/S1_GRD": "Contains modified Copernicus Sentinel-1 data; terms: https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice",
        "COPERNICUS/S5P/OFFL/L3_*": "Contains modified Copernicus Sentinel-5P data (NO2, CO, O3, SO2, HCHO, AER_AI); "
        "terms: https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice",
    },
    held={
        "MODIS/061/MOD13Q1": ["mod13q1_*"],
        "MODIS/061/MOD11A1": ["mod11a1_*"],
        "MODIS/061/MCD15A3H": ["mcd15a3h_*"],
        "MODIS/061/MOD16A2GF": ["mod16a2_*"],
        "MODIS/061/MOD17A2H": ["mod17a2h_*"],
        "MODIS/061/MOD10A1": ["mod10a1_*"],
        "COPERNICUS/S1_GRD": ["s1_*"],
        "COPERNICUS/S5P/OFFL/L3_*": ["s5p_*"],
    },
    citations=[
        "Gorelick, N. et al. (2017). Google Earth Engine: Planetary-scale geospatial analysis for everyone. "
        "Remote Sens. Environ. https://doi.org/10.1016/j.rse.2017.06.031"
    ],
    watch=["fetched under a noncommercial Earth Engine project (platform terms; the data is open)"],
    checked="2026-12-19",
)
log = logging.getLogger(__name__)

# key: (collection, {band: (scale, offset, unit)}, native scale m, zones, start, mask)
PRODUCTS: dict[str, tuple] = {
    "mod13q1": ("MODIS/061/MOD13Q1", {"NDVI": (1e-4, 0, "1"), "EVI": (1e-4, 0, "1")}, 250, "both", "2000-02-18", None),
    "mod11a1": (
        "MODIS/061/MOD11A1",
        {"LST_Day_1km": (0.02, -273.15, "°C"), "LST_Night_1km": (0.02, -273.15, "°C")},
        1000,
        "both",
        "2000-02-24",
        None,
    ),
    "mcd15a3h": (
        "MODIS/061/MCD15A3H",
        {"Lai": (0.1, 0, "m²/m²"), "Fpar": (0.01, 0, "1")},
        500,
        "both",
        "2002-07-04",
        None,
    ),
    "mod16a2": (
        "MODIS/061/MOD16A2GF",
        {"ET": (0.1, 0, "kg/m²/8d"), "PET": (0.1, 0, "kg/m²/8d")},
        500,
        "both",
        "2000-01-01",
        None,
    ),
    "mod17a2h": ("MODIS/061/MOD17A2H", {"Gpp": (1e-4, 0, "kgC/m²/8d")}, 500, "both", "2000-02-18", None),
    "mod10a1": ("MODIS/061/MOD10A1", {"NDSI_Snow_Cover": (1, 0, "%")}, 500, "both", "2000-02-24", None),
    "s1": ("COPERNICUS/S1_GRD", {"VV": (1, 0, "dB"), "VH": (1, 0, "dB")}, 100, "regions", "2014-10-03", "s1"),
    "s5p_no2": (
        "COPERNICUS/S5P/OFFL/L3_NO2",
        {"tropospheric_NO2_column_number_density": (1, 0, "mol/m²")},
        1113,
        "regions",
        "2018-06-28",
        None,
    ),
    "s5p_co": (
        "COPERNICUS/S5P/OFFL/L3_CO",
        {"CO_column_number_density": (1, 0, "mol/m²")},
        1113,
        "regions",
        "2018-06-28",
        None,
    ),
    "s5p_o3": (
        "COPERNICUS/S5P/OFFL/L3_O3",
        {"O3_column_number_density": (1, 0, "mol/m²")},
        1113,
        "regions",
        "2018-09-08",
        None,
    ),
    "s5p_so2": (
        "COPERNICUS/S5P/OFFL/L3_SO2",
        {"SO2_column_number_density": (1, 0, "mol/m²")},
        1113,
        "regions",
        "2018-12-05",
        None,
    ),
    "s5p_hcho": (
        "COPERNICUS/S5P/OFFL/L3_HCHO",
        {"tropospheric_HCHO_column_number_density": (1, 0, "mol/m²")},
        1113,
        "regions",
        "2018-12-05",
        None,
    ),
    "s5p_aer": (
        "COPERNICUS/S5P/OFFL/L3_AER_AI",
        {"absorbing_aerosol_index": (1, 0, "1")},
        1113,
        "regions",
        "2018-07-04",
        None,
    ),
}
SHORT = {
    "tropospheric_NO2_column_number_density": "NO2",
    "CO_column_number_density": "CO",
    "O3_column_number_density": "O3",
    "SO2_column_number_density": "SO2",
    "tropospheric_HCHO_column_number_density": "HCHO",
    "absorbing_aerosol_index": "AAI",
    "LST_Day_1km": "LST_day",
    "LST_Night_1km": "LST_night",
    "NDSI_Snow_Cover": "snow_cover",
}


def init_ee():
    import ee

    project = get_secret("EE_PROJECT")
    ee.Initialize(project=project, opt_url="https://earthengine-highvolume.googleapis.com")
    return ee


def zones(ee, kind: str, native_m: int):
    feats = []
    if kind in ("regions", "both"):
        for nid, r in nuts3_regions().items():
            feats.append(
                ee.Feature(
                    ee.Geometry(region_geojson(nid), geodesic=False),
                    {"zone": nid, "zone_type": "region", "zone_name": r["name"]},
                )
            )
    if kind in ("towns", "both"):
        for t in TOWNS:
            feats.append(
                ee.Feature(
                    ee.Geometry.Point([t.lon, t.lat]).buffer(1.5 * native_m),
                    {"zone": t.id, "zone_type": "town", "zone_name": t.name},
                )
            )
    return ee.FeatureCollection(feats)


def chunk_frame(ee, key: str, a: dt.date, b: dt.date, fc) -> pd.DataFrame:
    coll_id, bands, native_m, _, _, mask = PRODUCTS[key]
    coll = (
        ee.ImageCollection(coll_id)
        .filterDate(str(a), str(b + dt.timedelta(days=1)))
        .filterBounds(ee.Geometry.Rectangle(list(SI_BBOX)))
    )
    if mask == "s1":
        coll = (
            coll.filter(ee.Filter.eq("instrumentMode", "IW"))
            .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
            .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH"))
        )
    reducer = ee.Reducer.mean().combine(ee.Reducer.count(), sharedInputs=True)

    def per_image(img):
        img = img.select(list(bands))
        stats = img.reduceRegions(collection=fc, reducer=reducer, scale=native_m, tileScale=4)
        props = {"t": img.date().millis()}
        if mask == "s1":
            props["pass"] = img.get("orbitProperties_pass")
        return stats.map(lambda f: f.set(props).setGeometry(None))

    out = coll.map(per_image).flatten()
    df = ee.data.computeFeatures({"expression": out, "fileFormat": "PANDAS_DATAFRAME"})
    if df is None or df.empty:
        return pd.DataFrame()
    rows = []
    multi = len(bands) > 1
    for band, (scale, offset, _) in bands.items():
        mcol = f"{band}_mean" if multi else "mean"
        ccol = f"{band}_count" if multi else "count"
        if mcol not in df:
            continue
        sub = df[["zone", "t", mcol, ccol] + (["pass"] if "pass" in df else [])].dropna(subset=[mcol])
        if sub.empty:
            continue
        name = SHORT.get(band, band)
        suffix = sub["pass"].str[:3].str.lower().radd(":") if "pass" in sub else ""
        rows.append(
            pd.DataFrame(
                {
                    "series_id": f"gee:{key}:{name}" + suffix + ":" + sub["zone"],
                    "timestamp": pd.to_datetime(sub["t"], unit="ms", utc=True),
                    "value": sub[mcol].astype(float) * scale + offset,
                    "n_pixels": sub[ccol].astype(float),
                }
            )
        )
    if not rows:
        return pd.DataFrame()
    df = pd.concat(rows, ignore_index=True)
    # several scenes/tiles per day and zone (S1, S5P orbits): pixel-weighted daily mean
    df["day"] = df["timestamp"].dt.floor("D")
    df["w"] = df["value"] * df["n_pixels"]
    g = df.groupby(["series_id", "day"], as_index=False).agg(
        w=("w", "sum"), n_pixels=("n_pixels", "sum"), timestamp=("timestamp", "min")
    )
    g = g[g["n_pixels"] > 0]
    g["value"] = g["w"] / g["n_pixels"]
    return g[["series_id", "timestamp", "value", "n_pixels"]]


def series_meta(key: str) -> list[SeriesMeta]:
    coll_id, bands, native_m, kind, _, mask = PRODUCTS[key]
    zs = []
    if kind in ("regions", "both"):
        zs += [(nid, "region", r["name"]) for nid, r in nuts3_regions().items()]
    if kind in ("towns", "both"):
        zs += [(t.id, "town", t.name) for t in TOWNS]
    passes = [":asc", ":des"] if mask == "s1" else [""]
    out = []
    for band, (_, _, unit) in bands.items():
        for p in passes:
            for zid, ztype, zname in zs:
                sid = f"gee:{key}:{SHORT.get(band, band)}{p}:{zid}"
                out.append(
                    SeriesMeta(
                        sid,
                        domain=DOMAIN,
                        station_id=zid,
                        station_name=zname,
                        variable=band,
                        unit=unit,
                        time_source="feed",
                        aliases={"zone": "station_id", "zone_name": "station_name", "band": "variable"},
                        extra={
                            "product": key,
                            "collection": coll_id,
                            "zone_type": ztype,
                            "scale_m": native_m,
                            "region": zid if ztype == "region" else "SI",
                            "covariate_type": "past",
                        },
                    )
                )
    return out


def meta_for(key: str) -> list[dict]:
    return [m.record() for m in series_meta(key)]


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
            every=dt.timedelta(days=7),
            job="gee_recent",
            args="recent",
            title="Earth Engine: new days of MODIS, Sentinel-1 and Sentinel-5P",
            at="Fri 03:10",
            timeout=dt.timedelta(hours=6),
            late=dt.timedelta(days=9),
            chunked=False,
        ),
    ],
    default=("zonal",),
    options=[Opt("--chunk-days", type=int, default=31, help="days per Earth Engine request")],
    aliases=[Alias("--products", to="only")],  # the Earth Engine products: mod13q1, s1, s5p_no2, ...,
    # the commands of the scheduler's download queue
    downloads=[
        Download("--products mod13q1,mod11a1,mcd15a3h,mod16a2,mod17a2h,mod10a1", queue="credentials:gee_modis"),
        Download("--products s5p_no2,s5p_co,s1,s5p_o3,s5p_aer,s5p_so2,s5p_hcho", queue="credentials:gee_sentinel"),
    ],
)
REFRESH_OPEN = dt.timedelta(hours=20)  # an open chunk is asked again once a day at most, and only by ``recent``
# Days without a newer value before the job reports it. MOD16A2GF comes once a year, after its end.
QUIET = {k: 21 for k in PRODUCTS} | {"mcd15a3h": 28, "mod17a2h": 28, "s1": 28, "mod13q1": 45, "mod16a2": 430}
OPEN_DAYS = 10  # the last days of the plan may still change (composites not out yet)
ATTEMPTS = 5


class GaveUp(StopRun):
    """Earth Engine still refused after the last try: the run ends here."""


class QuotaUsedUp(StopRun):
    """The compute of the month is used up: nothing is asked before the next month (D-188)."""


# "Too many concurrent aggregations" and requests per second or minute pass by themselves; the month does not
_QUOTA = re.compile(r"quota|EECU|compute (time|units?)", re.I)
_PASSING = re.compile(r"concurren|too many requests|\brate\b|per[- ](second|minute)|/min", re.I)


def is_quota(e: BaseException) -> bool:
    return bool(_QUOTA.search(str(e))) and not _PASSING.search(str(e))


def quota_wait(today: dt.date | None = None) -> str | None:
    """Why Earth Engine is not asked now, for ``gee`` and ``eo_sites`` alike; None if it may be."""
    state = recent.read_state(NAME, "quota")
    if (today or dt.date.today()).isoformat() < state.get("until", ""):
        return f"the quota of Earth Engine is used up, nothing is asked before {state['until']} ({state.get('why')})"
    return None


def quota_used_up(why: str, today: dt.date | None = None) -> None:
    """The quota is renewed on the 1st at midnight Pacific time: from the 2nd on it is there for us."""
    d = today or dt.date.today()
    first = dt.date(d.year + d.month // 12, d.month % 12 + 1, 2)
    recent.save_state(NAME, "quota", {"until": first.isoformat(), "why": why, "day": d.isoformat()})


def init_ee_lazily(state: dict):
    if "ee" not in state:
        state["ee"] = init_ee()
    return state["ee"]


def with_retries(name: str, call):
    """``call()`` up to ``ATTEMPTS`` times; Earth Engine throttles ("Too many concurrent aggregations",
    429), so the wait grows (30 s, 60 s, ...). Raises ``GaveUp`` after the last try."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return call()
        except Exception as e:  # EE raises many kinds of errors for throttling
            if is_quota(e):
                quota_used_up(str(e)[:200])
                log.warning("[%s] %s: %s", NAME, name, quota_wait())
                raise QuotaUsedUp(f"{name}: {str(e)[:200]}") from e
            log.warning("[%s] %s attempt %d: %s", NAME, name, attempt, str(e)[:200])
            if attempt == ATTEMPTS:
                raise GaveUp(f"{name}: {type(e).__name__}: {str(e)[:200]}") from e
            time.sleep(30 * attempt)


def merged(c: Chunk, have: pd.DataFrame | None, new: pd.DataFrame, first: dt.date):
    """What came, with what we had before it. The whole answer of a closed part is final."""
    if new.empty and (have is None or not c.open):
        return new
    return recent.joined(have, new if len(new) else None, first, careful=c.open)


def finish(written: list[str], gave_up: list[str]) -> list[str]:
    """The run stopped at a chunk Earth Engine refused: say so (a failed run), as an exception did before."""
    if gave_up:
        raise RuntimeError(f"[{NAME}] stopped: {gave_up[0]} ({len(written)} chunk(s) written before)")
    return written


def plan(product: str, opts: Options) -> list[Chunk]:
    """Windows of ``--chunk-days`` days per product. A window that is still running (it ends where the
    plan ends) is named by its start alone, ``<key>_<first>``, and gets ``<key>_<first>_<last>`` when
    it is full. The last days (``OPEN_DAYS``) may still change: those chunks are fetched again every run."""
    end, days = opts.end_or_yesterday(), opts.get("chunk_days", 31)
    out = []
    for key in opts.items(PRODUCTS):
        if key not in PRODUCTS:
            raise SystemExit(f"gee: unknown product {key!r} (known: {', '.join(PRODUCTS)})")
        p_start = parse_date(PRODUCTS[key][4])
        start = max(opts.start or p_start, p_start)
        for a, b in chunk_dates(start, end, days):
            # names a window of this length has while it is running: its start, or its start and the
            # last day of a run that ended short of its full length
            def ran(n):
                return tuple(f"{key}_{a:%Y%m%d}_{a + dt.timedelta(days=i):%Y%m%d}" for i in range(n))

            if (b - a).days + 1 < days:  # still running: the end moves with every run
                out.append(Chunk(f"{key}_{a:%Y%m%d}", a, b, True, key, supersedes=ran((b - a).days + 1)))
            else:
                out.append(
                    Chunk(
                        f"{key}_{a:%Y%m%d}_{b:%Y%m%d}",
                        a,
                        b,
                        b >= end - dt.timedelta(days=OPEN_DAYS),
                        key,
                        supersedes=(f"{key}_{a:%Y%m%d}",) + ran(days - 1),
                    )
                )
    return out


def run(product: str, opts: Options) -> list[str]:
    if product != "recent":
        return _run(plan(product, opts), opts, NEVER)
    chunks = [c for c in plan(product, opts) if c.open]
    items = opts.items(PRODUCTS)
    return recent.watched(
        NAME,
        "gee_recent",
        opts,
        lambda: _run(chunks, opts, REFRESH_OPEN),
        latest=lambda: {k: newest_of(NAME, k) for k in items},
        quiet={k: QUIET[k] for k in items},
        again=7,
    )


def newest_of(source: str, key: str) -> pd.Timestamp | None:
    """The newest value of a product: in the last files by name, which begins with their first day."""
    files = sorted(p.name.split(".")[0] for p in source_dir(source).glob(f"{key}_[12]*") if p.is_file())
    return recent.newest(source, files[-3:])


def _run(chunks: list[Chunk], opts: Options, refresh: dt.timedelta) -> list[str]:
    if not opts.dry_run:
        if not opts.force and (why := quota_wait(opts.today)):
            log.warning("[%s] %s", NAME, why)
            return []
        for key in opts.items(PRODUCTS):
            write_series_meta(NAME, series_meta(key))
    state: dict = {}
    zone_fc: dict = {}
    gave_up: list[str] = []

    def fetch_one(c: Chunk):
        ee = init_ee_lazily(state)
        coll_id, bands, native_m, kind, _, _ = PRODUCTS[c.item]
        have = recent.held(NAME, c, opts)
        first = recent.since(c, have, OPEN_DAYS)
        if c.item not in zone_fc:
            zone_fc[c.item] = zones(ee, kind, native_m)
        note_request(
            {
                "api": "earthengine",
                "url": "https://earthengine-highvolume.googleapis.com",
                "collection": coll_id,
                "bands": list(bands),
                "start": str(first),
                "end": str(c.end),
                "zones": kind,
                "scale_m": native_m,
            }
        )
        try:
            new = with_retries(c.name, lambda: chunk_frame(ee, c.item, first, c.end, zone_fc[c.item]))
        except GaveUp as e:
            gave_up.append(str(e))
            log.error("[%s] %s", NAME, e)
            raise
        return merged(c, have, new, first)

    written = run_chunks(
        NAME, chunks, fetch_one, opts, refresh_open_after=refresh, recheck_empty_after=REFRESH_OPEN
    )
    return finish(written, gave_up)
