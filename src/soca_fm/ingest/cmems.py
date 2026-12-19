"""Copernicus Marine (CMEMS) — northern Adriatic near Koper/Piran.

Requires ``pip install copernicusmarine`` (extra: soca-fm[marine]) and a free
account: COPERNICUSMARINE_SERVICE_USERNAME / COPERNICUSMARINE_SERVICE_PASSWORD
(env or configs/secrets.env), or a prior ``copernicusmarine login``.

Products (Mediterranean, 4.2 km model / L4 obs):
  sst_rep    cmems_SST_MED_SST_L4_REP_OBSERVATIONS_010_021   SST L4 reprocessed, daily
  sst_nrt    cmems_obs-sst_med_phy_nrt_l4-0.063deg_P1D-m     SST L4 NRT, daily
  ssh_my     cmems_mod_med_phy-ssh_my_4.2km_PT1H-m           sea-surface height reanalysis, hourly
  temp_my    cmems_mod_med_phy-temp_my_4.2km_P1D-m           temperature reanalysis, daily (top layer)
  wav_my     cmems_mod_med_wav_my_4.2km_PT1H-i               waves reanalysis, hourly
  ssh_anfc   cmems_mod_med_phy-ssh_anfc_4.2km_PT15M-i        SSH analysis/forecast, 15-min

One chunk per product and year (box 13.3–13.8E, 45.4–45.7N): the subset is kept as
NetCDF under raw/cmems/files/ and converted to tidy series, one per sea grid cell:
    cmems:<product>:<lat>_<lon>:<variable>
Each product's time coverage is read from the service first; years outside it are
marked empty. The in-situ Koper tide gauge is in ARSO hydro (station 9350).
License: Copernicus Marine Service (free, attribution "E.U. Copernicus Marine Service Information").
"""
from __future__ import annotations

import datetime as dt
import logging

import pandas as pd

from .common import (already_done, get_secret, mark_empty, note_request, parse_date, record_retrieval, save_frame,
                     source_dir, write_series_meta, yesterday)

NAME = "cmems"
DOMAIN = "marine"
DESCRIPTION = "Copernicus Marine Adriatic subsets near Koper: SST, sea level, sea temperature, waves (reanalysis + NRT)"
AUTH = "COPERNICUSMARINE_SERVICE_USERNAME / COPERNICUSMARINE_SERVICE_PASSWORD"
PROVENANCE = dict(
    publisher="Copernicus Marine Service (Mercator Ocean International)",
    landing="https://data.marine.copernicus.eu/products",
    endpoints=["copernicusmarine toolbox: subset() against the Copernicus Marine Data Store"],
    licence="Copernicus Marine Service licence (free; attribution required)",
    licence_short="Copernicus Marine licence",
    licence_url="https://marine.copernicus.eu/user-corner/service-commitments-and-licence",
    attribution="This study has been conducted using E.U. Copernicus Marine Service Information; product DOIs "
                "below (guidance: https://help.marine.copernicus.eu/en/articles/"
                "4444611-how-to-cite-or-reference-copernicus-marine-products-and-services)",
    products={
        "cmems_SST_MED_SST_L4_REP_OBSERVATIONS_010_021": "E.U. Copernicus Marine Service (2015). Mediterranean Sea - "
            "High Resolution L4 Sea Surface Temperature Reprocessed. Mercator Ocean International. "
            "https://doi.org/10.48670/moi-00173",
        "cmems_obs-sst_med_phy_nrt_l4-0.063deg_P1D-m": "E.U. Copernicus Marine Service (2015). Mediterranean Sea High "
            "Resolution and Ultra High Resolution Sea Surface Temperature Analysis (SST_MED_PHY_L4_NRT_010_004). "
            "Mercator Ocean International. https://doi.org/10.48670/moi-00172",
        "cmems_mod_med_phy-ssh_my_4.2km_PT1H-m, cmems_mod_med_phy-temp_my_4.2km_P1D-m": "E.U. Copernicus Marine "
            "Service (2025). Mediterranean Sea Physics Reanalysis (MEDSEA_MULTIYEAR_PHY_006_004). Mercator Ocean "
            "International. https://doi.org/10.48670/mds-00375",
        "cmems_mod_med_wav_my_4.2km_PT1H-i": "E.U. Copernicus Marine Service (2025). Mediterranean Sea Waves "
            "Reanalysis (MEDSEA_MULTIYEAR_WAV_006_012). Mercator Ocean International. "
            "https://doi.org/10.48670/mds-00376",
        "cmems_mod_med_phy-ssh_anfc_4.2km_PT15M-i": "E.U. Copernicus Marine Service (2025). Mediterranean Sea Physics "
            "Analysis and Forecast (MEDSEA_ANALYSISFORECAST_PHY_006_013). Mercator Ocean International. "
            "https://doi.org/10.48670/mds-00359",
    },
    notes="Dataset-to-product mapping and DOIs from the Copernicus Marine STAC catalogue; cite the product version "
          "actually used (the dataset id is part of every retrieval record).",
    checked="2026-12-19",
)

