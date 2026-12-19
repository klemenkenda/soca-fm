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
import time

import pandas as pd

from .common import (already_done, chunk_dates, get_secret, mark_empty, note_request, parse_date, save_frame,
                     write_series_meta, yesterday)
from .geo import SI_BBOX, TOWNS, nuts3_regions, region_geojson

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
    attribution="Contains modified Copernicus Sentinel data [year] processed in Google Earth Engine. MODIS: cite "
                "the product DOIs below.",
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
    citations=["Gorelick, N. et al. (2017). Google Earth Engine: Planetary-scale geospatial analysis for everyone. "
               "Remote Sens. Environ. https://doi.org/10.1016/j.rse.2017.06.031"],
    watch=["fetched under a noncommercial Earth Engine project (platform terms; the data is open)"],
    checked="2026-12-19",
)
log = logging.getLogger(__name__)

# key: (collection, {band: (scale, offset, unit)}, native scale m, zones, start, mask)
PRODUCTS: dict[str, tuple] = {
    "mod13q1": ("MODIS/061/MOD13Q1", {"NDVI": (1e-4, 0, "1"), "EVI": (1e-4, 0, "1")}, 250, "both", "2000-02-18", None),
    "mod11a1": ("MODIS/061/MOD11A1", {"LST_Day_1km": (0.02, -273.15, "°C"), "LST_Night_1km": (0.02, -273.15, "°C")},
                1000, "both", "2000-02-24", None),
    "mcd15a3h": ("MODIS/061/MCD15A3H", {"Lai": (0.1, 0, "m²/m²"), "Fpar": (0.01, 0, "1")}, 500, "both", "2002-07-04", None),
    "mod16a2": ("MODIS/061/MOD16A2GF", {"ET": (0.1, 0, "kg/m²/8d"), "PET": (0.1, 0, "kg/m²/8d")}, 500, "both",
                "2000-01-01", None),
    "mod17a2h": ("MODIS/061/MOD17A2H", {"Gpp": (1e-4, 0, "kgC/m²/8d")}, 500, "both", "2000-02-18", None),
    "mod10a1": ("MODIS/061/MOD10A1", {"NDSI_Snow_Cover": (1, 0, "%")}, 500, "both", "2000-02-24", None),
    "s1": ("COPERNICUS/S1_GRD", {"VV": (1, 0, "dB"), "VH": (1, 0, "dB")}, 100, "regions", "2014-10-03", "s1"),
    "s5p_no2": ("COPERNICUS/S5P/OFFL/L3_NO2", {"tropospheric_NO2_column_number_density": (1, 0, "mol/m²")},
                1113, "regions", "2018-06-28", None),
    "s5p_co": ("COPERNICUS/S5P/OFFL/L3_CO", {"CO_column_number_density": (1, 0, "mol/m²")}, 1113, "regions",
               "2018-06-28", None),
    "s5p_o3": ("COPERNICUS/S5P/OFFL/L3_O3", {"O3_column_number_density": (1, 0, "mol/m²")}, 1113, "regions",
               "2018-09-08", None),
    "s5p_so2": ("COPERNICUS/S5P/OFFL/L3_SO2", {"SO2_column_number_density": (1, 0, "mol/m²")}, 1113, "regions",
                "2018-12-05", None),
    "s5p_hcho": ("COPERNICUS/S5P/OFFL/L3_HCHO", {"tropospheric_HCHO_column_number_density": (1, 0, "mol/m²")},
                 1113, "regions", "2018-12-05", None),
    "s5p_aer": ("COPERNICUS/S5P/OFFL/L3_AER_AI", {"absorbing_aerosol_index": (1, 0, "1")}, 1113, "regions",
                "2018-07-04", None),
}
SHORT = {"tropospheric_NO2_column_number_density": "NO2", "CO_column_number_density": "CO",
         "O3_column_number_density": "O3", "SO2_column_number_density": "SO2",
         "tropospheric_HCHO_column_number_density": "HCHO", "absorbing_aerosol_index": "AAI",
         "LST_Day_1km": "LST_day", "LST_Night_1km": "LST_night", "NDSI_Snow_Cover": "snow_cover"}


def init_ee():
    import ee
    project = get_secret("EE_PROJECT")
    ee.Initialize(project=project, opt_url="https://earthengine-highvolume.googleapis.com")
    return ee


def zones(ee, kind: str, native_m: int):
    feats = []
    if kind in ("regions", "both"):
        for nid, r in nuts3_regions().items():
            feats.append(ee.Feature(ee.Geometry(region_geojson(nid), geodesic=False),
                                    {"zone": nid, "zone_type": "region", "zone_name": r["name"]}))
    if kind in ("towns", "both"):
        for t in TOWNS:
            feats.append(ee.Feature(ee.Geometry.Point([t.lon, t.lat]).buffer(1.5 * native_m),
                                    {"zone": t.id, "zone_type": "town", "zone_name": t.name}))
    return ee.FeatureCollection(feats)


