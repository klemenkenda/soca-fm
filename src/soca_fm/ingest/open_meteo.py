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

import contextlib
import dataclasses
import datetime as dt
import logging

import pandas as pd

from . import recent
from .chunks import Chunk, StopRun, run_chunks
from .common import RateLimiter, chunk_dates, chunk_years, get_secret, get_session, parse_date, write_series_meta
from .contract import Alias, Connector, Download, Opt, Options, Product
from .geo import resolve_points
from .http import fetch
from .meta import SeriesMeta

NAME = "open_meteo"
DOMAIN = "meteo"
DESCRIPTION = "Open-Meteo: ERA5/ERA5-Land point reanalysis, CAMS Europe AQ, archived NWP forecasts (previous runs)"
AUTH = None  # optional OPEN_METEO_API_KEY for commercial use
PROVENANCE = dict(
    publisher="Open-Meteo (P. Zippenfenig); models: ECMWF ERA5/ERA5-Land (Copernicus C3S), CAMS Europe, ECMWF IFS, "
    "DWD ICON",
    landing="https://open-meteo.com/",
    endpoints=[
        "https://archive-api.open-meteo.com/v1/archive",
        "https://air-quality-api.open-meteo.com/v1/air-quality",
        "https://previous-runs-api.open-meteo.com/v1/forecast",
        "https://historical-forecast-api.open-meteo.com/v1/forecast",
    ],
    docs="https://open-meteo.com/en/docs",
    licence="non-commercial use only for the free API: the data themselves are CC BY 4.0 (D-009)",
    licence_short="CC BY 4.0 data; free API non-commercial",
    licence_url="https://open-meteo.com/en/terms",
    attribution="Weather data by Open-Meteo.com (CC BY 4.0)",
    citations=[
        "Zippenfenig, P. (2024). Open-Meteo.com Weather API. Zenodo. https://doi.org/10.5281/zenodo.7970649",
        "Hersbach, H. et al. (2020). The ERA5 global reanalysis. Q. J. R. Meteorol. Soc. "
        "https://doi.org/10.1002/qj.3803",
        "Muñoz-Sabater, J. et al. (2021). ERA5-Land: a state-of-the-art global reanalysis dataset for land "
        "applications. Earth Syst. Sci. Data. https://doi.org/10.5194/essd-13-4349-2021",
    ],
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
DEFAULT_MODELS = {"archive": "era5_land", "aq": "cams_europe", "prevruns": "ecmwf_ifs025", "histfc": "ecmwf_ifs025"}
DEFAULT_START = {"archive": "1950-01-01", "aq": "2013-06-01", "prevruns": "2024-01-01", "histfc": "2022-01-01"}
# The last window of a plan that reaches the present is open (the provider adds to it). It is asked for
# once and not again: a refresh costs quota (D-009 and the daily limit). The product ``recent`` (monthly,
# D-188) asks for the new days of the running year, of ``archive`` and ``aq``.
REFRESH_OPEN = dt.timedelta(days=36500)
SETTLE = dt.timedelta(days=7)  # as long as a window is open (``plan``); the archive is five days behind
RECENT = (("archive", "towns"), ("archive", "regions"), ("aq", "towns,regions"))  # as in the download queue
BACK = {"archive": 100, "aq": 10}  # days before our newest that are asked for again: ERA5 is final after months
QUIET = 62  # days without a newer value before the job reports it: two runs that brought nothing
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        *(Product(api, mode="backfill") for api in HOSTS),  # one product per API
        Product(
            "recent",
            mode="periodic",
            every=dt.timedelta(days=30),
            job="open_meteo_recent",
            args="recent",
            title="Open-Meteo: new days of the reanalysis and of air quality",
            at="7 13:00",
            timeout=dt.timedelta(hours=3),
            late=dt.timedelta(days=35),
            chunked=False,
        ),
    ],
    default=("archive",),
    options=[
        Opt("--points", default="towns,regions", help="towns | regions | grid:0.25 | all (comma-combinable)"),
        Opt("--vars"),
        Opt("--models", help="e.g. era5_land, era5, ecmwf_ifs025,icon_eu, cams_europe"),
        Opt("--prev-days", default="1,2,3,5,7", help="prevruns: lead days (comma list, 1..7)"),
        Opt("--no-wait", action="store_true", help="stop on quota (429) instead of waiting for reset"),
        Opt("--batch", type=int, default=10, help="locations per request"),
    ],
    aliases=[Alias("--api", to="product")],
    # the commands of the scheduler's download queue
    downloads=[
        Download("--api prevruns --points towns,regions", queue="noauth:open_meteo"),
        Download("--api aq --points towns,regions", queue="noauth:open_meteo"),
        Download("--api archive --points towns --start 2000-01-01", queue="noauth:open_meteo"),
        Download("--api archive --points regions --start 2000-01-01", queue="noauth:open_meteo"),
    ],
)


def build_params(api: str, pts, a: dt.date, b: dt.date, variables: str, models: str, prev_days: int) -> dict:
    hourly = variables.split(",")
    if api == "prevruns":  # lead days only (day0 ≈ analysis, not needed as a forecast)
        hourly = [f"{v}_previous_day{d}" for v in hourly for d in prev_days]
    p = {
        "latitude": ",".join(str(x.lat) for x in pts),
        "longitude": ",".join(str(x.lon) for x in pts),
        "start_date": a.isoformat(),
        "end_date": b.isoformat(),
        "hourly": ",".join(hourly),
        "timezone": "GMT",
    }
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
            frames.append(pd.DataFrame({"series_id": f"om:{api}:{pt.id}:{var}", "timestamp": ts, "value": vals}))
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True).dropna(subset=["value"])


