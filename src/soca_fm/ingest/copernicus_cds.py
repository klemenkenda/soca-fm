"""Copernicus Climate / Atmosphere / Early-Warning Data Stores (CDS, ADS, EWDS).

All three run on the same ECMWF platform and accept the same personal access
token (ECMWF account → profile → API token). Set CDSAPI_KEY (env or
configs/secrets.env); accept each dataset's licence once in the web portal.
Requires ``pip install "cdsapi>=0.7.2"`` (extra: soca-fm[cds]).

product            store  dataset                                       output
era5land_ts        CDS    reanalysis-era5-land-timeseries               point CSV, hourly 1950→ (~0.1°)
era5_ts            CDS    reanalysis-era5-single-levels-timeseries      point CSV, hourly 1940→ (0.25°; incl. BLH)
cams_solar_ts      ADS    cams-solar-radiation-timeseries               point irradiance, 2004→
efas_historical    EWDS   efas-historical (v5)                          gridded 6-h discharge/snow/soil over SI, 1991→
efas_forecast      EWDS   efas-forecast                                 ISSUED EFAS forecasts (2018→), 6–240 h  [future cov / benchmark]
glofas_historical  EWDS   cems-glofas-historical                        daily discharge 1979→
cams_eu_forecast   ADS    cams-europe-air-quality-forecasts             ISSUED CAMS AQ forecasts (2023-12-12→), area SI
cams_eu_reanalysis ADS    cams-europe-air-quality-reanalyses            Europe-wide monthly files 2013–2025 (LARGE, no area)

Point products (``*_ts``) are tidied; gridded ones are stored raw under
raw/copernicus_cds/files/<product>/ for later point/catchment extraction.
License: Copernicus licence (free, attribution); CEMS floods: attribution.
"""
from __future__ import annotations

import datetime as dt
import io
import logging
import zipfile

import pandas as pd

from .common import (current_end, chunk_dates, already_done, get_secret, note_request, parse_date, record_retrieval, save_frame,
                     source_dir, write_series_meta, yesterday)
from .geo import SI_BBOX, resolve_points

NAME = "copernicus_cds"
DOMAIN = "nwp"
DESCRIPTION = "CDS/ADS/EWDS: ERA5(-Land) point series, EFAS/GloFAS discharge (hist + issued fc), CAMS AQ issued forecasts"
AUTH = "CDSAPI_KEY (ECMWF personal access token)"
PROVENANCE = dict(
    publisher="Copernicus Climate Change Service (C3S), Atmosphere Monitoring Service (CAMS) and Emergency "
              "Management Service (CEMS), implemented by ECMWF",
    landing="https://cds.climate.copernicus.eu/",
    endpoints=["https://cds.climate.copernicus.eu/api", "https://ads.atmosphere.copernicus.eu/api",
               "https://ewds.climate.copernicus.eu/api"],
    licence="CC BY 4.0 (ERA5 and CAMS datasets); CEMS-FLOODS datasets licence (EFAS, GloFAS)",
    licence_short="CC BY 4.0; CEMS-FLOODS licence",
    licence_url="https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land-timeseries",
    attribution="Cite each dataset by its DOI (products below); licence per dataset from the CDS/ADS/EWDS catalogue",
    products={
        "reanalysis-era5-land-timeseries": dict(
            licence="CC BY 4.0", url="https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land-timeseries",
            citation="C3S (2025). ERA5 Land hourly time-series data from 1950 to present. ECMWF. "
                     "https://doi.org/10.24381/ee82e357"),
        "reanalysis-era5-single-levels-timeseries": dict(
            licence="CC BY 4.0",
            url="https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels-timeseries",
            citation="C3S (2025). ERA5 hourly time-series data on single levels from 1940 to present. ECMWF. "
                     "https://doi.org/10.24381/1cf1ad76"),
        "cams-solar-radiation-timeseries": dict(
            licence="CC BY 4.0", url="https://ads.atmosphere.copernicus.eu/datasets/cams-solar-radiation-timeseries",
            citation="Copernicus Atmosphere Monitoring Service (2020). CAMS solar radiation time-series. ECMWF. "
                     "https://doi.org/10.24381/5cab0912"),
        "cams-europe-air-quality-forecasts": dict(
            licence="CC BY 4.0",
            url="https://ads.atmosphere.copernicus.eu/datasets/cams-europe-air-quality-forecasts",
            citation="Copernicus Atmosphere Monitoring Service (2020). CAMS European air quality forecasts. ECMWF. "
                     "https://doi.org/10.24381/a4005cee"),
        "cams-europe-air-quality-reanalyses": dict(
            licence="CC BY 4.0",
            url="https://ads.atmosphere.copernicus.eu/datasets/cams-europe-air-quality-reanalyses",
            citation="Copernicus Atmosphere Monitoring Service (2021). CAMS European air quality reanalyses. ECMWF. "
                     "https://doi.org/10.24381/7cc0465a"),
        "efas-historical": dict(
            licence="CEMS-FLOODS datasets licence", url="https://ewds.climate.copernicus.eu/datasets/efas-historical",
            citation="Wetterhall, F. (2019). River discharge and related historical data from the European Flood "
                     "Awareness System. ECMWF. https://doi.org/10.24381/cds.e3458969"),
        "efas-forecast": dict(
            licence="CEMS-FLOODS datasets licence", url="https://ewds.climate.copernicus.eu/datasets/efas-forecast",
            citation="Wetterhall, F. (2019). River discharge and related forecasted data by the European Flood "
                     "Awareness System. ECMWF. https://doi.org/10.24381/cds.9f696a7a"),
        "cems-glofas-historical": dict(
            licence="CEMS-FLOODS datasets licence",
            url="https://ewds.climate.copernicus.eu/datasets/cems-glofas-historical",
            citation="Zsoter, E. (2019). River discharge historical data from the Global Flood Awareness System. "
                     "ECMWF. https://doi.org/10.24381/cds.a4fdd6b9"),
    },
    notes="Licences, DOIs and titles from the CDS/ADS/EWDS catalogue API (api/catalogue/v1/collections/<id>).",
    checked="2026-12-19",
)