def chunk_frame(ee, key: str, a: dt.date, b: dt.date, fc) -> pd.DataFrame:
    coll_id, bands, native_m, _, _, mask = PRODUCTS[key]
    coll = ee.ImageCollection(coll_id).filterDate(str(a), str(b + dt.timedelta(days=1))).filterBounds(ee.Geometry.Rectangle(list(SI_BBOX)))
    if mask == "s1":
        coll = (coll.filter(ee.Filter.eq("instrumentMode", "IW"))
                .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
                .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH")))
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
        rows.append(pd.DataFrame({
            "series_id": f"gee:{key}:{name}" + suffix + ":" + sub["zone"],
            "timestamp": pd.to_datetime(sub["t"], unit="ms", utc=True),
            "value": sub[mcol].astype(float) * scale + offset,
            "n_pixels": sub[ccol].astype(float),
        }))
    if not rows:
        return pd.DataFrame()
    df = pd.concat(rows, ignore_index=True)
    # several scenes/tiles per day and zone (S1, S5P orbits): pixel-weighted daily mean
    df["day"] = df["timestamp"].dt.floor("D")
    df["w"] = df["value"] * df["n_pixels"]
    g = df.groupby(["series_id", "day"], as_index=False).agg(w=("w", "sum"), n_pixels=("n_pixels", "sum"),
                                                              timestamp=("timestamp", "min"))
    g = g[g["n_pixels"] > 0]
    g["value"] = g["w"] / g["n_pixels"]
    return g[["series_id", "timestamp", "value", "n_pixels"]]


def meta_for(key: str) -> list[dict]:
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
                out.append({"series_id": sid, "domain": DOMAIN, "product": key, "collection": coll_id, "band": band,
                            "unit": unit, "zone": zid, "zone_type": ztype, "zone_name": zname,
                            "scale_m": native_m, "region": zid if ztype == "region" else "SI",
                            "covariate_type": "past"})
    return out


def add_arguments(p):
    p.add_argument("--products", default=",".join(PRODUCTS), help=f"comma list of {', '.join(PRODUCTS)}")
    p.add_argument("--start", default=None, help="default: start of each product")
    p.add_argument("--end", default=None)
    p.add_argument("--chunk-days", type=int, default=31)
    p.add_argument("--force", action="store_true")


def run(args):
    ee = init_ee()
    end = parse_date(args.end, yesterday())
    for key in [k.strip() for k in args.products.split(",") if k.strip()]:
        coll_id, bands, native_m, kind, p_start, _ = PRODUCTS[key]
        start = max(parse_date(args.start or p_start), parse_date(p_start))
        fc = zones(ee, kind, native_m)
        write_series_meta(NAME, meta_for(key))
        for a, b in chunk_dates(start, end, args.chunk_days):
            name = f"{key}_{a:%Y%m%d}_{b:%Y%m%d}"
            open_chunk = b >= end - dt.timedelta(days=10)   # recent data may still arrive
            if already_done(NAME, name) and not args.force and not open_chunk:
                continue
            note_request({"api": "earthengine", "url": "https://earthengine-highvolume.googleapis.com",
                          "collection": coll_id, "bands": list(bands), "start": str(a), "end": str(b),
                          "zones": kind, "scale_m": native_m})
            for attempt in range(1, 6):
                try:
                    t0 = time.time()
                    df = chunk_frame(ee, key, a, b, fc)
                    break
                except Exception as e:  # EE throttling ("Too many concurrent aggregations", 429) → back off
                    log.warning("[gee] %s attempt %d: %s", name, attempt, str(e)[:200])
                    if attempt == 5:
                        raise
                    time.sleep(30 * attempt)
            if df.empty:
                if not open_chunk:
                    mark_empty(NAME, name)
                continue
            save_frame(df, NAME, name)
            log.debug("[gee] %s in %.0f s", name, time.time() - t0)


def progress(args) -> tuple[int, int]:
    """(chunks done, chunks planned) for a run with these arguments — read by the dashboard.
    Mirrors the chunk naming of run(); touches only the local archive."""
    from .common import already_done as _done
    end = parse_date(args.end, yesterday())
    names = []
    for key in [k.strip() for k in args.products.split(",") if k.strip()]:
        p_start = PRODUCTS[key][4]
        start = max(parse_date(args.start or p_start), parse_date(p_start))
        names += [(f"{key}_{a:%Y%m%d}_{b:%Y%m%d}", b >= end - dt.timedelta(days=10))
                  for a, b in chunk_dates(start, end, args.chunk_days)]
    done = sum(_done(NAME, n) for n, _ in names)
    opn = sum(1 for n, o in names if o and not _done(NAME, n))   # recent window: composites not out yet
    return done, len(names), opn
