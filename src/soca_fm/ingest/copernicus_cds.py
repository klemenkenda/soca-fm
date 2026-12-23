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

import contextlib
import datetime as dt
import io
import logging
import time
import zipfile

import pandas as pd

from . import limits, recent
from .chunks import NEVER, SAVED, Chunk, run_chunks
from .common import (
    chunk_dates,
    get_secret,
    note_request,
    out_path,
    parse_date,
    record_retrieval,
    source_dir,
    write_series_meta,
)
from .contract import Alias, Connector, Download, Opt, Options, Product
from .geo import SI_BBOX, TOWNS, resolve_points
from .meta import SeriesMeta, period

NAME = "copernicus_cds"
DOMAIN = "nwp"
DESCRIPTION = (
    "CDS/ADS/EWDS: ERA5(-Land) point series, EFAS/GloFAS discharge (hist + issued fc), CAMS AQ issued forecasts"
)
AUTH = "CDSAPI_KEY (ECMWF personal access token)"
PROVENANCE = dict(
    publisher="Copernicus Climate Change Service (C3S), Atmosphere Monitoring Service (CAMS) and Emergency "
    "Management Service (CEMS), implemented by ECMWF",
    landing="https://cds.climate.copernicus.eu/",
    endpoints=[
        "https://cds.climate.copernicus.eu/api",
        "https://ads.atmosphere.copernicus.eu/api",
        "https://ewds.climate.copernicus.eu/api",
    ],
    licence="CC BY 4.0 (ERA5 and CAMS datasets); CEMS-FLOODS datasets licence (EFAS, GloFAS)",
    licence_short="CC BY 4.0; CEMS-FLOODS licence",
    licence_url="https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land-timeseries",
    attribution="Copernicus Climate Change Service, Atmosphere Monitoring Service and Emergency Management Service (ECMWF); "
    "each dataset with its DOI on the page Data and licences",
    held={
        "reanalysis-era5-land-timeseries": ["files/era5land_ts/*"],
        "reanalysis-era5-single-levels-timeseries": ["files/era5_ts/*"],
        "cams-solar-radiation-timeseries": ["files/cams_solar_ts/*"],
        "cams-europe-air-quality-forecasts": ["files/cams_eu_forecast/*"],
        "cams-europe-air-quality-reanalyses": ["files/cams_eu_reanalysis/*"],
        "efas-historical": ["files/efas_historical/*"],
        "efas-forecast": ["files/efas_forecast/*"],
        "cems-glofas-historical": ["files/glofas_historical/*"],
    },
    products={
        "reanalysis-era5-land-timeseries": dict(
            licence="CC BY 4.0",
            url="https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land-timeseries",
            citation="C3S (2025). ERA5 Land hourly time-series data from 1950 to present. ECMWF. "
            "https://doi.org/10.24381/ee82e357",
        ),
        "reanalysis-era5-single-levels-timeseries": dict(
            licence="CC BY 4.0",
            url="https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels-timeseries",
            citation="C3S (2025). ERA5 hourly time-series data on single levels from 1940 to present. ECMWF. "
            "https://doi.org/10.24381/1cf1ad76",
        ),
        "cams-solar-radiation-timeseries": dict(
            licence="CC BY 4.0",
            url="https://ads.atmosphere.copernicus.eu/datasets/cams-solar-radiation-timeseries",
            citation="Copernicus Atmosphere Monitoring Service (2020). CAMS solar radiation time-series. ECMWF. "
            "https://doi.org/10.24381/5cab0912",
        ),
        "cams-europe-air-quality-forecasts": dict(
            licence="CC BY 4.0",
            url="https://ads.atmosphere.copernicus.eu/datasets/cams-europe-air-quality-forecasts",
            citation="Copernicus Atmosphere Monitoring Service (2020). CAMS European air quality forecasts. ECMWF. "
            "https://doi.org/10.24381/a4005cee",
        ),
        "cams-europe-air-quality-reanalyses": dict(
            licence="CC BY 4.0",
            url="https://ads.atmosphere.copernicus.eu/datasets/cams-europe-air-quality-reanalyses",
            citation="Copernicus Atmosphere Monitoring Service (2021). CAMS European air quality reanalyses. ECMWF. "
            "https://doi.org/10.24381/7cc0465a",
        ),
        "efas-historical": dict(
            licence="CEMS-FLOODS datasets licence",
            url="https://ewds.climate.copernicus.eu/datasets/efas-historical",
            citation="Wetterhall, F. (2019). River discharge and related historical data from the European Flood "
            "Awareness System. ECMWF. https://doi.org/10.24381/cds.e3458969",
        ),
        "efas-forecast": dict(
            licence="CEMS-FLOODS datasets licence",
            url="https://ewds.climate.copernicus.eu/datasets/efas-forecast",
            citation="Wetterhall, F. (2019). River discharge and related forecasted data by the European Flood "
            "Awareness System. ECMWF. https://doi.org/10.24381/cds.9f696a7a",
        ),
        "cems-glofas-historical": dict(
            licence="CEMS-FLOODS datasets licence",
            url="https://ewds.climate.copernicus.eu/datasets/cems-glofas-historical",
            citation="Zsoter, E. (2019). River discharge historical data from the Global Flood Awareness System. "
            "ECMWF. https://doi.org/10.24381/cds.a4fdd6b9",
        ),
    },
    notes="Licences, DOIs and titles from the CDS/ADS/EWDS catalogue API (api/catalogue/v1/collections/<id>).",
    checked="2026-12-19",
)

