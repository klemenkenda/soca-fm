"""Bulk download orchestrator: run many sources as parallel *lanes*.

Each lane is a sequence of ingest commands run one after another (so one API
host is never hit by two of our processes at once); lanes run in parallel as
subprocesses. Every command is resumable, so re-running a profile continues
where it stopped. Logs: <DATA_DIR>/logs/bulk_<profile>_<lane>_<timestamp>.log

  python -m soca_fm.ingest bulk --profile noauth          # everything without credentials
  python -m soca_fm.ingest bulk --profile noauth --dry-run
  python -m soca_fm.ingest bulk --profile credentials     # needs configs/secrets.env
"""
from __future__ import annotations

import datetime as dt
import logging
import subprocess
import sys
import time

from .common import DATA_DIR

NAME = "bulk"
DOMAIN = "meta"
DESCRIPTION = "Run a download profile (parallel lanes of ingest commands, resumable, logged)"
AUTH = None

PROFILES: dict[str, dict[str, list[str]]] = {
    "noauth": {
        # meteo: WebMet backend is slow (≤1 month/request for 10-min data)
        "arso_meteo": [
            # recent years of everything first, then back in time (each command also runs newest first)
            "arso_meteo --dataset daily --station-types 3",          # 48 main stations 1948→
            "arso_meteo --dataset halfhourly --start 2015-01-01",
            "arso_meteo --dataset daily --station-types 1,2 --start 2015-01-01",   # ~1400 clim./precip. stations
            "arso_meteo --dataset halfhourly --start 1991-01-01 --end 2014-12-31",
            "arso_meteo --dataset daily --station-types 1,2 --end 2014-12-31",
            "arso_meteo --dataset monthly",
        ],
        "arso_hydro": [
            "arso_hydro --mode archive",
            "arso_hydro --mode recent",
            "arso_live --feeds aq,meteo,hydro",
        ],
        "nib_buoy": ["nib_buoy"],   # NIB buoy Vida, 30-min 2008→ (separate host)
        "eea_aq": ["eea_aq --datasets 1,2,3"],
        "open_meteo": [  # free tier ≈10k weighted calls/day → most valuable first
            "open_meteo --api prevruns --points towns,regions",
            "open_meteo --api aq --points towns,regions",
            "open_meteo --api archive --points towns --start 2000-01-01",
            "open_meteo --api archive --points regions --start 2000-01-01",
        ],
        "stats_energy": [
            "calendar --official --school",
            "energy_charts",
            "eles --what grid,lines", "eles_slovenija", "elektro_ljubljana",
            "radioaktivnost", "sensor_community",
            "borzen",
            "entsog",
            "jao",
            "sistat",
            "eurostat",
            "traffic --what pldp,bikes",
            "goriva --what history,wob,snapshot",   # served by the standalone goriva loop on sentinel
            "seismic",
            "police_accidents",
            "static --layers nuts,lau,dem,hydrobasins,hydrorivers,eobs_elev",
        ],
        "nasa": [
            "nasa_power --points towns,regions",
            "modis_ornl --points towns,regions",
        ],
        "published": [
            "published --datasets core",
            "published --datasets grassland_mowing,greendatai_water,pm_exposure_ljubljana",
            "published --convert --datasets core",
            "eobs",
        ],
        "ecmwf": ["ecmwf_opendata --hours 0 --params 2t,tp,10u,10v,msl,ssrd,tcc "
                  "--steps 0,6,12,18,24,30,36,42,48,54,60,66,72,84,96,120,144,168,192,216,240"],
    },
    "credentials": {
        # CDS queues each request; separate lanes keep point series, flood grids and CAMS moving in parallel
        "cds_points": [
            "copernicus_cds --product era5land_ts --points towns,regions",
            "copernicus_cds --product era5_ts --points towns,regions",
            "copernicus_cds --product cams_solar_ts --points towns,regions",
        ],
        "cds_floods": [
            "copernicus_cds --product glofas_historical",
            "copernicus_cds --product efas_historical",
            "copernicus_cds --product efas_forecast",
        ],
        "cds_cams": ["copernicus_cds --product cams_eu_forecast"],
        "entsoe": ["entsoe"],
        "entsoe_market": ["entsoe --queries generation_forecast_da,wind_solar_forecast_id,wind_solar_forecast_current,"
                          "net_position_da,ntc,outages,balancing,reserves"],   # on sentinel: --queries all, daily
        "entsoe_units": ["entsoe --queries gen_units"],   # A73: one request per day, ~4400 requests
        "gie": ["gie"],
        "eumetsat": ["lightning"],
        "cdse": ["cdse_stats"],
        "cmems": ["cmems"],
        # Earth Engine: MODIS and Sentinel-1/5P zonal statistics (separate lanes, separate quotas)
        "gee_modis": ["gee --products mod13q1,mod11a1,mcd15a3h,mod16a2,mod17a2h,mod10a1"],
        "gee_sentinel": ["gee --products s5p_no2,s5p_co,s1,s5p_o3,s5p_aer,s5p_so2,s5p_hcho"],
        "eo_sites": ["eo_sites"],   # land-use patches: S2, S1, Landsat (after gee: same compute quota)
    },
    "daily": {  # short-window feeds that must be captured regularly
        "live": ["arso_live --feeds aq,meteo,hydro", "arso_hydro --mode recent",
                 "eea_aq --datasets 1", "goriva --what history,snapshot", "eles", "eles_slovenija", "radioaktivnost", "sensor_community", "borzen", "entsog",
                 "arso_potresi",   # 30-day earthquake feed: our archive exists only if this runs
                 "jao", "plants_live", "nib_buoy --start-year %d" % dt.date.today().year],
    },
}
log = logging.getLogger(__name__)


def add_arguments(p):
    p.add_argument("--profile", default="noauth", choices=list(PROFILES))
    p.add_argument("--lanes", default=None, help="comma-separated subset of lanes")
    p.add_argument("--dry-run", action="store_true")


def run(args):
    lanes = PROFILES[args.profile]
    if args.lanes:
        lanes = {k: v for k, v in lanes.items() if k in args.lanes.split(",")}
    stamp = dt.datetime.now().strftime("%Y%m%dT%H%M")
    logdir = DATA_DIR / "logs"
    logdir.mkdir(parents=True, exist_ok=True)
    if args.dry_run:
        for lane, cmds in lanes.items():
            print(f"[{lane}]")
            for c in cmds:
                print(f"  python -m soca_fm.ingest {c}")
        return
    # each lane = one child python that runs its commands sequentially
    procs = {}
    for lane, cmds in lanes.items():
        script = ";".join(
            f"import subprocess,sys; r=subprocess.run([sys.executable,'-X','utf8','-m','soca_fm.ingest',*{c.split()!r}]);"
            f"print('### exit', r.returncode, {c!r}, flush=True)" for c in cmds)
        f = open(logdir / f"bulk_{args.profile}_{lane}_{stamp}.log", "w", encoding="utf-8")
        procs[lane] = (subprocess.Popen([sys.executable, "-X", "utf8", "-c", script],
                                        stdout=f, stderr=subprocess.STDOUT), f)
        log.info("lane %s started (%d commands) → %s", lane, len(cmds), f.name)
    while procs:
        time.sleep(30)
        for lane in [k for k, (p, _) in procs.items() if p.poll() is not None]:
            p, f = procs.pop(lane)
            f.close()
            log.info("lane %s finished (exit %s)", lane, p.returncode)
