"""ICON-EU of the German weather service (DWD): the rain it forecasts, as issued, for the river forecast (D-178).

  https://opendata.dwd.de/weather/nwp/v1/m/icon-eu/p/TOT_PREC/r/<run, UTC>/s/PT<hhh>H00M.grib2

product  job      what
rain     icon_eu  the run of 00 UTC, hours 6 to 102 in steps of 6: 17 files, about 10 MB a day

**DWD keeps a run for about a day, so a day that is missed is lost.** The 00 run is whole at about 03:15 UTC. The job
looks every hour from 03 UTC on and asks only for the steps that are not here; a run that is here costs no
request. From 06 UTC on a run that is not whole is an error, while there is still most of a day to mend it.

**The grid is the model's own**, triangles about 6.5 km wide (grid 62, DWD stopped the regular grid in December 2026).
What is kept are the cells with their centre in ``BOX``, not averaged and not moved. ``GRID`` is the grid's identifier:
a file on another grid is refused, since the same cell numbers would then be other places. A new grid needs a
new ``GRID`` here and a look at what reads the files.

    files/run_<yyyymmddhh>.parquet   run | valid (both UTC) | step_h | cell | tp_mm      only whole runs
    files/cells.parquet              cell | lat | lon                                   of the kept cells
    files/partial/run_<...>.parquet  the steps of a run that is not whole: not to be read by a forecast

``tp_mm`` is the total since the start of the run in mm (kg/m2), as it comes: the rain of six hours is a difference
of two steps, and rounding in the file can make it 0.002 mm too small, below 0 too. ``cell`` is the place of the
cell in DWD's file, counted from 0. The files are no series and do not go into the database.
Needs eccodes with CCSDS packing (``pip install soca-fm[nwp]``).
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

import numpy as np
import pandas as pd

from . import http
from .common import RateLimiter, get_session, save_raw, source_dir
from .contract import Connector, Options, Product

NAME = "icon_eu"
DOMAIN = "nwp"
DESCRIPTION = "DWD ICON-EU: forecast rain as issued (00 UTC run, 6 to 102 h) on the model's own grid, around Slovenia"
AUTH = None
SITE = "https://opendata.dwd.de/weather/nwp/v1/m/icon-eu/p"
PROVENANCE = dict(
    publisher="Deutscher Wetterdienst (DWD)",
    landing="https://www.dwd.de/EN/ourservices/opendata/opendata.html",
    endpoints=[SITE],
    licence="CC BY 4.0: DWD puts its free geodata, which include weather data with a location, under it",
    licence_short="CC BY 4.0",
    licence_url="https://www.dwd.de/copyright",
    attribution="Quelle: Deutscher Wetterdienst",
    notes="An excerpt of unchanged values keeps DWD's own words 'Quelle: Deutscher Wetterdienst'. What is computed from "
    "them must say so, for example 'Datenbasis: Deutscher Wetterdienst, Einzelwerte gemittelt'. DWD's page does not "
    "name ICON.",
    checked="2026-12-23",
)
STEPS = tuple(range(6, 103, 6))  # the river forecast reads 72 h, up to 26 h after the start of the run
BOX = (13.0, 45.0, 17.0, 47.25)  # w, s, e, n
GRID = {"uuidOfHGrid": "832c1507fbc73eb384139890094d2c60", "numberOfGridUsed": 62, "numberOfDataPoints": 768608}
FIRST_LOOK, DUE = 3, 6  # UTC: before the one it is not there, after the other it should be whole
KEPT = dt.timedelta(hours=30)  # a run older than this is gone from DWD's server
ROUNDING = 0.01  # mm by which a total may fall from one step to the next
log = logging.getLogger(__name__)

SPEC = Connector(
    name=NAME,
    domain=DOMAIN,
    title=DESCRIPTION,
    auth=AUTH,
    provenance=PROVENANCE,
    products=[
        Product(
            "rain",
            mode="periodic",
            every=dt.timedelta(minutes=60),
            job="icon_eu",
            title="ICON-EU, forecast rain (DWD)",
            args="rain",
            timeout=dt.timedelta(minutes=30),
            late=dt.timedelta(hours=4),
            chunked=False,
        )
    ],
    default=("rain",),
)


def _utcnow() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def decode(blob: bytes) -> tuple[dict[str, Any], np.ndarray]:
    """What the one GRIB message says of itself, and its values."""
    import eccodes

    h = eccodes.codes_new_from_message(blob)
    try:
        keys = ("shortName", "units", "dataDate", "dataTime", "stepRange", "numberOfMissing", *GRID)
        return {k: eccodes.codes_get(h, k) for k in keys}, eccodes.codes_get_values(h)
    finally:
        eccodes.codes_release(h)


class OtherGrid(Exception):
    """DWD changed the grid: nothing is stored until somebody has looked (``GRID``)."""


def _checked(blob: bytes, **expected: Any) -> np.ndarray:
    head, values = decode(blob)
    for k, v in {**GRID, **expected}.items():
        if head[k] != v:
            wrong = OtherGrid if k in GRID else ValueError
            raise wrong(f"{k} is {head[k]!r}, not {v!r}")
    if head["numberOfMissing"] or len(values) != GRID["numberOfDataPoints"] or not np.isfinite(values).all():
        raise ValueError("values are missing")
    return values


class NotThere(Exception):
    """DWD does not have the file (404)."""


def _get(sess, lim, var: str, run: pd.Timestamp, step: int) -> bytes:
    url = f"{SITE}/{var}/r/{run:%Y-%m-%dT%H:%M}/s/PT{step:03d}H00M.grib2"
    r = http.fetch(sess, url, limiter=lim, timeout=120)
    if r.status_code == 404:
        raise NotThere(url)
    r.raise_for_status()
    return r.content


def _save(df: pd.DataFrame, name: str) -> None:
    save_raw(df.to_parquet(index=False), NAME, name)


def _folder():
    return source_dir(NAME) / "files"


def cells(sess, lim, run: pd.Timestamp) -> pd.DataFrame:
    """The kept cells and their centres; fetched once, as they belong to the grid."""
    path = _folder() / "cells.parquet"
    if path.exists():
        return pd.read_parquet(path)
    lat = _checked(_get(sess, lim, "CLAT", run, 0), shortName="tlat", units="Degree N")
    lon = _checked(_get(sess, lim, "CLON", run, 0), shortName="tlon", units="Degree E")
    w, s, e, n = BOX
    at = np.flatnonzero((lat >= s) & (lat <= n) & (lon >= w) & (lon <= e))
    d = pd.DataFrame({"cell": at.astype("int32"), "lat": lat[at], "lon": lon[at]})
    if d.empty:
        raise ValueError("no cell of the grid lies in the box")
    _save(d, "cells.parquet")
    return d


def fetch_run(sess, lim, run: pd.Timestamp) -> list[int]:
    """Asks for the steps of a run that are not here. Returns those still missing; none: the run is whole and stored."""
    name = f"run_{run:%Y%m%d%H}.parquet"
    if (_folder() / name).exists():
        return []
    partial = _folder() / "partial" / name
    parts = [pd.read_parquet(partial)] if partial.exists() else []
    here = set(parts[0]["step_h"]) if parts else set()
    try:
        at = cells(sess, lim, run)["cell"].to_numpy()
    except NotThere:  # a run that is not there yet has no coordinates either
        return list(STEPS)
    missing, came = [], 0
    for step in STEPS:
        if step in here:
            continue
        try:
            values = _checked(
                _get(sess, lim, "TOT_PREC", run, step),
                shortName="tp",
                units="kg m**-2",
                dataDate=int(f"{run:%Y%m%d}"),
                dataTime=run.hour * 100,
                stepRange=f"0-{step}",
            )
        except (OtherGrid, ImportError):  # no later try can mend these
            raise
        except Exception as e:  # not there yet, no answer or a broken file: asked for again in an hour
            level = logging.INFO if isinstance(e, NotThere) else logging.ERROR
            log.log(level, "[%s] run %s, hour %d: %s %s", NAME, f"{run:%Y-%m-%d %H}", step, type(e).__name__, e)
            missing.append(step)
            if isinstance(e, NotThere) and not here and not came:
                missing = list(STEPS)  # the run is not there at all: the other steps need not be asked for
                break
            continue
        came += 1
        valid = run + pd.Timedelta(hours=step)
        parts.append(
            pd.DataFrame(
                {
                    "run": run,
                    "valid": valid,
                    "step_h": np.int16(step),
                    "cell": at,
                    "tp_mm": values[at].astype("float32"),
                }
            )
        )
    if not came:
        return missing
    d = pd.concat(parts, ignore_index=True).sort_values(["step_h", "cell"], ignore_index=True)
    if missing:
        _save(d, f"partial/{name}")
        return missing
    fall = d.pivot(index="cell", columns="step_h", values="tp_mm").diff(axis=1).min().min()
    if fall < -ROUNDING:
        raise ValueError(f"run {run:%Y-%m-%d %H}: the total falls by {-fall:.2f} mm from one step to the next")
    _save(d, name)
    partial.unlink(missing_ok=True)
    return []


def _older_than(path) -> bool:
    """Whether a run before this one is stored: the day before the very first is not a lost one."""
    return any(p.name < path.name for p in path.parent.glob("run_*.parquet"))


def run_rain(sess, now: pd.Timestamp) -> list[str]:
    """The run of today, and that of yesterday while it is still not whole."""
    lim, written, wrong = RateLimiter(0.5), [], []
    today = now.normalize()
    for run in (today - pd.Timedelta(days=1), today):
        path = _folder() / f"run_{run:%Y%m%d%H}.parquet"
        if path.exists() or now < run + pd.Timedelta(hours=FIRST_LOOK) or now - run > KEPT:
            continue
        missing = fetch_run(sess, lim, run)
        if not missing:
            written.append(path.stem)
        elif now >= run + pd.Timedelta(hours=DUE) and (run == today or _older_than(path)):
            wrong.append(f"{run:%Y-%m-%d %H} UTC lacks {len(missing)} of {len(STEPS)} steps")
    if wrong:
        raise RuntimeError(f"[{NAME}] a run is not whole, and DWD keeps it for a day only: {'; '.join(wrong)}")
    return written


def run(product: str, opts: Options) -> list[str]:
    if opts.dry_run:
        return []
    return run_rain(get_session(), _utcnow())