URLS = {
    "CDS": "https://cds.climate.copernicus.eu/api",
    "ADS": "https://ads.atmosphere.copernicus.eu/api",
    "EWDS": "https://ewds.climate.copernicus.eu/api",
}
# [N, W, S, E] with a small margin around Slovenia
AREA = [round(SI_BBOX[3] + 0.1, 2), round(SI_BBOX[0] - 0.1, 2), round(SI_BBOX[1] - 0.1, 2), round(SI_BBOX[2] + 0.1, 2)]

ERA5LAND_VARS = [
    "2m_temperature",
    "2m_dewpoint_temperature",
    "surface_pressure",
    "total_precipitation",
    "surface_solar_radiation_downwards",
    "snow_depth",
    "snowfall",
    "skin_temperature",
    "volumetric_soil_water_level_1",
    "volumetric_soil_water_level_2",
    "volumetric_soil_water_level_3",
    "10m_u_component_of_wind",
    "10m_v_component_of_wind",
]
ERA5_VARS = [
    "2m_temperature",
    "total_precipitation",
    "10m_u_component_of_wind",
    "10m_v_component_of_wind",
    "instantaneous_10m_wind_gust",
    "mean_sea_level_pressure",
    "total_cloud_cover",
    "boundary_layer_height",
    "surface_solar_radiation_downwards",
]

# product -> (store, dataset, mode, earliest date)
PRODUCTS = {
    "era5land_ts": ("CDS", "reanalysis-era5-land-timeseries", "point", "1950-01-02"),
    "era5_ts": ("CDS", "reanalysis-era5-single-levels-timeseries", "point", "1940-01-01"),
    "cams_solar_ts": ("ADS", "cams-solar-radiation-timeseries", "point", "2004-01-01"),
    # EWDS cost limit 1500: a year of the three variables costs 4464, a quarter 1116; version 5 starts in 1992
    "efas_historical": ("EWDS", "efas-historical", "quarter", "1992-01-01"),
    "glofas_historical": ("EWDS", "cems-glofas-historical", "year", "1979-01-01"),
    "efas_forecast": ("EWDS", "efas-forecast", "month", "2018-10-10"),
    # ADS cost limit 5000 fields = days × variables × lead hours → 8 days × 6 × 97 = 4656
    "cams_eu_forecast": ("ADS", "cams-europe-air-quality-forecasts", "days8", "2023-12-12"),
    "cams_eu_reanalysis": ("ADS", "cams-europe-air-quality-reanalyses", "month", "2013-01-01"),
}
log = logging.getLogger(__name__)