def plan(product: str, opts: Options) -> list[Chunk]:
    """Per batch of points, per window (a year; for the forecast APIs 31 days counted from the start):
    ``<api>_<models>_<first>-<last point>_<year or year+month of the window's start>``. Names hold no
    end date. The last window is open when the plan reaches the present."""
    api = product
    start = opts.start or parse_date(DEFAULT_START[api])
    end = opts.end or (opts.today - dt.timedelta(days=1) if api != "archive" else opts.today - dt.timedelta(days=6))
    models = opts.models if opts.models is not None else DEFAULT_MODELS[api]
    pts = resolve_points(opts.get("points", "towns,regions"))
    heavy = api in ("prevruns", "histfc")  # forecast APIs expand each variable into many lead-time columns
    windows = list(chunk_dates(start, end, 31)) if heavy else list(chunk_years(start, end))
    size = min(opts.batch, 5) if heavy else opts.batch
    out = []
    for i in range(0, len(pts), size):
        batch = pts[i : i + size]
        span = batch[0].id if len(batch) == 1 else f"{batch[0].id}-{batch[-1].id}"
        for k, (a, b) in enumerate(windows):
            name = f"{api}_{models.replace(',', '+')}_{span}_" + (f"{a:%Y%m}" if heavy else f"{a.year}")
            out.append(
                Chunk(
                    name, a, b, k == len(windows) - 1 and b >= opts.today - dt.timedelta(days=7), batch, settle=SETTLE
                )
            )
    return out


def run(product: str, opts: Options) -> list[str]:
    if product != "recent":
        return _run(product, plan(product, opts), opts, REFRESH_OPEN)
    todo = []
    for api, points in RECENT:
        o = dataclasses.replace(opts, start=None, extra={**opts.extra, "points": points, "no_wait": True})
        todo.append((api, [c for c in plan(api, o) if c.open], o))

    def work() -> list[str]:
        written: list[str] = []
        failed: list[str] = []
        for api, chunks, o in todo:
            written += _run(api, chunks, o, recent.MONTHLY, failed)
        return recent.all_came(failed, written)

    def latest():
        return {k: recent.newest(NAME, [c.name for api, cs, _ in todo if api == k for c in cs]) for k in BACK}

    return recent.watched(
        NAME, "open_meteo_recent", opts, work, latest=latest, quiet=dict.fromkeys(BACK, QUIET), again=28
    )


def _run(
    api: str, chunks: list[Chunk], opts: Options, refresh: dt.timedelta, failed: list[str] | None = None
) -> list[str]:
    """``failed``: only the new days of open parts are asked for, and what fails is noted there."""
    variables = opts.vars or DEFAULT_VARS[api]
    models = opts.models if opts.models is not None else DEFAULT_MODELS[api]
    prev_days = [int(x) for x in str(opts.prev_days).split(",")]
    key = get_secret("OPEN_METEO_API_KEY", required=False)
    host = ("https://customer-" if key else "https://") + HOSTS[api]
    sess, lim = get_session(retry_429=False), RateLimiter(1.0 if not key else 0.1)

    def quota_wait(r):
        """A 429 means a quota window: wait for its reset (Retry-After, at most an hour) and ask again."""
        if r.status_code != 429 or opts.no_wait:
            return None
        wait = min(int(r.headers.get("Retry-After", 900) or 900), 3700)
        log.warning("Open-Meteo quota: %s — waiting %d s", r.text[:100], wait)
        return wait + 5

    def fetch_one(c: Chunk):
        have = recent.held(NAME, c, opts) if failed is not None else None
        first = c.start if have is None else recent.since(c, have, BACK[api])
        params = build_params(api, c.item, first, c.end, variables, models, prev_days)
        if key:
            params["apikey"] = key
        # one try: a timeout is a failed chunk, resumed later; the waits for the quota are not tries
        r = fetch(
            sess,
            host,
            params=params,
            timeout=600,
            attempts=1,
            retry_on=(),
            quota_wait=quota_wait,
            max_quota_waits=10**9,
            limiter=lim,
        )
        if r.status_code == 429:  # minutely/hourly/daily quota exhausted (or --no-wait)
            log.error("Open-Meteo quota exhausted (%s); stopping — re-run later to resume", r.text[:200])
            if failed is not None:  # the quota of a day: the job goes on the next day
                failed.append(f"{c.name}: quota exhausted")
            raise StopRun("quota exhausted")
        if r.status_code != 200:  # the message, not the address: it carries the key
            raise RuntimeError(f"HTTP {r.status_code} from {HOSTS[api]}: {r.text[:300]}")
        return recent.joined(have, parse(r.json(), c.item, api), first)

    def after(c: Chunk, df):
        pmap = {p.id: p for p in c.item}
        write_series_meta(
            NAME,
            [
                SeriesMeta(
                    sid,
                    domain="aq" if api == "aq" else "meteo",
                    station_id=sid.split(":")[2],
                    station_name=pmap[sid.split(":")[2]].name,
                    lat=pmap[sid.split(":")[2]].lat,
                    lon=pmap[sid.split(":")[2]].lon,
                    variable=sid.split(":")[3],
                    period="1 hour",
                    time_source="feed",
                    aliases={"point_id": "station_id", "point_name": "station_name"},
                    extra={
                        "api": api,
                        "models": models,
                        "freq": "1h",
                        "covariate_type": "known_future" if api == "prevruns" and "previous_day" in sid else "past",
                    },
                )
                for sid in df["series_id"].unique()
            ],
        )

    if failed is None:
        return run_chunks(NAME, chunks, fetch_one, opts, refresh_open_after=refresh, after=after)
    with contextlib.suppress(RuntimeError):  # nothing at all came: ``failed`` says so
        return run_chunks(NAME, chunks, recent.counted(fetch_one, failed), opts, refresh_open_after=refresh, after=after)
    return []
