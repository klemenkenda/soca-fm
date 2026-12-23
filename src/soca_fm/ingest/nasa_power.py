"""NASA POWER — daily point series (MERRA-2 meteorology + CERES radiation), no auth.

  https://power.larc.nasa.gov/api/temporal/daily/point?parameters=..&community=AG
     &longitude=&latitude=&start=YYYYMMDD&end=YYYYMMDD&format=JSON
Coarse (~0.5°) but long (1981→) and gap-free; ≤20 parameters per call. Fill value -999.
Time is local solar time (daily). License: free, attribution (NASA LaRC POWER).
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

from . import recent
from .chunks import NEVER, Chunk, run_chunks
from .common import RateLimiter, get_session, write_series_meta
from .contract import Connector, Download, Opt, Options, Product
from .geo import resolve_points
from .meta import SeriesMeta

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
    "Daily data[ on <fetched>]'",
    checked="2026-12-19",
)

API = "https://power.larc.nasa.gov/api/temporal/daily/point"
PARAMS = "T2M,T2M_MAX,T2M_MIN,PRECTOTCORR,RH2M,WS2M,PS,ALLSKY_SFC_SW_DWN,CLRSKY_SFC_SW_DWN,GWETROOT,GWETTOP,EVPTRNS"


START = dt.date(1981, 1, 1)
BACK = 100  # days before our newest that are asked for again: the first values are replaced after some months
QUIET = 62  # days without a newer value before the job reports it: two runs that brought nothing
SETTLE = dt.timedelta(days=10)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product("daily", mode="backfill"),
        Product(
            "recent",
            mode="periodic",
            every=dt.timedelta(days=30),
            job="nasa_power_recent",
            args="recent",
            title="NASA POWER: new days at towns and regions",
            at="5 13:00",
            timeout=dt.timedelta(hours=3),
            late=dt.timedelta(days=35),
            chunked=False,
        ),
    ],
    default=("daily",),
    options=[
        Opt("--points", default="towns,regions", help="towns | regions | grid:0.25 | all (comma-combinable)"),
        Opt("--params", default=PARAMS, help="comma list of POWER parameters (at most 20)"),
    ],
    # the commands of the scheduler's download queue
    downloads=[
        Download("--points towns,regions", queue="noauth:nasa"),
    ],
)


def plan(product: str, opts: Options) -> list[Chunk]:
    """One whole-history file per point. Without ``--end`` the history runs to yesterday and the file
    is open: ``daily_<point>_<start>``, replacing the files an older run named with the end date it
    had (``daily_<point>_<start>_<end>``). With ``--end`` it is closed and keeps the end in its name."""
    start = opts.start or START
    out = []
    for pt in resolve_points(opts.get("points", "towns,regions")):
        if opts.end is None:
            out.append(
                Chunk(
                    f"daily_{pt.id}_{start:%Y%m%d}",
                    start,
                    opts.end_or_yesterday(),
                    True,
                    pt,
                    supersedes=(f"daily_{pt.id}_{start:%Y%m%d}_????????",),
                )
            )
        else:
            out.append(Chunk(f"daily_{pt.id}_{start:%Y%m%d}_{opts.end:%Y%m%d}", start, opts.end, False, pt))
    return out


def run(product: str, opts: Options) -> list[str]:
    """``recent`` (monthly, D-188): the days after the history of each point, in ``daily_<point>_<start>_new<year>``."""
    if product != "recent":
        chunks = plan(product, opts)
        if not opts.force:  # the history is fetched once, its new days are another product
            chunks = [c for c in chunks if not (c.open and recent.history(NAME, c))]
        return _run(chunks, opts, {}, NEVER)
    chunks, ends = recent.tails(NAME, plan("daily", opts), opts.end_or_yesterday(), SETTLE)
    return recent.watched(
        NAME,
        "nasa_power_recent",
        opts,
        lambda: _run(chunks, opts, ends, recent.MONTHLY),
        latest=lambda: {"daily": recent.newest(NAME, [c.name for c in chunks])},
        quiet={"daily": QUIET},
        again=28,
    )


def _run(chunks: list[Chunk], opts: Options, ends: dict[str, dt.date], refresh: dt.timedelta) -> list[str]:
    failed: list[str] = []
    sess, lim = get_session(), RateLimiter(1.0)
    params = opts.get("params", PARAMS)
    units: dict[str, dict] = {}

    def fetch_one(c: Chunk):
        pt, have = c.item, recent.held(NAME, c, opts) if ends else None
        first = recent.first_day(c, have, ends[c.name], BACK) if ends else c.start
        with lim:
            r = sess.get(
                API,
                params={
                    "parameters": params,
                    "community": "AG",
                    "longitude": pt.lon,
                    "latitude": pt.lat,
                    "start": f"{first:%Y%m%d}",
                    "end": f"{c.end:%Y%m%d}",
                    "format": "JSON",
                },
                timeout=300,
            )
        r.raise_for_status()
        js = r.json()
        rows = []
        for var, series in js["properties"]["parameter"].items():
            for k, v in series.items():
                rows.append((f"power:{pt.id}:{var}", pd.Timestamp(k), None if v == -999 else v))
        units[c.name] = {k: v.get("units") for k, v in js.get("parameters", {}).items()}
        df = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
        return recent.joined(have, df, first, careful=c.open)

    def after(c: Chunk, df):
        pt, unit = c.item, units.pop(c.name, {})
        write_series_meta(
            NAME,
            [
                SeriesMeta(
                    sid,
                    domain=DOMAIN,
                    station_id=pt.id,
                    station_name=pt.name,
                    lat=pt.lat,
                    lon=pt.lon,
                    variable=sid.split(":")[-1],
                    unit=unit.get(sid.split(":")[-1]),
                    period="1 day",
                    time_source="feed",
                    aliases={"point_id": "station_id", "point_name": "station_name"},
                    extra={"freq": "1D"},
                )
                for sid in df["series_id"].unique()
            ],
        )

    fetch = recent.counted(fetch_one, failed) if ends else fetch_one
    return recent.all_came(failed, run_chunks(NAME, chunks, fetch, opts, refresh_open_after=refresh, after=after))