# Days after which the provider has released a day. A file is asked for once, so its month or quarter must
# be released to its last day: earlier the request is refused, or the file would lack days for ever.
RELEASED_AFTER = {
    "efas_historical": dt.timedelta(days=8),  # 6 days by the catalogue
    "efas_forecast": dt.timedelta(days=32),
}  # 30 days by the catalogue

# The other gridded products are asked for as they grow, so their last file is asked once more (chunks.py):
# ``LAG`` days after its end, GloFAS later (on 19 December 2026 its year went to about September).
SETTLE = {"glofas_historical": dt.timedelta(days=120)}

# the NUTS3 statistical regions of Slovenia: the names of the point files need only these, not the
# boundaries that geo.region_centroids() reads (and may have to download)
REGION_IDS = (
    "SI031",
    "SI032",
    "SI033",
    "SI034",
    "SI035",
    "SI036",
    "SI037",
    "SI038",
    "SI041",
    "SI042",
    "SI043",
    "SI044",
)
POINTS = ("era5land_ts", "era5_ts", "cams_solar_ts")  # the history once, then its new days (``recent``, D-188)
BACK = 100  # days before our newest that are asked for again: ERA5 replaces its first values after 2 to 3 months
QUIET = 62  # days without a newer value before the job reports it: two runs that brought nothing
LAG = dt.timedelta(days=8)  # the newest day asked for: ERA5 and CAMS lag behind

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        *(Product(p, mode="import" if p == "cams_eu_reanalysis" else "backfill") for p in PRODUCTS),
        Product(
            "recent",
            mode="periodic",
            every=dt.timedelta(days=30),
            job="copernicus_points_recent",
            args="recent",
            title="Copernicus: new days of ERA5, ERA5-Land and radiation at towns and regions",
            at="11 13:00",
            timeout=dt.timedelta(hours=5),  # 96 requests took 3 hours with whole histories; over before 19:35
            late=dt.timedelta(days=35),
            chunked=False,
        ),
    ],
    default=tuple(p for p in PRODUCTS if p != "cams_eu_reanalysis"),
    options=[Opt("--points", default="towns,regions", help="point products: towns|regions|grid:0.25|all")],
    aliases=[Alias("--product", to="product")],
    # the commands of the scheduler's download queue
    downloads=[
        Download("--product era5land_ts --points towns,regions", queue="credentials:cds_points"),
        Download("--product era5_ts --points towns,regions", queue="credentials:cds_points"),
        Download("--product cams_solar_ts --points towns,regions", queue="credentials:cds_points"),
        Download("--product glofas_historical", queue="credentials:cds_floods"),
        Download("--product efas_historical", queue="credentials:cds_floods"),
        Download("--product efas_forecast", queue="credentials:cds_floods"),
        Download("--product cams_eu_forecast", queue="credentials:cds_cams"),
    ],
)


def _month_bounds(year: int, month: int) -> tuple[dt.date, dt.date]:
    first = dt.date(year, month, 1)
    nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
    return first, nxt - dt.timedelta(days=1)