URLS = {"CDS": "https://cds.climate.copernicus.eu/api",
        "ADS": "https://ads.atmosphere.copernicus.eu/api",
        "EWDS": "https://ewds.climate.copernicus.eu/api"}
# [N, W, S, E] with a small margin around Slovenia
AREA = [round(SI_BBOX[3] + 0.1, 2), round(SI_BBOX[0] - 0.1, 2),
        round(SI_BBOX[1] - 0.1, 2), round(SI_BBOX[2] + 0.1, 2)]

ERA5LAND_VARS = ["2m_temperature", "2m_dewpoint_temperature", "surface_pressure", "total_precipitation",
                 "surface_solar_radiation_downwards", "snow_depth", "snowfall", "skin_temperature",
                 "volumetric_soil_water_level_1", "volumetric_soil_water_level_2",
                 "volumetric_soil_water_level_3", "10m_u_component_of_wind", "10m_v_component_of_wind"]
ERA5_VARS = ["2m_temperature", "total_precipitation", "10m_u_component_of_wind", "10m_v_component_of_wind",
             "instantaneous_10m_wind_gust", "mean_sea_level_pressure", "total_cloud_cover",
             "boundary_layer_height", "surface_solar_radiation_downwards"]

# product -> (store, dataset, mode, earliest date)
PRODUCTS = {
    "era5land_ts": ("CDS", "reanalysis-era5-land-timeseries", "point", "1950-01-02"),
    "era5_ts": ("CDS", "reanalysis-era5-single-levels-timeseries", "point", "1940-01-01"),
    "cams_solar_ts": ("ADS", "cams-solar-radiation-timeseries", "point", "2004-01-01"),
    "efas_historical": ("EWDS", "efas-historical", "year", "1991-01-01"),
    "glofas_historical": ("EWDS", "cems-glofas-historical", "year", "1979-01-01"),
    "efas_forecast": ("EWDS", "efas-forecast", "month", "2018-10-10"),
    # ADS cost limit 5000 fields = days × variables × lead hours → 8 days × 6 × 97 = 4656
    "cams_eu_forecast": ("ADS", "cams-europe-air-quality-forecasts", "days8", "2023-12-12"),
    "cams_eu_reanalysis": ("ADS", "cams-europe-air-quality-reanalyses", "month", "2013-01-01"),
}
log = logging.getLogger(__name__)


def _month_bounds(year: int, month: int) -> tuple[dt.date, dt.date]:
    first = dt.date(year, month, 1)
    nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
    return first, nxt - dt.timedelta(days=1)