BOX = dict(minimum_longitude=13.3, maximum_longitude=13.8, minimum_latitude=45.4, maximum_latitude=45.7)
PRODUCTS = {   # dataset id, variables, first year, depth range (m) or None, frequency
    "sst_rep": ("cmems_SST_MED_SST_L4_REP_OBSERVATIONS_010_021", ["analysed_sst"], 1982, None, "1D"),
    "sst_nrt": ("cmems_obs-sst_med_phy_nrt_l4-0.063deg_P1D-m", ["analysed_sst"], 2008, None, "1D"),
    "ssh_my": ("cmems_mod_med_phy-ssh_my_4.2km_PT1H-m", ["zos"], 1987, None, "1h"),
    "temp_my": ("cmems_mod_med_phy-temp_my_4.2km_P1D-m", ["thetao"], 1987, (0, 5), "1D"),
    "wav_my": ("cmems_mod_med_wav_my_4.2km_PT1H-i", ["VHM0", "VMDR", "VTM10"], 1993, None, "1h"),
    "ssh_anfc": ("cmems_mod_med_phy-ssh_anfc_4.2km_PT15M-i", ["zos"], 2023, None, "15min"),
}
DEFAULT = "sst_rep,sst_nrt,ssh_my,temp_my,wav_my"
log = logging.getLogger(__name__)


def add_arguments(p):
    p.add_argument("--products", default=DEFAULT)
    p.add_argument("--start", default=None, help="first year/date (default: product start)")
    p.add_argument("--end", default=None, help="last date (default: yesterday)")
    p.add_argument("--force", action="store_true")


def _years(prod, args):
    first = PRODUCTS[prod][2]
    start = parse_date(args.start).year if args.start else first
    end = parse_date(args.end, yesterday())
    return list(range(max(start, first), end.year + 1)), end


def _chunk(prod, year):
    return f"{prod}_{year}"


def progress(args):
    """(chunks done, planned, open) — the current year is open (still growing)."""
    done = total = opn = 0
    for prod in args.products.split(","):
        years, end = _years(prod, args)
        for y in years:
            if y == end.year:
                opn += 1
                continue
            total += 1
            done += already_done(NAME, _chunk(prod, y))
    return done, total, opn


def coverage(cm, dataset_id, user, pwd) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """Time coverage of a dataset (lazy open: metadata only)."""
    try:
        ds = cm.open_dataset(dataset_id=dataset_id, username=user, password=pwd, **BOX)
        t = pd.to_datetime(ds["time"].values)
        return t.min(), t.max()
    except Exception as e:
        log.warning("CMEMS %s: coverage unknown (%s)", dataset_id, e)
        return None