def request_for(product: str, start: dt.date, end: dt.date, point=None, year=None, month=None) -> dict:
    """Build the retrieve() body (field names from each dataset's form.json). ``month``: one, several or all (None)."""
    days = [f"{d:02d}" for d in range(1, 32)]
    wanted = range(1, 13) if month is None else [month] if isinstance(month, int) else month
    months = [f"{m:02d}" for m in wanted]
    if product == "era5land_ts":
        return {
            "variable": ERA5LAND_VARS,
            "location": {"longitude": point.lon, "latitude": point.lat},
            "date": [f"{start}/{end}"],
            "data_format": "csv",
        }
    if product == "era5_ts":
        return {
            "variable": ERA5_VARS,
            "location": {"longitude": point.lon, "latitude": point.lat},
            "date": [f"{start}/{end}"],
            "data_format": "csv",
        }
    if product == "cams_solar_ts":
        return {
            "sky_type": "observed_cloud",
            "location": {"longitude": point.lon, "latitude": point.lat},
            "altitude": ["-999."],
            "date": [f"{start}/{end}"],
            "time_step": "1hour",
            "time_reference": "universal_time",
            "data_format": "csv",
        }
    if product == "efas_historical":
        return {
            "system_version": ["version_5_0"],
            "variable": ["river_discharge_in_the_last_6_hours", "snow_depth_water_equivalent", "soil_wetness_index"],
            "model_levels": "surface_level",
            "hyear": [str(year)],
            "hmonth": months,
            "hday": days,
            "time": ["00:00", "06:00", "12:00", "18:00"],
            "data_format": "netcdf",
            "download_format": "unarchived",
            "area": AREA,
        }
    if product == "glofas_historical":
        # field names per the EWDS constraints.json (2026): year/month/day + timespan
        return {
            "system_version": ["version_4_0"],
            "hydrological_model": ["lisflood"],
            "product_type": ["consolidated"],
            "timespan": ["time_mean"],
            "variable": ["average_river_discharge_in_the_last_24_hours"],
            "year": [str(year)],
            "month": months,
            "day": days,
            "data_format": "netcdf",
            "download_format": "unarchived",
            "area": AREA,
        }
    if product == "efas_forecast":
        return {
            "system_version": ["operational"],
            "originating_centre": "ecmwf",
            "product_type": ["high_resolution_forecast"],
            "variable": ["river_discharge_in_the_last_6_hours"],
            "model_levels": "surface_level",
            "year": [str(year)],
            "month": months,
            "day": days,
            "time": ["00:00"],
            "leadtime_hour": [str(h) for h in range(6, 241, 6)],
            "data_format": "netcdf",
            "download_format": "unarchived",
            "area": AREA,
        }
    if product == "cams_eu_forecast":
        if month is None:
            a, b = start, end
        else:
            first, last = _month_bounds(year, month)
            a, b = max(start, first), min(end, last)
        return {
            "variable": [
                "nitrogen_dioxide",
                "ozone",
                "particulate_matter_10um",
                "particulate_matter_2.5um",
                "sulphur_dioxide",
                "carbon_monoxide",
            ],
            "model": ["ensemble"],
            "level": ["0"],
            "date": [f"{a}/{b}"],
            "type": ["forecast"],
            "time": ["00:00"],
            "leadtime_hour": [str(h) for h in range(0, 97)],
            "data_format": "netcdf_zip",
            "area": AREA,
        }
    if product == "cams_eu_reanalysis":
        return {
            "variable": ["nitrogen_dioxide", "ozone", "particulate_matter_10um", "particulate_matter_2.5um"],
            "model": ["ensemble"],
            "level": ["0"],
            "type": ["validated_reanalysis"],
            "year": [str(year)],
            "month": [f"{month:02d}"],
        }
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
            blobs = [limits.member(z, n) for n in z.namelist() if n.endswith(".csv")]
    else:
        blobs = [content]
    frames = []
    for b in blobs:
        df = _read_cds_csv(b)
        tcol = next(c for c in df.columns if c.lower() in ("valid_time", "time", "date", "observation period"))
        ts = pd.to_datetime(df[tcol].astype(str).str.split("/").str[0], utc=True, errors="coerce")
        for c in df.columns:
            if c == tcol or c.lower() in ("latitude", "longitude", "lat", "lon"):
                continue
            if pd.api.types.is_numeric_dtype(df[c]):
                frames.append(
                    pd.DataFrame(
                        {
                            "series_id": f"cds:{product}:{point.id}:{c.replace(' ', '_')}",
                            "timestamp": ts,
                            "value": df[c],
                        }
                    )
                )
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def client(store: str):
    import cdsapi  # optional dependency: soca-fm[cds]

    return cdsapi.Client(url=URLS[store], key=get_secret("CDSAPI_KEY"), quiet=True, progress=False)


