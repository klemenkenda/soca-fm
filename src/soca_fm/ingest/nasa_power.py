"""NASA POWER — daily point series (MERRA-2 meteorology + CERES radiation), no auth.

  https://power.larc.nasa.gov/api/temporal/daily/point?parameters=..&community=AG
     &longitude=&latitude=&start=YYYYMMDD&end=YYYYMMDD&format=JSON
Coarse (~0.5°) but long (1981→) and gap-free; ≤20 parameters per call. Fill value -999.
Time is local solar time (daily). License: free, attribution (NASA LaRC POWER).
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from .common import (current_end, RateLimiter, already_done, get_session, parse_date, save_frame,
                     write_series_meta, yesterday)
from .geo import resolve_points

NAME = "nasa_power"
DOMAIN = "meteo"
DESCRIPTION = "NASA POWER daily point meteorology & solar radiation (1981→)"
AUTH = None
PROVENANCE = dict(
    publisher="NASA Langley Research Center, POWER project",
    landing="https://power.larc.nasa.gov/",
    endpoints=["https://power.larc.nasa.gov/api/temporal/daily/point"],
    docs="https://power.larc.nasa.gov/docs/",
    licence="NASA open data, no use restrictions; acknowledge NASA",
    licence_short="NASA open data",
    licence_url="https://power.larc.nasa.gov/docs/referencing/",
    attribution="The data was obtained from the National Aeronautics and Space Administration (NASA) Langley "
                "Research Center's Prediction Of Worldwide Energy Resources (POWER) project funded through the "
                "NASA Earth Science Division. Data reference: 'The data was obtained from the POWER Project's "
                "Daily <version> version on <YYYY/MM/DD>' (access dates: provenance records).",
    checked="2026-12-19",
)

API = "https://power.larc.nasa.gov/api/temporal/daily/point"
PARAMS = "T2M,T2M_MAX,T2M_MIN,PRECTOTCORR,RH2M,WS2M,PS,ALLSKY_SFC_SW_DWN,CLRSKY_SFC_SW_DWN,GWETROOT,GWETTOP,EVPTRNS"


def add_arguments(p):
    p.add_argument("--points", default="towns,regions")
    p.add_argument("--start", default="1981-01-01")
    p.add_argument("--end", default=None)
    p.add_argument("--params", default=PARAMS)
    p.add_argument("--force", action="store_true")


def run(args):
    sess, lim = get_session(), RateLimiter(1.0)
    start, end = parse_date(args.start), parse_date(args.end, yesterday())
    end = end if args.end else current_end(NAME, "daily_", end)
    for pt in resolve_points(args.points):
        name = f"daily_{pt.id}_{start:%Y%m%d}_{end:%Y%m%d}"
        if already_done(NAME, name) and not args.force:
            continue
        with lim:
            r = sess.get(API, params={"parameters": args.params, "community": "AG",
                                      "longitude": pt.lon, "latitude": pt.lat,
                                      "start": f"{start:%Y%m%d}", "end": f"{end:%Y%m%d}",
                                      "format": "JSON"}, timeout=300)
        r.raise_for_status()
        js = r.json()
        rows = []
        for var, series in js["properties"]["parameter"].items():
            for k, v in series.items():
                rows.append((f"power:{pt.id}:{var}", pd.Timestamp(k), None if v == -999 else v))
        df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
        save_frame(df, NAME, name)
        units = {k: v.get("units") for k, v in js.get("parameters", {}).items()}
        write_series_meta(NAME, [
            {"series_id": sid, "domain": DOMAIN, "point_id": pt.id, "point_name": pt.name,
             "lat": pt.lat, "lon": pt.lon, "variable": sid.split(":")[-1],
             "unit": units.get(sid.split(":")[-1]), "freq": "1D"} for sid in df["series_id"].unique()])


def progress(args) -> tuple[int, int]:
    """(chunks done, chunks planned) for a run with these arguments — read by the dashboard.
    Mirrors the chunk naming of run(); touches only the local archive."""
    from .common import already_done as _done
    start, end = parse_date(args.start), parse_date(args.end, yesterday())
    end = end if args.end else current_end(NAME, "daily_", end)
    names = [f"daily_{pt.id}_{start:%Y%m%d}_{end:%Y%m%d}" for pt in resolve_points(args.points)]
    return sum(_done(NAME, n) for n in names), len(names)