def to_tidy(nc_path, prod) -> tuple[pd.DataFrame, list[dict]]:
    import xarray as xr
    _, vars_, _, depth, freq = PRODUCTS[prod]
    frames, meta = [], []
    with xr.open_dataset(nc_path) as ds:
        if depth and "depth" in ds.dims:
            ds = ds.isel(depth=0)   # top layer
        for v in vars_:
            if v not in ds:
                continue
            da = ds[v]
            df = da.to_dataframe().reset_index().dropna(subset=[v])   # land cells are NaN
            if df.empty:
                continue
            df["series_id"] = (f"cmems:{prod}:" + df["latitude"].round(4).astype(str) + "_"
                               + df["longitude"].round(4).astype(str) + f":{v}")
            df["timestamp"] = pd.to_datetime(df["time"], utc=True)
            frames.append(df[["series_id", "timestamp", v]].rename(columns={v: "value"}))
            for (sid, lat, lon) in df[["series_id", "latitude", "longitude"]].drop_duplicates("series_id").itertuples(index=False):
                meta.append({"series_id": sid, "domain": DOMAIN, "product": prod, "dataset": PRODUCTS[prod][0],
                             "variable": v, "description": da.attrs.get("long_name") or da.attrs.get("standard_name"),
                             "unit": da.attrs.get("units"), "freq": freq,
                             "point_id": f"{lat:.4f}_{lon:.4f}", "point_name": f"Adriatic {lat:.3f}N {lon:.3f}E",
                             "lat": float(lat), "lon": float(lon)})
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["series_id", "timestamp", "value"])
    return df, meta


def run(args):
    import copernicusmarine as cm  # optional dependency
    import time
    logging.Formatter.converter = time.localtime   # the toolbox switches all log times to UTC
    user = get_secret("COPERNICUSMARINE_SERVICE_USERNAME", required=False)
    pwd = get_secret("COPERNICUSMARINE_SERVICE_PASSWORD", required=False)
    out = source_dir(NAME) / "files"
    out.mkdir(parents=True, exist_ok=True)
    for prod in args.products.split(","):
        ds_id, vars_, _, depth, _ = PRODUCTS[prod]
        years, end = _years(prod, args)
        todo = [y for y in years if args.force or y == end.year or not already_done(NAME, _chunk(prod, y))]
        if not todo:
            continue
        cov = coverage(cm, ds_id, user, pwd)
        for y in todo:
            name = _chunk(prod, y)
            a, b = pd.Timestamp(f"{y}-01-01"), min(pd.Timestamp(f"{y}-12-31 23:59:59"), pd.Timestamp(end) + pd.Timedelta("23:59:59"))
            if cov:
                c0, c1 = (c.tz_localize(None) if c.tzinfo else c for c in cov)
                if b < c0 or a > c1:   # outside the product's coverage
                    if y != end.year:
                        mark_empty(NAME, name)
                    continue
                a, b = max(a, c0), min(b, c1)
            kw = dict(dataset_id=ds_id, variables=vars_, start_datetime=a.strftime("%Y-%m-%dT%H:%M:%S"),
                      end_datetime=b.strftime("%Y-%m-%dT%H:%M:%S"), output_directory=str(out),
                      output_filename=f"{name}.nc", overwrite=True, **BOX)
            if depth:
                kw.update(minimum_depth=depth[0], maximum_depth=depth[1])
            if user:
                kw.update(username=user, password=pwd)
            log.info("CMEMS %s %s..%s", prod, a.date(), b.date())
            note_request({"api": "copernicusmarine.subset", "dataset": ds_id,
                          "request": {k: v for k, v in kw.items() if k not in
                                      ("username", "password", "output_directory", "output_filename", "overwrite")}})
            try:
                cm.subset(**kw)
                record_retrieval(NAME, out / f"{name}.nc", chunk=f"{name}.nc", dataset=ds_id)
            except Exception as e:
                log.error("CMEMS %s %d: %s", prod, y, str(e)[:300])
                continue
            df, meta = to_tidy(out / f"{name}.nc", prod)
            if df.empty:
                if y != end.year:
                    mark_empty(NAME, name)
                continue
            save_frame(df, NAME, name)
            write_series_meta(NAME, meta)
            log.info("CMEMS %s %d: %s rows, %d series", prod, y, f"{len(df):,}", df["series_id"].nunique())
