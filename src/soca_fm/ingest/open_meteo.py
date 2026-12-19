"""Open-Meteo APIs — point time series for Slovenian locations, no key.

api       endpoint                                              content
archive   archive-api.open-meteo.com/v1/archive                 ERA5 (1940→) / ERA5-Land (1950→), hourly, ~5-day lag
aq        air-quality-api.open-meteo.com/v1/air-quality         CAMS Europe (~0.1°, 2013-06→): PM, NO2, O3, pollen, …
prevruns  previous-runs-api.open-meteo.com/v1/forecast          ARCHIVED FORECASTS: <var>_previous_day1..7 = value as
                                                                forecast N days before (ECMWF IFS/ICON from 2024,
                                                                GFS earlier) → leakage-free known-future covariates
histfc    historical-forecast-api.open-meteo.com/v1/forecast    stitched first hours of successive runs (≈ analysis,
                                                                NOT fixed-lead forecasts; use prevruns for covariates)

Points: geo.resolve_points (towns, region centroids, grid). Several coordinates
are sent per request (comma-separated); requests are chunked by year.
Limits (free): 600 calls/min, 5k/h, 10k/day; a request counts as several calls
with many locations/variables/weeks. License: data CC BY 4.0; the free API is
NON-COMMERCIAL only (commercial: paid key → OPEN_METEO_API_KEY, customer-* hosts).
"""
from __future__ import annotations

import datetime as dt
import logging
import time

import pandas as pd

from .common import (RateLimiter, already_done, chunk_dates, chunk_years, get_secret, get_session,
                     parse_date, save_frame, write_series_meta, yesterday)
from .geo import resolve_points

NAME = "open_meteo"
DOMAIN = "meteo"
DESCRIPTION = "Open-Meteo: ERA5/ERA5-Land point reanalysis, CAMS Europe AQ, archived NWP forecasts (previous runs)"
AUTH = None  # optional OPEN_METEO_API_KEY for commercial use
PROVENANCE = dict(
    publisher="Open-Meteo (P. Zippenfenig); models: ECMWF ERA5/ERA5-Land (Copernicus C3S), CAMS Europe, ECMWF IFS, "
              "DWD ICON",
    landing="https://open-meteo.com/",
    endpoints=["https://archive-api.open-meteo.com/v1/archive",
               "https://air-quality-api.open-meteo.com/v1/air-quality",
               "https://previous-runs-api.open-meteo.com/v1/forecast",
               "https://historical-forecast-api.open-meteo.com/v1/forecast"],
    docs="https://open-meteo.com/en/docs",
    licence="data CC BY 4.0; the free API is for non-commercial use only (D-009)",
    licence_short="CC BY 4.0 data; free API non-commercial",
    licence_url="https://open-meteo.com/en/terms",
    attribution="Weather data by Open-Meteo.com (CC BY 4.0)",
    citations=["Zippenfenig, P. (2024). Open-Meteo.com Weather API. Zenodo. https://doi.org/10.5281/zenodo.7970649",
               "Hersbach, H. et al. (2020). The ERA5 global reanalysis. Q. J. R. Meteorol. Soc. "
               "https://doi.org/10.1002/qj.3803",
               "Muñoz-Sabater, J. et al. (2021). ERA5-Land: a state-of-the-art global reanalysis dataset for land "
               "applications. Earth Syst. Sci. Data. https://doi.org/10.5194/essd-13-4349-2021"],
    watch=["non-commercial only: free Open-Meteo API (data itself CC BY 4.0)"],
    checked="2026-12-19",
)

HOSTS = {
    "archive": "archive-api.open-meteo.com/v1/archive",
    "aq": "air-quality-api.open-meteo.com/v1/air-quality",
    "prevruns": "previous-runs-api.open-meteo.com/v1/forecast",
    "histfc": "historical-forecast-api.open-meteo.com/v1/forecast",
}
DEFAULT_VARS = {
    # ≤10 variables keeps each request at weight 1 per location per 2 weeks (quota!)
    "archive": "temperature_2m,relative_humidity_2m,precipitation,snow_depth,surface_pressure,"
               "cloud_cover,wind_speed_10m,shortwave_radiation,soil_moisture_0_to_7cm,soil_moisture_28_to_100cm",
    "aq": "pm10,pm2_5,nitrogen_dioxide,ozone,sulphur_dioxide,carbon_monoxide,ammonia,dust,"
          "aerosol_optical_depth,alder_pollen,birch_pollen,grass_pollen,ragweed_pollen",
    "prevruns": "temperature_2m,precipitation,wind_speed_10m,shortwave_radiation",
    "histfc": "temperature_2m,precipitation,wind_speed_10m,relative_humidity_2m,shortwave_radiation,"
              "boundary_layer_height",
}
DEFAULT_MODELS = {"archive": "era5_land", "aq": "cams_europe", "prevruns": "ecmwf_ifs025",
                  "histfc": "ecmwf_ifs025"}
DEFAULT_START = {"archive": "1950-01-01", "aq": "2013-06-01", "prevruns": "2024-01-01",
                 "histfc": "2022-01-01"}
log = logging.getLogger(__name__)


def build_params(api: str, pts, a: dt.date, b: dt.date, variables: str, models: str,
                 prev_days: int) -> dict:
    hourly = variables.split(",")
    if api == "prevruns":  # lead days only (day0 ≈ analysis, not needed as a forecast)
        hourly = [f"{v}_previous_day{d}" for v in hourly for d in prev_days]
    p = {"latitude": ",".join(str(x.lat) for x in pts),
         "longitude": ",".join(str(x.lon) for x in pts),
         "start_date": a.isoformat(), "end_date": b.isoformat(),
         "hourly": ",".join(hourly), "timezone": "GMT"}
    if api == "aq":
        p["domains"] = models
    elif models:
        p["models"] = models
    return p