def request_for(product: str, start: dt.date, end: dt.date, point=None, year=None, month=None) -> dict:
    """Build the retrieve() body (field names from each dataset's form.json)."""
    days = [f"{d:02d}" for d in range(1, 32)]
    months = [f"{m:02d}" for m in range(1, 13)] if month is None else [f"{month:02d}"]
    if product == "era5land_ts":
        return {"variable": ERA5LAND_VARS, "location": {"longitude": point.lon, "latitude": point.lat},
                "date": [f"{start}/{end}"], "data_format": "csv"}
    if product == "era5_ts":
        return {"variable": ERA5_VARS, "location": {"longitude": point.lon, "latitude": point.lat},
                "date": [f"{start}/{end}"], "data_format": "csv"}
    if product == "cams_solar_ts":
        return {"sky_type": "observed_cloud", "location": {"longitude": point.lon, "latitude": point.lat},
                "altitude": ["-999."], "date": [f"{start}/{end}"], "time_step": "1hour",
                "time_reference": "universal_time", "data_format": "csv"}
    if product == "efas_historical":
        return {"system_version": ["version_5_0"],
                "variable": ["river_discharge_in_the_last_6_hours", "snow_depth_water_equivalent",
                             "soil_wetness_index"],
                "model_levels": "surface_level", "hyear": [str(year)], "hmonth": months, "hday": days,
                "time": ["00:00", "06:00", "12:00", "18:00"], "data_format": "netcdf",
                "download_format": "unarchived", "area": AREA}
    if product == "glofas_historical":
        # field names per the EWDS constraints.json (2026): year/month/day + timespan
        return {"system_version": ["version_4_0"], "hydrological_model": ["lisflood"],
                "product_type": ["consolidated"], "timespan": ["time_mean"],
                "variable": ["average_river_discharge_in_the_last_24_hours"],
                "year": [str(year)], "month": months, "day": days, "data_format": "netcdf",
                "download_format": "unarchived", "area": AREA}
    if product == "efas_forecast":
        return {"system_version": ["operational"], "originating_centre": "ecmwf",
                "product_type": ["high_resolution_forecast"],
                "variable": ["river_discharge_in_the_last_6_hours"], "model_levels": "surface_level",
                "year": [str(year)], "month": months, "day": days, "time": ["00:00"],
                "leadtime_hour": [str(h) for h in range(6, 241, 6)], "data_format": "netcdf",
                "download_format": "unarchived", "area": AREA}
    if product == "cams_eu_forecast":
        if month is None:
            a, b = start, end
        else:
            first, last = _month_bounds(year, month)
            a, b = max(start, first), min(end, last)
        return {"variable": ["nitrogen_dioxide", "ozone", "particulate_matter_10um",
                             "particulate_matter_2.5um", "sulphur_dioxide", "carbon_monoxide"],
                "model": ["ensemble"], "level": ["0"], "date": [f"{a}/{b}"], "type": ["forecast"],
                "time": ["00:00"], "leadtime_hour": [str(h) for h in range(0, 97)],
                "data_format": "netcdf_zip", "area": AREA}
    if product == "cams_eu_reanalysis":
        return {"variable": ["nitrogen_dioxide", "ozone", "particulate_matter_10um",
                             "particulate_matter_2.5um"],
                "model": ["ensemble"], "level": ["0"], "type": ["validated_reanalysis"],
                "year": [str(year)], "month": [f"{month:02d}"]}
    raise KeyError(product)


def _read_cds_csv(b: bytes) -> pd.DataFrame:
    """ERA5 timeseries: plain CSV. CAMS radiation: ';'-separated, header on the last '#' line."""
    text = b.decode("utf-8", "replace")
    if text.startswith("#"):
        lines = text.splitlines()
        hdr = [l for l in lines if l.startswith("#") and ";" in l]
        if hdr:
            cols = [c.strip() for c in hdr[-1].lstrip("# ").split(";")]
            body = "\n".join(l for l in lines if l and not l.startswith("#"))
            return pd.read_csv(io.StringIO(body), sep=";", names=cols, header=None)
    return pd.read_csv(io.BytesIO(b), comment="#")


