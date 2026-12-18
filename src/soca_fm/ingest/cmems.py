"""Copernicus Marine (CMEMS) — northern Adriatic near Koper/Piran.

Requires ``pip install copernicusmarine`` (extra: soca-fm[marine]) and a free
account: COPERNICUSMARINE_SERVICE_USERNAME / COPERNICUSMARINE_SERVICE_PASSWORD
(env or configs/secrets.env), or a prior ``copernicusmarine login``.

Products (Mediterranean, 4.2 km model / L4 obs):
  sst_rep    cmems_SST_MED_SST_L4_REP_OBSERVATIONS_010_021   SST L4 reprocessed, daily
  sst_nrt    cmems_obs-sst_med_phy_nrt_l4-0.063deg_P1D-m     SST L4 NRT, daily
  ssh_my     cmems_mod_med_phy-ssh_my_4.2km_PT1H-m           sea-surface height reanalysis, hourly
  temp_my    cmems_mod_med_phy-temp_my_4.2km_P1D-m           temperature reanalysis, daily
  wav_my     cmems_mod_med_wav_my_4.2km_PT1H-i               waves reanalysis, hourly
  ssh_anfc   cmems_mod_med_phy-ssh_anfc_4.2km_PT15M-i        SSH analysis/forecast, 15-min
Subsets are written as NetCDF under raw/cmems/files/ (box 13.3–13.8E, 45.4–45.7N).
The in-situ Koper tide gauge is also in ARSO hydro (station 9350).
"""
from __future__ import annotations

import logging

from .common import get_secret, parse_date, source_dir, yesterday

NAME = "cmems"
DOMAIN = "marine"
DESCRIPTION = "Copernicus Marine Adriatic subsets near Koper: SST, sea level, waves (reanalysis + NRT)"
AUTH = "COPERNICUSMARINE_SERVICE_USERNAME / COPERNICUSMARINE_SERVICE_PASSWORD"

BOX = dict(minimum_longitude=13.3, maximum_longitude=13.8, minimum_latitude=45.4, maximum_latitude=45.7)
PRODUCTS = {
    "sst_rep": ("cmems_SST_MED_SST_L4_REP_OBSERVATIONS_010_021", ["analysed_sst"], "1982-01-01", None),
    "sst_nrt": ("cmems_obs-sst_med_phy_nrt_l4-0.063deg_P1D-m", ["analysed_sst"], "2008-01-01", None),
    "ssh_my": ("cmems_mod_med_phy-ssh_my_4.2km_PT1H-m", ["zos"], "1987-01-01", None),
    "temp_my": ("cmems_mod_med_phy-temp_my_4.2km_P1D-m", ["thetao"], "1987-01-01", (0, 5)),
    "wav_my": ("cmems_mod_med_wav_my_4.2km_PT1H-i", ["VHM0", "VMDR", "VTM10"], "1993-01-01", None),
    "ssh_anfc": ("cmems_mod_med_phy-ssh_anfc_4.2km_PT15M-i", ["zos"], "2023-01-01", None),
}
log = logging.getLogger(__name__)


def add_arguments(p):
    p.add_argument("--products", default="sst_rep,ssh_my,wav_my")
    p.add_argument("--start", default=None)
    p.add_argument("--end", default=None)


def run(args):
    import copernicusmarine as cm  # optional dependency
    user = get_secret("COPERNICUSMARINE_SERVICE_USERNAME", required=False)
    pwd = get_secret("COPERNICUSMARINE_SERVICE_PASSWORD", required=False)
    out = source_dir(NAME) / "files"
    out.mkdir(parents=True, exist_ok=True)
    for prod in args.products.split(","):
        ds, vars_, dstart, depth = PRODUCTS[prod]
        start, end = parse_date(args.start or dstart), parse_date(args.end, yesterday())
        kw = dict(dataset_id=ds, variables=vars_, start_datetime=f"{start}T00:00:00",
                  end_datetime=f"{end}T23:59:59", output_directory=str(out),
                  output_filename=f"{prod}_{start:%Y%m%d}_{end:%Y%m%d}.nc", **BOX)
        if depth:
            kw.update(minimum_depth=depth[0], maximum_depth=depth[1])
        if user:
            kw.update(username=user, password=pwd)
        log.info("CMEMS %s %s..%s", ds, start, end)
        cm.subset(**kw)