def parse(js, pts, api: str) -> pd.DataFrame:
    objs = js if isinstance(js, list) else [js]
    frames = []
    for pt, o in zip(pts, objs):
        h = o.get("hourly", {})
        if "time" not in h:
            continue
        ts = pd.to_datetime(h["time"], utc=True)
        for var, vals in h.items():
            if var == "time":
                continue
            frames.append(pd.DataFrame({"series_id": f"om:{api}:{pt.id}:{var}", "timestamp": ts,
                                        "value": vals}))
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True).dropna(subset=["value"])


def add_arguments(p):
    p.add_argument("--api", default="archive", choices=list(HOSTS))
    p.add_argument("--points", default="towns,regions", help="towns | regions | grid:0.25 | all (comma-combinable)")
    p.add_argument("--start", default=None)
    p.add_argument("--end", default=None)
    p.add_argument("--vars", default=None)
    p.add_argument("--models", default=None, help="e.g. era5_land, era5, ecmwf_ifs025,icon_eu, cams_europe")
    p.add_argument("--prev-days", default="1,2,3,5,7", help="prevruns: lead days (comma list, 1..7)")
    p.add_argument("--no-wait", action="store_true", help="stop on quota (429) instead of waiting for reset")
    p.add_argument("--batch", type=int, default=10, help="locations per request")
    p.add_argument("--force", action="store_true")


def run(args):
    api = args.api
    start = parse_date(args.start or DEFAULT_START[api])
    end = parse_date(args.end, yesterday() if api != "archive" else dt.date.today() - dt.timedelta(days=6))
    variables = args.vars or DEFAULT_VARS[api]
    models = args.models if args.models is not None else DEFAULT_MODELS[api]
    key = get_secret("OPEN_METEO_API_KEY", required=False)
    host = ("https://customer-" if key else "https://") + HOSTS[api]
    pts = resolve_points(args.points)
    # forecast APIs expand each variable into many lead-time columns → smaller chunks
    heavy = api in ("prevruns", "histfc")
    chunks = (list(chunk_dates(start, end, 31)) if heavy else list(chunk_years(start, end)))
    batch_size = min(args.batch, 5) if heavy else args.batch
    sess, lim = get_session(retry_429=False), RateLimiter(1.0 if not key else 0.1)
    for i in range(0, len(pts), batch_size):
        batch = pts[i:i + batch_size]
        for a, b in chunks:
            span = batch[0].id if len(batch) == 1 else f"{batch[0].id}-{batch[-1].id}"
            name = f"{api}_{models.replace(',', '+')}_{span}_" + (f"{a:%Y%m}" if heavy else f"{a.year}")
            if already_done(NAME, name) and not args.force:
                continue
            params = build_params(api, batch, a, b, variables, models,
                                  [int(x) for x in str(args.prev_days).split(",")])
            if key:
                params["apikey"] = key
            with lim:
                r = None
                while True:
                    try:
                        r = sess.get(host, params=params, timeout=600)
                    except Exception as e:  # timeouts after retries: skip chunk, resume later
                        log.error("%s %s %s: %s", api, span, a, e)
                        break
                    if r.status_code != 429 or args.no_wait:
                        break
                    wait = min(int(r.headers.get("Retry-After", 900) or 900), 3700)
                    log.warning("Open-Meteo quota: %s — waiting %d s", r.text[:100], wait)
                    time.sleep(wait + 5)
                if r is None:
                    continue
            if r.status_code == 400:
                log.error("%s %s: %s", api, a.year, r.text[:300])
                continue
            if r.status_code == 429:  # minutely/hourly/daily quota exhausted
                log.error("Open-Meteo quota exhausted (%s); stopping — re-run later to resume",
                          r.text[:200])
                return
            r.raise_for_status()
            df = parse(r.json(), batch, api)
            save_frame(df, NAME, name)
            if not df.empty:
                pmap = {p.id: p for p in batch}
                write_series_meta(NAME, [
                    {"series_id": sid, "domain": "aq" if api == "aq" else "meteo", "api": api,
                     "models": models, "point_id": sid.split(":")[2], "point_name": pmap[sid.split(":")[2]].name,
                     "lat": pmap[sid.split(":")[2]].lat, "lon": pmap[sid.split(":")[2]].lon,
                     "variable": sid.split(":")[3], "freq": "1h",
                     "covariate_type": "known_future" if api == "prevruns" and "previous_day" in sid
                     else "past"}
                    for sid in df["series_id"].unique()])


def progress(args) -> tuple[int, int]:
    """(chunks done, chunks planned) for a run with these arguments — read by the dashboard.
    Mirrors the chunk naming of run(); touches only the local archive."""
    from .common import already_done as _done
    api = args.api
    start = parse_date(args.start or DEFAULT_START[api])
    end = parse_date(args.end, yesterday() if api != "archive" else dt.date.today() - dt.timedelta(days=6))
    models = args.models if args.models is not None else DEFAULT_MODELS[api]
    pts = resolve_points(args.points)
    heavy = api in ("prevruns", "histfc")
    chunks = (list(chunk_dates(start, end, 31)) if heavy else list(chunk_years(start, end)))
    bs = min(args.batch, 5) if heavy else args.batch
    names = []
    for i in range(0, len(pts), bs):
        batch = pts[i:i + bs]
        span = batch[0].id if len(batch) == 1 else f"{batch[0].id}-{batch[-1].id}"
        names += [f"{api}_{models.replace(',', '+')}_{span}_" + (f"{a:%Y%m}" if heavy else f"{a.year}")
                  for a, b in chunks]
    return sum(_done(NAME, n) for n in names), len(names)
