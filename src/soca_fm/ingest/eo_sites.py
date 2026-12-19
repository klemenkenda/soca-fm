"""Satellite time series for fixed, homogeneous sites across Slovenia (Google Earth Engine).

A statistical region mixes forest, fields, water and towns into one mean. Here every site
is one land-use PATCH (its real outline, not a pixel or a disc), chosen by land cover x
part of the country: a beech forest on karst, a spruce forest on Pohorje and a field in
Prekmurje are separate series.

Sites: ``assets/eo_sites_si.geojson`` next to this module (fixed and versioned; built by
scripts/build_eo_sites.py). Outlines come from RABA, the official land-use map (MKGP,
rkg.gov.si/arhiv/RABA, 2026-11-30), shrunk by 15 m to avoid mixed border pixels; large
patches are cut to a 200 m radius. Land use is the same in the 2010 map. Landscape types:
Perko & Ciglic (PANGAEA.969025, CC BY-SA 4.0); karst: Gostincar & Stepisnik
(PANGAEA.965529, CC BY 4.0). ``area`` is the nearest named area, not an exact boundary.
NB: an arable patch can hold several parcels with different crops, changing every year.
Before 2010 (early Landsat) the land use of a patch is not verified.

Products (key -> collection, variables)
  s2       COPERNICUS/S2_SR_HARMONIZED, 10 m (20 m for NDMI/NDSI), 2017-> , per overpass day
           NDVI, EVI, NDMI (canopy water), NDWI (open water), NDSI (snow).
           Cloud mask: Cloud Score+ cs_cdf >= 0.60.
  s1       COPERNICUS/S1_GRD, IW, sampled at 20 m (compute cost), 2014-10 ->: VV, VH in dB, averaged in linear power.
           One series per relative orbit (``VV:r146``): orbits differ in viewing angle, so
           mixing them would add artificial jumps.
  landsat  LANDSAT C02 T1_L2 (5, 7, 8, 9), 30 m, 1984->: NDVI and LST (deg C, surface
           temperature; native 100-120 m). QA_PIXEL mask (cloud, shadow, cirrus, dilated).
           NDVI over
           water is meaningless here (reflectance ~0). ``sensor`` says which satellite; small offsets between sensors are not corrected.

Deliberately NOT here: Sentinel-5P (3.5-7 km pixels) and MODIS LST (1 km) cannot resolve a
single land-cover patch; use ``gee`` for those.

``n_pixels`` is the number of valid pixels; ``valid_frac`` relates it to the patch size.
Partly cloudy samples are kept, never dropped: filter on valid_frac as needed.

Credentials: as for ``gee`` (Earth Engine login + EE_PROJECT). Noncommercial projects have a
monthly compute quota (EECU-hours), therefore one request at a time.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import time
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from .common import (already_done, chunk_dates, mark_empty, note_request, out_path, parse_date, save_frame,
                     write_series_meta, yesterday)
from .geo import SI_BBOX

NAME = "eo_sites"
DOMAIN = "earth_observation"
DESCRIPTION = "Satellite series for fixed single-land-cover sites across Slovenia: Sentinel-2, Sentinel-1, Landsat (Earth Engine)"
AUTH = "Earth Engine login + EE_PROJECT"
PROVENANCE = dict(
    publisher="Google Earth Engine (processing platform); data: ESA/Copernicus (Sentinel-1, Sentinel-2), "
              "USGS (Landsat), Google (Cloud Score+); site outlines from MKGP RABA",
    landing="https://developers.google.com/earth-engine/datasets/catalog",
    endpoints=["https://earthengine-highvolume.googleapis.com"],
    licence="Sentinel: Copernicus Sentinel data terms. Landsat: USGS, public domain. Cloud Score+: CC BY 4.0. "
            "Platform: Earth Engine terms of service",
    licence_short="Copernicus Sentinel terms; USGS public domain; CC BY 4.0",
    licence_url="https://earthengine.google.com/terms/",
    attribution="Contains modified Copernicus Sentinel data [year]; Landsat courtesy of the U.S. Geological Survey; "
                "processed in Google Earth Engine",
    products={
        "COPERNICUS/S2_SR_HARMONIZED": "Copernicus Sentinel-2 L2A; terms: https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice",
        "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED": "Pasquarella, V. J., Brown, C. F., Czerwinski, W., Rucklidge, "
            "W. J. (2023). Comprehensive Quality Assessment of Optical Satellite Imagery Using Weakly Supervised "
            "Video Learning. CC BY 4.0, "
            "https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_CLOUD_SCORE_PLUS_V1_S2_HARMONIZED",
        "COPERNICUS/S1_GRD": "Copernicus Sentinel-1 GRD; terms: https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice",
        "LANDSAT/LC08, LC09/C02/T1_L2": "Earth Resources Observation and Science (EROS) Center (2013). Landsat 8-9 "
            "OLI/TIRS Level-2, Collection 2. USGS. https://doi.org/10.5066/P9OGBGM6",
        "LANDSAT/LT05, LE07/C02/T1_L2": "Landsat 5 TM and 7 ETM+ Level-2, Collection 2, USGS (public domain); "
            "credit per https://www.usgs.gov/information-policies-and-instructions/acknowledging-or-crediting-usgs",
    },
    citations=["RABA, dejanska raba kmetijskih in gozdnih zemljišč, MKGP, https://rkg.gov.si/arhiv/RABA/ "
               "(map of 2026-11-30; licence not checked)",
               "Perko, D., Ciglič, R. (2024). Landscape typology of Slovenia. PANGAEA. "
               "https://doi.org/10.1594/PANGAEA.969025 (CC BY-SA 4.0)",
               "Gostinčar, P., Stepišnik, U. (2024). Extent and spatial distribution of karst in Slovenia. PANGAEA. "
               "https://doi.org/10.1594/PANGAEA.965529 (CC BY 4.0)",
               "Gorelick, N. et al. (2017). Google Earth Engine. Remote Sens. Environ. "
               "https://doi.org/10.1016/j.rse.2017.06.031"],
    notes="Site building (scripts/build_eo_sites.py) also uses CORINE Land Cover and JRC Global Surface Water.",
    watch=["fetched under a noncommercial Earth Engine project (platform terms; the data is open)"],
    checked="2026-12-19",
)
log = logging.getLogger(__name__)

SITES = Path(__file__).with_name("assets") / "eo_sites_si.geojson"
# product -> (start, scale m, chunk days, variables {name: unit}, days until data is final)
PRODUCTS = {
    "s2": ("2017-03-28", 10, 31, {"NDVI": "1", "EVI": "1", "NDMI": "1", "NDWI": "1", "NDSI": "1"}, 10),
    "s1": ("2014-10-03", 20, 31, {"VV": "dB", "VH": "dB"}, 10),
    "landsat": ("1984-03-01", 30, 92, {"NDVI": "1", "LST": "°C"}, 30),
}
# product -> Earth Engine collections read (recorded in provenance with every chunk)
COLLECTIONS = {
    "s2": ["COPERNICUS/S2_SR_HARMONIZED", "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"],
    "s1": ["COPERNICUS/S1_GRD"],
    "landsat": [f"LANDSAT/{c}/C02/T1_L2" for c in ("LT05", "LE07", "LC08", "LC09")],
}


@lru_cache(maxsize=1)
def load_sites() -> list[dict]:
    """Site properties, with the patch outline under ``geometry``."""
    fs = json.loads(SITES.read_text(encoding="utf-8"))["features"]
    return [{**f["properties"], "geometry": f["geometry"]} for f in fs]


def _fc(ee):
    return ee.FeatureCollection([
        ee.Feature(ee.Geometry(s["geometry"], None, False), {"site": s["site_id"]})
        for s in load_sites()])


# --------------------------------------------------------------------------- #
# image collections, one band per variable
# --------------------------------------------------------------------------- #
def _s2(ee, a, b, box):
    cs = ee.ImageCollection("GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED")

    def f(img):
        # reflectance can be slightly negative over water and shade: clamp, or normalizedDifference masks it
        r = img.select(["B2", "B3", "B4", "B8", "B8A", "B11"]).multiply(1e-4).max(1e-4)
        nd = lambda x, y, n: r.normalizedDifference([x, y]).rename(n)
        evi = r.expression("2.5*(n-r)/(n+6*r-7.5*b+1)",
                           {"n": r.select("B8"), "r": r.select("B4"), "b": r.select("B2")}).rename("EVI")
        evi = evi.updateMask(evi.abs().lte(2))   # the formula diverges over snow
        out = ee.Image.cat([nd("B8", "B4", "NDVI"), evi, nd("B8A", "B11", "NDMI"),
                            nd("B3", "B8", "NDWI"), nd("B3", "B11", "NDSI")]).toFloat()
        return (out.updateMask(img.select("cs_cdf").gte(0.60))
                .set({"t": img.date().millis(), "tag": ee.String("S2")}))

    return (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterBounds(box).filterDate(a, b)
            .linkCollection(cs, ["cs_cdf"]).map(f))


def _s1(ee, a, b, box):
    def f(img):
        lin = ee.Image(10).pow(img.select(["VV", "VH"]).divide(10)).rename(["VV", "VH"]).toFloat()
        return lin.set({"t": img.date().millis(),
                        "tag": ee.Number(img.get("relativeOrbitNumber_start")).format("r%03d")})

    return (ee.ImageCollection("COPERNICUS/S1_GRD").filterBounds(box).filterDate(a, b)
            .filter(ee.Filter.eq("instrumentMode", "IW"))
            .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
            .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH")).map(f))


def _landsat(ee, a, b, box):
    def sensor(coll, tag, red, nir, st):
        def f(img):
            sr = img.select([red, nir], ["red", "nir"]).multiply(2.75e-5).add(-0.2).max(1e-4)
            lst = img.select(st).multiply(0.00341802).add(149.0 - 273.15).rename("LST")
            ok = img.select("QA_PIXEL").bitwiseAnd(0b11111).eq(0)   # fill, dilated cloud, cirrus, cloud, shadow
            return (ee.Image.cat([sr.normalizedDifference(["nir", "red"]).rename("NDVI"), lst]).toFloat()
                    .updateMask(ok).set({"t": img.date().millis(), "tag": tag}))
        return (ee.ImageCollection(f"LANDSAT/{coll}/C02/T1_L2").filterBounds(box).filterDate(a, b)
                .filter(ee.Filter.eq("PROCESSING_LEVEL", "L2SP")).map(f))

    return (sensor("LT05", "L5", "SR_B3", "SR_B4", "ST_B6").merge(sensor("LE07", "L7", "SR_B3", "SR_B4", "ST_B6"))
            .merge(sensor("LC08", "L8", "SR_B4", "SR_B5", "ST_B10"))
            .merge(sensor("LC09", "L9", "SR_B4", "SR_B5", "ST_B10")))


BUILD = {"s2": _s2, "s1": _s1, "landsat": _landsat}


# --------------------------------------------------------------------------- #
def chunk_frame(ee, key: str, a: dt.date, b: dt.date, fc) -> pd.DataFrame:
    _, scale, _, variables, _ = PRODUCTS[key]
    names = list(variables)
    box = ee.Geometry.Rectangle(list(SI_BBOX))
    coll = BUILD[key](ee, str(a), str(b + dt.timedelta(days=1)), box)
    reducer = ee.Reducer.mean().combine(ee.Reducer.count(), sharedInputs=True)

    def per_image(img):
        return (img.reduceRegions(collection=fc.filterBounds(img.geometry()), reducer=reducer, scale=scale,
                                  crs="EPSG:32633", tileScale=4)
                .filter(ee.Filter.gt(f"{names[0]}_count", 0))
                .map(lambda f: f.set({"t": img.get("t"), "tag": img.get("tag")}).setGeometry(None)))

    df = ee.data.computeFeatures({"expression": coll.map(per_image).flatten(), "fileFormat": "PANDAS_DATAFRAME"})
    return tidy(df, key)


def tidy(df: pd.DataFrame, key: str) -> pd.DataFrame:
    """Per-image site means -> one row per series and day (pixel-weighted over overlapping tiles)."""
    if df is None or df.empty:
        return pd.DataFrame()
    _, scale, _, variables, _ = PRODUCTS[key]
    size = {s["site_id"]: s["area_ha"] * 1e4 / scale ** 2 for s in load_sites()}
    parts = []
    for v in variables:
        m, c = f"{v}_mean", f"{v}_count"
        if m not in df:
            continue
        sub = df[["site", "t", "tag", m, c]].rename(columns={m: "value", c: "n_pixels"}).dropna(subset=["value"])
        sub = sub[sub["n_pixels"] > 0]
        orbit = ":" + sub["tag"] if key == "s1" else ""
        parts.append(sub.assign(series_id=f"eo:{key}:{v}" + orbit + ":" + sub["site"],
                                timestamp=pd.to_datetime(sub["t"], unit="ms", utc=True)))
    if not parts:
        return pd.DataFrame()
    d = pd.concat(parts, ignore_index=True)
    if d.empty:
        return pd.DataFrame()
    d["day"] = d["timestamp"].dt.floor("D")
    d["w"] = d["value"] * d["n_pixels"]
    g = d.groupby(["series_id", "site", "tag", "day"], as_index=False).agg(
        w=("w", "sum"), n=("n_pixels", "sum"), n_pixels=("n_pixels", "max"), timestamp=("timestamp", "min"))
    g["value"] = g["w"] / g["n"]
    if key == "s1":
        g = g[g["value"] > 0]
        g["value"] = 10 * np.log10(g["value"])   # linear power -> dB
    g["valid_frac"] = (g["n_pixels"] / g["site"].map(size)).clip(upper=1).round(3)
    return g.rename(columns={"tag": "sensor"})[["series_id", "timestamp", "value", "n_pixels", "valid_frac", "sensor"]]


def meta_for(key: str, series_ids) -> list[dict]:
    _, scale, _, variables, _ = PRODUCTS[key]
    sites = {s["site_id"]: s for s in load_sites()}
    out = []
    for sid in series_ids:
        p = sid.split(":")
        s = sites[p[-1]]
        rec = {"series_id": sid, "domain": DOMAIN, "product": key, "variable": p[2], "unit": variables[p[2]],
               "station_id": s["site_id"], "station_name": s["name"], "lat": s["lat"], "lon": s["lon"],
               "elevation": s["elevation"], "slope_deg": s["slope"], "land_cover": s["cover"],
               "landscape": s["landscape"], "area": s["area"], "karst": s["karst"], "terrain": s["terrain"],
               "area_ha": s["area_ha"], "aspect_deg": s["aspect"], "raba_code": s["raba_code"],
               "scale_m": scale, "region": "SI", "covariate_type": "past",
               "provenance": "Google Earth Engine mean over the land-use patch"}
        if key == "s1":
            rec["relative_orbit"] = p[3]
        out.append(rec)
    return out


def _plan(args):
    """(product, chunk name, first day, last day, still open) for every planned chunk."""
    end = parse_date(args.end, yesterday())
    for key in [k.strip() for k in args.products.split(",") if k.strip()]:
        p_start, _, days, _, lag = PRODUCTS[key]
        start = max(parse_date(args.start or p_start), parse_date(p_start))
        for a, b in chunk_dates(start, end, days):
            full = a + dt.timedelta(days=days - 1)
            is_open = full > end - dt.timedelta(days=lag)   # not over yet, or late scenes may still arrive
            yield key, f"{key}_{a:%Y%m%d}" + ("_open" if is_open else ""), a, b, is_open


def add_arguments(p):
    p.add_argument("--products", default=",".join(PRODUCTS), help=f"comma list of {', '.join(PRODUCTS)}")
    p.add_argument("--start", default=None, help="default: start of each product")
    p.add_argument("--end", default=None)
    p.add_argument("--force", action="store_true")


def run(args):
    from .gee import init_ee
    ee = init_ee()
    fc = _fc(ee)
    known: set[str] = set()
    for key, name, a, b, is_open in _plan(args):
        if already_done(NAME, name) and not args.force and not is_open:
            continue
        note_request({"api": "earthengine", "url": "https://earthengine-highvolume.googleapis.com",
                      "collections": COLLECTIONS[key], "start": str(a), "end": str(b), "zones": "eo_sites patches"})
        for attempt in range(1, 6):
            try:
                df = chunk_frame(ee, key, a, b, fc)
                break
            except Exception as e:   # throttling or a busy server: back off
                log.warning("%s attempt %d: %s", name, attempt, str(e)[:200])
                if attempt == 5:
                    raise
                time.sleep(30 * attempt)
        if df.empty:
            if not is_open:
                mark_empty(NAME, name)
            continue
        save_frame(df, NAME, name)
        if not is_open:   # the final chunk replaces the partial one
            out_path(NAME, name + "_open").unlink(missing_ok=True)
        new = set(df["series_id"].unique()) - known
        if new:
            write_series_meta(NAME, meta_for(key, sorted(new)))
            known |= new


def progress(args) -> tuple[int, int, int]:
    """(chunks done, chunks planned, open chunks not saved yet) — read by the dashboard."""
    plan = [(already_done(NAME, name), is_open) for _, name, _, _, is_open in _plan(args)]
    return sum(d for d, _ in plan), len(plan), sum(1 for d, o in plan if o and not d)
