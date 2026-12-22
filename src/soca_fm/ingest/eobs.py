"""E-OBS gridded daily observations (ECA&D / Copernicus C3S), 0.1°, 1950→. No auth.

  https://knmi-ecad-assets-prd.s3.amazonaws.com/ensembles/data/Grid_0.1deg_reg_ensemble/
      <var>_ens_mean_0.1deg_reg_v34.0e.nc    (~1–5 GB per variable, Europe)
Variables: tg tn tx (temperature), rr (precip), pp (sea-level pressure),
hu (relative humidity), fg (wind speed), qq (global radiation).
Complements SLOCLIM (P/T only) with humidity, pressure, wind and radiation.
The NetCDFs are downloaded to raw/eobs/files/ and extracted at the standard
point sets (nearest cell) into tidy parquet. Licence: E-OBS (free for research
& non-commercial; see ECA&D terms) — recorded per series.
"""

from __future__ import annotations

import logging

import pandas as pd

from .chunks import Chunk, run_chunks
from .common import get_session, record_retrieval, source_dir, write_series_meta
from .contract import Alias, Connector, Download, Opt, Options, Product
from .geo import resolve_points
from .meta import SeriesMeta

NAME = "eobs"
DOMAIN = "meteo"
DESCRIPTION = "E-OBS v34 0.1° daily gridded obs (T, P, pressure, RH, wind, radiation) at SI points, 1950→"
AUTH = None
PROVENANCE = dict(
    publisher="Copernicus Climate Change Service (C3S) and ECA&D (KNMI)",
    landing="https://surfobs.climate.copernicus.eu/dataaccess/access_eobs.php",
    endpoints=["https://knmi-ecad-assets-prd.s3.amazonaws.com/ensembles/data/Grid_0.1deg_reg_ensemble/"],
    licence="ECA&D data policy: strictly non-commercial research and non-commercial education only",
    licence_short="ECA&D policy, non-commercial",
    licence_url="https://www.ecad.eu/download/ensembles/download.php",
    attribution="We acknowledge the E-OBS dataset from the EU-FP6 project UERRA (https://www.uerra.eu) and the "
    "Copernicus Climate Change Service, and the data providers in the ECA&D project "
    "(https://www.ecad.eu)",
    citations=[
        "Cornes, R. C., van der Schrier, G., van den Besselaar, E. J. M., Jones, P. D. (2018). An Ensemble "
        "Version of the E-OBS Temperature and Precipitation Data Sets. J. Geophys. Res. Atmos. "
        "https://doi.org/10.1029/2017JD028200"
    ],
    notes="Version v34.0e. Non-commercial only: a model trained on E-OBS cannot be used commercially without "
    "dropping it.",
    watch=["non-commercial only (ECA&D data policy)"],
    checked="2026-12-19",
)

BASE = "https://knmi-ecad-assets-prd.s3.amazonaws.com/ensembles/data/Grid_0.1deg_reg_ensemble"
VERSION = "v34.0e"
VARS = {"tg": "°C", "tn": "°C", "tx": "°C", "rr": "mm", "pp": "hPa", "hu": "%", "fg": "m/s", "qq": "W/m2"}
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[Product("grids", mode="backfill")],
    options=[
        Opt("--points", default="towns,regions,grid:0.25", help="towns | regions | grid:0.25 | all (comma-combinable)")
    ],
    aliases=[Alias("--vars", to="only")],  # tg,tn,tx,rr,pp,hu,fg,qq: the items of the run,
    # the commands of the scheduler's download queue
    downloads=[
        Download("", queue="noauth:published"),
    ],
)


def download(sess, var: str):
    url = f"{BASE}/{var}_ens_mean_0.1deg_reg_{VERSION}.nc"
    target = source_dir(NAME) / "files" / url.rsplit("/", 1)[-1]
    target.parent.mkdir(parents=True, exist_ok=True)
    head = sess.head(url, timeout=60)
    size = int(head.headers.get("Content-Length", 0))
    if target.exists() and target.stat().st_size == size:
        return target
    tmp = target.with_name(target.name + ".part")
    with sess.get(url, stream=True, timeout=600) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in r.iter_content(1 << 22):
                f.write(chunk)
    tmp.replace(target)
    log.info("downloaded %s (%.1f GB)", target.name, size / 1e9)
    record_retrieval(NAME, target, chunk=f"files/{target.name}", version=VERSION)
    return target


def extract(path, var: str, points) -> pd.DataFrame:
    import xarray as xr

    ds = xr.open_dataset(path, chunks={"time": 3650})
    da = ds[var].sel(latitude=slice(45.0, 47.3), longitude=slice(13.0, 17.0)).load()  # SI box only
    sel = da.sel(
        latitude=xr.DataArray([p.lat for p in points], dims="pt"),
        longitude=xr.DataArray([p.lon for p in points], dims="pt"),
        method="nearest",
    )
    frames = [
        pd.DataFrame(
            {
                "series_id": f"eobs:{p.id}:{var}",
                "timestamp": pd.to_datetime(sel["time"].values),
                "value": sel.isel(pt=i).values,
            }
        )
        for i, p in enumerate(points)
    ]
    return pd.concat(frames)


def plan(product: str, opts: Options) -> list[Chunk]:
    """One file per variable of the version: ``<var>_<version>``."""
    variables = opts.items(VARS)
    unknown = [v for v in variables if v not in VARS]
    if unknown:
        raise SystemExit(f"eobs: unknown variable {unknown[0]!r} (known: {', '.join(VARS)})")
    return [Chunk(f"{var}_{VERSION}", item=var) for var in variables]


def run(product: str, opts: Options) -> list[str]:
    sess = get_session()
    pts = resolve_points(opts.get("points", "towns,regions,grid:0.25"))

    def fetch_one(c: Chunk):
        path = download(sess, c.item)
        return extract(path, c.item, pts).dropna(subset=["value"])

    def after(c: Chunk, df):
        var = c.item
        write_series_meta(
            NAME,
            [
                SeriesMeta(
                    f"eobs:{p.id}:{var}",
                    domain=DOMAIN,
                    station_id=p.id,
                    station_name=p.name,
                    lat=p.lat,
                    lon=p.lon,
                    variable=var,
                    unit=VARS[var],
                    period="1 day",
                    time_source="feed",
                    aliases={"point_id": "station_id", "point_name": "station_name"},
                    extra={"freq": "1D", "version": VERSION, "licence": "E-OBS (ECA&D) — research/non-commercial"},
                )
                for p in pts
            ],
        )

    return run_chunks(NAME, plan(product, opts), fetch_one, opts, after=after)