def parse_point_csv(content: bytes, product: str, point) -> pd.DataFrame:
    """Timeseries datasets return CSV (sometimes zipped: one CSV per variable)."""
    if content[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            blobs = [z.read(n) for n in z.namelist() if n.endswith(".csv")]
    else:
        blobs = [content]
    frames = []
    for b in blobs:
        df = _read_cds_csv(b)
        tcol = next(c for c in df.columns
                    if c.lower() in ("valid_time", "time", "date", "observation period"))
        ts = pd.to_datetime(df[tcol].astype(str).str.split("/").str[0], utc=True, errors="coerce")
        for c in df.columns:
            if c == tcol or c.lower() in ("latitude", "longitude", "lat", "lon"):
                continue
            if pd.api.types.is_numeric_dtype(df[c]):
                frames.append(pd.DataFrame({"series_id": f"cds:{product}:{point.id}:{c.replace(' ', '_')}",
                                            "timestamp": ts, "value": df[c]}))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def client(store: str):
    import cdsapi  # optional dependency: soca-fm[cds]
    return cdsapi.Client(url=URLS[store], key=get_secret("CDSAPI_KEY"), quiet=True, progress=False)


def add_arguments(p):
    p.add_argument("--product", required=True, choices=list(PRODUCTS))
    p.add_argument("--points", default="towns,regions", help="point products: towns|regions|grid:0.25|all")
    p.add_argument("--start", default=None)
    p.add_argument("--end", default=None)
    p.add_argument("--force", action="store_true")


def run(args):
    store, dataset, mode, dstart = PRODUCTS[args.product]
    start = parse_date(args.start or dstart)
    end = parse_date(args.end, yesterday() - dt.timedelta(days=7))
    if mode == "point" and not args.end:
        end = current_end(NAME, f"{args.product}_", end)
    c = client(store)
    fdir = source_dir(NAME) / "files" / args.product
    fdir.mkdir(parents=True, exist_ok=True)

    if mode == "point":
        for pt in resolve_points(args.points):
            name = f"{args.product}_{pt.id}_{start:%Y%m%d}_{end:%Y%m%d}"
            if already_done(NAME, name) and not args.force:
                continue
            target = fdir / f"{name}.download"
            req = request_for(args.product, start, end, point=pt)
            note_request({"api": "cdsapi", "service": store, "url": URLS[store], "dataset": dataset, "request": req})
            c.retrieve(dataset, req, str(target))
            df = parse_point_csv(target.read_bytes(), args.product, pt)
            save_frame(df, NAME, name)
            if not df.empty:
                write_series_meta(NAME, [
                    {"series_id": sid, "domain": "meteo", "product": args.product, "dataset": dataset,
                     "point_id": pt.id, "point_name": pt.name, "lat": pt.lat, "lon": pt.lon,
                     "variable": sid.split(":")[-1], "freq": "1h", "covariate_type": "past"}
                    for sid in df["series_id"].unique()])
        return

    ext = "zip" if args.product.startswith("cams_eu") else "nc"
    if mode == "days8":
        jobs = [(f"{a:%Y%m%d}", dict(start=a, end=b)) for a, b in chunk_dates(start, end, 8)]
    else:
        periods = ([(y, None) for y in range(start.year, end.year + 1)] if mode == "year" else
                   [(d.year, d.month) for d in pd.date_range(start.replace(day=1), end, freq="MS")])
        jobs = [(f"{y}" + (f"{m:02d}" if m else ""), dict(start=start, end=end, year=y, month=m))
                for y, m in periods]
    for tag, kw in jobs:
        target = fdir / f"{args.product}_{tag}.{ext}"
        if target.exists() and not args.force:
            continue
        log.info("%s %s → %s", dataset, tag, target.name)
        try:
            req = request_for(args.product, **kw)
            note_request({"api": "cdsapi", "service": store, "url": URLS[store], "dataset": dataset, "request": req})
            c.retrieve(dataset, req, str(target))
            record_retrieval(NAME, target, chunk=f"files/{args.product}/{target.name}", dataset=dataset)
        except Exception as e:  # one bad period must not stop the archive; re-run resumes
            log.error("%s %s: %s", dataset, tag, str(e).replace("\n", " ")[:300])


def progress(args) -> tuple[int, int]:
    """(chunks done, chunks planned) for a run with these arguments — read by the dashboard.
    Mirrors the chunk naming of run(); touches only the local archive."""
    from .common import already_done as _done
    store, dataset, mode, dstart = PRODUCTS[args.product]
    start = parse_date(args.start or dstart)
    end = parse_date(args.end, yesterday() - dt.timedelta(days=7))
    if mode == "point" and not args.end:
        end = current_end(NAME, f"{args.product}_", end)
    if mode == "point":
        names = [f"{args.product}_{pt.id}_{start:%Y%m%d}_{end:%Y%m%d}" for pt in resolve_points(args.points)]
        return sum(_done(NAME, n) for n in names), len(names)
    if mode == "days8":
        tags = [f"{a:%Y%m%d}" for a, b in chunk_dates(start, end, 8)]
    elif mode == "year":
        tags = [str(y) for y in range(start.year, end.year + 1)]
    else:
        tags = [f"{d.year}{d.month:02d}" for d in pd.date_range(start.replace(day=1), end, freq="MS")]
    ext = "zip" if args.product.startswith("cams_eu") else "nc"
    fdir = source_dir(NAME) / "files" / args.product
    return sum((fdir / f"{args.product}_{t}.{ext}").exists() for t in tags), len(tags)