def _point_ids(spec: str) -> list[str]:
    """Ids of the points of ``--points``, without the network for the usual sets."""
    ids: list[str] = []
    for part in (x.strip() for x in spec.split(",")):
        if part == "towns":
            ids += [t.id for t in TOWNS]
        elif part == "regions":
            ids += REGION_IDS
        else:
            ids += [p.id for p in resolve_points(part)]
    return list(dict.fromkeys(ids))


def _ext(product: str) -> str:
    return "zip" if product.startswith("cams_eu") else "nc"


def plan(product: str, opts: Options) -> list[Chunk]:
    """Point products: one file per point, the whole series. With ``--end`` it is named by both dates
    (``era5_ts_ljubljana_19400101_20261210``, closed). Without, it reaches the latest day available and
    is open: named by its start alone, replacing the files that earlier runs wrote with an end date.
    Gridded products: one file per day-block / month / quarter / year under files/<product>/; those of
    ``RELEASED_AFTER`` only once their last day is released."""
    store, dataset, mode, dstart = PRODUCTS[product]
    start = opts.start or parse_date(dstart)
    end = opts.end or opts.today - LAG
    if mode == "point":
        if opts.end:
            return [
                Chunk(f"{product}_{i}_{start:%Y%m%d}_{end:%Y%m%d}", start, end, False, i)
                for i in _point_ids(opts.points)
            ]
        return [
            Chunk(
                f"{product}_{i}_{start:%Y%m%d}",
                start,
                end,
                True,
                i,
                supersedes=(f"{product}_{i}_{start:%Y%m%d}_????????",),
            )
            for i in _point_ids(opts.points)
        ]
    if mode == "days8":
        jobs = [(f"{a:%Y%m%d}", a, b, dict(start=a, end=b)) for a, b in chunk_dates(start, end, 8)]
    elif mode == "year":
        jobs = [
            (
                str(y),
                max(start, dt.date(y, 1, 1)),
                min(end, dt.date(y, 12, 31)),
                dict(start=start, end=end, year=y, month=None),
            )
            for y in range(start.year, end.year + 1)
        ]
    elif mode == "quarter":
        jobs = []
        for y in range(start.year, end.year + 1):
            for q in range(1, 5):
                a, b = dt.date(y, 3 * q - 2, 1), _month_bounds(y, 3 * q)[1]
                if a <= end and b >= start:
                    jobs.append(
                        (f"{y}q{q}", a, b, dict(start=start, end=end, year=y, month=tuple(range(3 * q - 2, 3 * q + 1))))
                    )
    else:
        jobs = []
        for d in pd.date_range(start.replace(day=1), end, freq="MS"):
            a, b = _month_bounds(d.year, d.month)
            jobs.append(
                (
                    f"{d.year}{d.month:02d}",
                    max(start, a),
                    min(end, b),
                    dict(start=start, end=end, year=d.year, month=d.month),
                )
            )
    if product in RELEASED_AFTER:
        newest = opts.today - RELEASED_AFTER[product]
        jobs = [j for j in jobs if _month_bounds(j[2].year, j[2].month)[1] <= newest]
    released = RELEASED_AFTER.get(product)  # planned from the day its last day is released: whole at once
    settle = SETTLE.get(product, LAG if released is None else released - dt.timedelta(days=1))
    ext = _ext(product)  # the file as delivered is the record: its place tells the plan it is done
    return [
        Chunk(f"{product}_{tag}", a, b, False, kw, path=f"files/{product}/{product}_{tag}.{ext}", settle=settle)
        for tag, a, b, kw in jobs
    ]


def run(product: str, opts: Options) -> list[str]:
    if product != "recent":
        chunks = plan(product, opts)
        if not opts.force:  # the history of a point is fetched once, its new days are another product
            chunks = [c for c in chunks if not (c.open and recent.history(NAME, c))]
        return _run(product, chunks, opts)
    todo = {p: recent.tails(NAME, plan(p, opts), opts.end or opts.today - LAG, LAG) for p in POINTS}

    def work() -> list[str]:
        written: list[str] = []
        failed: list[str] = []
        for p, (chunks, ends) in todo.items():
            with contextlib.suppress(RuntimeError):  # nothing came of this product: ``failed`` says so
                written += _run(p, chunks, opts, ends, failed)
        return recent.all_came(failed, written)

    return recent.watched(
        NAME,
        "copernicus_points_recent",
        opts,
        work,
        latest=lambda: {p: recent.newest(NAME, [c.name for c in chunks]) for p, (chunks, _) in todo.items()},
        quiet=dict.fromkeys(POINTS, QUIET),
        again=28,
    )


def _run(
    product: str,
    chunks: list[Chunk],
    opts: Options,
    ends: dict[str, dt.date] | None = None,
    failed: list[str] | None = None,
) -> list[str]:
    """``ends``: where the histories end; ``chunks`` are then the days after them, and ``failed`` notes failures."""
    store, dataset, mode, _ = PRODUCTS[product]
    fdir = source_dir(NAME) / "files" / product
    ext = _ext(product)
    holder: dict = {}

    def cds():
        if "client" not in holder:
            holder["client"] = client(store)
        return holder["client"]

    def points() -> dict:
        if "points" not in holder:
            holder["points"] = {p.id: p for p in resolve_points(opts.points)}
        return holder["points"]

    def fetch_one(c: Chunk):
        fdir.mkdir(parents=True, exist_ok=True)
        if mode == "point":
            pt = points()[c.item]
            target = fdir / f"{c.name}.download"
            have = recent.held(NAME, c, opts) if ends else None
            first = recent.first_day(c, have, ends[c.name], BACK) if ends else c.start
            req = request_for(product, first, c.end, point=pt)
            note_request({"api": "cdsapi", "service": store, "url": URLS[store], "dataset": dataset, "request": req})
            cds().retrieve(dataset, req, str(target))
            return recent.joined(have, parse_point_csv(target.read_bytes(), product, pt), first, careful=c.open)
        target = fdir / f"{c.name}.{ext}"
        log.info("%s %s -> %s", dataset, c.name, target.name)
        req = request_for(product, **c.item)
        note_request({"api": "cdsapi", "service": store, "url": URLS[store], "dataset": dataset, "request": req})
        part = target.with_name(target.name + ".part")  # a year asked once more: the old file stays until then
        cds().retrieve(dataset, req, str(part))
        part.replace(target)
        record_retrieval(NAME, target, chunk=f"files/{product}/{target.name}", dataset=dataset)
        return SAVED

    def after(c: Chunk, df):
        if df is None or df.empty:
            return
        pt = points()[c.item]
        write_series_meta(
            NAME,
            [
                SeriesMeta(
                    sid,
                    domain="meteo",
                    station_id=pt.id,
                    station_name=pt.name,
                    variable=sid.split(":")[-1],
                    period=period("1h"),
                    time_source="feed",
                    lat=pt.lat,
                    lon=pt.lon,
                    aliases={"point_id": "station_id", "point_name": "station_name"},
                    extra={"product": product, "dataset": dataset, "freq": "1h", "covariate_type": "past"},
                )
                for sid in df["series_id"].unique()
            ],
        )

    if failed is None:
        return run_chunks(NAME, chunks, fetch_one, opts, refresh_open_after=NEVER, after=after)
    fetch = recent.counted(fetch_one, failed)
    return run_chunks(NAME, chunks, fetch, opts, refresh_open_after=recent.MONTHLY, after=after)
