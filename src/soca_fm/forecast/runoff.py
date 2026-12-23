"""The flow a catchment should give: snow, rain and the gauges upstream as inputs of a river forecast.

    r = runoff.from_store(horizon, conn, issue_time)            # live
    r = runoff.loaded(horizon, conn, first_issue, last_issue)   # a back-test: read once
    past, coming, info = runoff.on_grid(r, series, y, index, future, issue=..., cutoff=...)

These inputs come out of it:

``runoff``    the flow in m3/s a small snow-and-runoff model (``_hbv.py``) gives for the gauge, over the
              context and over the hours ahead. It is run from two years before the issue time, so that
              the snow lying in the mountains, the soil and the slow flow are what the weather since
              then has made them; ahead it is driven by ECMWF's rain and temperature.
``catchment_rain``, ``catchment_temp``, ``catchment_snow``
              what drove it: mm an hour, °C, mm of water lying (``river_net.py`` reads them).
``upstream``  the measured discharge at the gauges next above, together, each against its mean over
              the context. Past only: what they will measure is not known.

**The catchment** of a gauge is every stream that flows to it on the register of waters
(``runoff_fit.py`` walks up the network); rain and temperature are the mean over the grid points around
those streams, by their length. Of the Drava, the Mura and the Kolpa only the Slovenian part is seen.

**As issued**, as in ``weather.py``: only runs named at or before the cutoff, for every step the newest
of them, behind the issue time as ahead of it. ``cutoff=None`` is the oracle.

``runoff.json`` holds what ``runoff_fit.py`` found per gauge, by ARSO's code of the gauge. A gauge that is
not in it (no record of discharge to fit on) gets neither input and is forecast from itself alone.
"""

from __future__ import annotations

import dataclasses
import functools
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import psycopg

from soca_fm.models.base import CATCHMENT, STATIONS, Array, SeriesInfo
from soca_fm.store import db

from . import _hbv, station_rain
from .targets import RUNOFF_SOURCE as SOURCE
from .weather import _IN_KEY, Leak

FILE = Path(__file__).with_name("runoff.json")
STEP = pd.Timedelta(hours=_hbv.STEP_H)
SPIN = pd.Timedelta("730D")  # from how long before the issue time the catchments are run
BEHIND = pd.Timedelta("30h")  # of an old run only its first day is of use
STALE = pd.Timedelta("11D")  # runs this much older than an issue time are read whole: ECMWF may fall silent
CODE = re.compile(r"^arso:hydro:surface:(\d+):")


@dataclasses.dataclass(frozen=True)
class Gauges:
    codes: list[str]
    params: dict[str, Any]  # name -> [gauge]
    scale: Array  # mm per step -> m3/s
    rain: Array  # what ECMWF's rain is multiplied by to be that of the fit (ERA5-Land)
    temp: Array  # what is added to its temperature
    points: list[tuple[float, float]]
    weights: Array  # [gauge, point]
    above: dict[str, list[str]]
    version: str


@dataclasses.dataclass
class Runoff:
    gauges: Gauges
    runs: list[tuple[pd.Timestamp, pd.Timestamp, Array, Array]]  # named by, end of the first step, rain, temperature
    stations: station_rain.StationRain | None = None  # for the models that read what the stations measured


def parse(doc: dict[str, Any]) -> Gauges:
    codes = sorted(doc["gauges"])
    rows = [doc["gauges"][c] for c in codes]
    points = sorted({p for r in rows for p in r["points"]})
    at = {p: i for i, p in enumerate(points)}
    weights = np.zeros((len(codes), len(points)))
    for i, r in enumerate(rows):
        for p, w in r["points"].items():
            weights[i, at[p]] = w
    params: dict[str, Any] = {k: np.array([r["params"][k] for r in rows], dtype="float64") for k in _hbv.BOUNDS}
    params["tiers"] = _hbv.tiers(np, params["spread"])

    def column(name: str) -> Array:
        return np.array([r[name] for r in rows], dtype="float64")

    where = [(float(a), float(b)) for a, b in (p.split("_") for p in points)]
    return Gauges(codes, params, column("scale"), column("rain"), column("temp"), where, weights,
                  {c: list(r["above"]) for c, r in zip(codes, rows, strict=True)}, str(doc["version"]))  # fmt: skip


@functools.cache
def gauges(path: Path = FILE) -> Gauges:
    return parse(json.loads(path.read_text(encoding="utf-8")))


_SERIES = """
SELECT r.series_id, r.key, r.variable FROM series r JOIN source s USING (source_id)
 WHERE s.name = %(source)s AND r.variable IN ('tp', '2t')
"""
# of the runs before `whole` only what lies behind the next one is read
_RUNS = """
SELECT r.issue_time, v.valid_ts, v.series_id, v.value
  FROM forecast_run r JOIN forecast_value v USING (run_id)
 WHERE v.series_id = ANY(%(ids)s) AND v.q = -1 AND r.scenario_run_id IS NULL AND r.status = 'done'
   AND r.issue_time >= %(lo)s AND r.issue_time <= %(hi)s AND v.valid_ts >= %(lo)s
   AND v.valid_ts <= r.issue_time + CASE WHEN r.issue_time >= %(whole)s THEN %(ahead)s ELSE %(behind)s END
"""


def of_runs(g: Gauges, rows: pd.DataFrame, series: pd.DataFrame) -> Runoff:
    """Runs (issue_time, valid_ts, series_id, value) of the series (series_id, key, variable) as the rain
    (mm) and the temperature (°C) of every catchment in steps of six hours."""
    place = series["key"].str.extract(_IN_KEY).astype("float64")
    known = {p: i for i, p in enumerate(g.points)}
    # a column per grid point the catchments touch, rain first
    column = {
        int(s): known[(la, lo)] + (len(known) if v == "2t" else 0)
        for s, v, la, lo in zip(series["series_id"], series["variable"], place[0], place[1], strict=True)
        if (la, lo) in known
    }
    rows = rows[rows["series_id"].isin(list(column))]
    out: list[tuple[pd.Timestamp, pd.Timestamp, Array, Array]] = []
    n = len(known)
    for issue, part in rows.groupby("issue_time", sort=True):
        name = pd.Timestamp(str(issue)) if not isinstance(issue, pd.Timestamp) else issue
        hours, inverse = np.unique(((part["valid_ts"] - name) / pd.Timedelta("1h")).to_numpy(), return_inverse=True)
        table = np.full((len(hours), 2 * n), np.nan)
        table[inverse, part["series_id"].map(column).to_numpy()] = part["value"].to_numpy(dtype="float64")
        if hours[0] > 0:  # a sum starts at nothing
            table, hours = np.vstack([np.full(2 * n, np.nan), table]), np.insert(hours, 0, 0.0)
        table[0, :n] = 0.0
        ends = np.arange(0, hours[-1] + 1e-9, _hbv.STEP_H)
        if len(ends) < 2:
            continue
        full = np.full((len(ends), 2 * n), np.nan)
        for j in range(2 * n):
            ok = np.isfinite(table[:, j])
            if ok.sum() >= 2:
                full[:, j] = np.interp(ends, hours[ok], table[ok, j])
        has = np.isfinite(full).all(axis=0)
        w = g.weights * (has[:n] & has[n:])
        whole = w.sum(axis=1)
        if not (whole > 0.5).all():  # another grid (before March 2024), or a run that came in part
            continue
        w = w / whole[:, None]
        rain = np.clip(np.diff(np.nan_to_num(full[:, :n]), axis=0), 0, None) * 1000 @ w.T
        warm = np.nan_to_num(full[:, n:]) @ w.T - 273.15
        out.append((name, name + STEP, rain.T * g.rain[:, None], ((warm[1:] + warm[:-1]) / 2).T + g.temp[:, None]))
    return Runoff(g, out)


def loaded(
    horizon: pd.Timedelta,
    conn: psycopg.Connection[Any] | None,
    first: pd.Timestamp,
    last: pd.Timestamp,
    spin: pd.Timedelta = SPIN,
    g: Gauges | None = None,
    stations: bool = False,
) -> Runoff:
    """Every run that issue times from ``first`` to ``last`` may need."""
    series = db.fetch_df(_SERIES, {"source": SOURCE}, conn=conn)
    params = {
        "ids": series["series_id"].tolist(),
        "lo": (first - spin - STEP * 4).to_pydatetime(),
        "hi": (last + horizon).to_pydatetime(),  # later than any may be read honestly: the oracle does
        "whole": (first - STALE).to_pydatetime(),
        "ahead": (horizon + pd.Timedelta("48h")).to_pytimedelta(),
        "behind": BEHIND.to_pytimedelta(),
    }
    rows = db.fetch_df(_RUNS, params, conn=conn)
    for c in ("valid_ts", "issue_time"):
        rows[c] = pd.to_datetime(rows[c], utc=True)
    out = of_runs(g or gauges(), rows, series)
    if stations:
        out.stations = station_rain.loaded(out.gauges.points, conn, first - spin - STEP * 4, last)
    return out


def from_store(
    horizon: pd.Timedelta, conn: psycopg.Connection[Any] | None, issue: pd.Timestamp, stations: bool = False
) -> Runoff:
    return loaded(horizon, conn, issue, issue, stations=stations)


def flow(
    r: Runoff,
    first: pd.Timestamp,
    last: pd.Timestamp,
    cutoff: pd.Timestamp | None,
    measured: pd.Timestamp | None = None,
) -> tuple[pd.DatetimeIndex, Array, dict[str, Array], dict[str, Any]]:
    """The flow (m3/s) of every catchment, and its weather (``snow`` in mm of water, ``rain`` in mm a step, ``temp`` in °C), at the step ends from ``first - SPIN``
    (or the first run there is) to ``last``, from the newest runs named at or before ``cutoff``. ``measured``: the steps up to then have the rain of
    the stations, brought to the total the catchments were fitted to."""
    used = [x for x in r.runs if cutoff is None or x[0] <= cutoff]
    if not used or used[0][1] > first:
        raise ValueError(f"no ECMWF runs from before {first}")
    begin = max((first - SPIN).ceil(STEP), used[0][1])  # not from before the first run: that would be a drought
    ends = pd.date_range(begin, last.ceil(STEP), freq=STEP)
    rain = np.full((len(r.gauges.codes), len(ends)), np.nan)
    temp = rain.copy()
    of_run = np.full(len(ends), -1)
    for k, (_name, start, p, t) in enumerate(used):  # in the order of their names: a later run writes over
        i = int((start - ends[0]) / STEP)
        a, b = max(i, 0), min(i + p.shape[1], len(ends))
        if a < b:
            rain[:, a:b], temp[:, a:b], of_run[a:b] = p[:, a - i : b - i], t[:, a - i : b - i], k
    missing = np.isnan(temp[0])
    if missing.mean() > 0.2 or missing[-4:].all():
        raise ValueError(f"no ECMWF runs for {missing.mean():.0%} of the steps from {ends[0]} to {ends[-1]}")
    info: dict[str, Any] = {"steps_measured": 0, "newest_measured": None} if measured is not None else {}
    if measured is not None and r.stations is not None:
        ratio = np.array([station_rain.ratios().get(c, 1.0) for c in r.gauges.codes])[:, None]
        fell = r.stations.over(r.gauges.weights, ends, measured) / ratio
        known = np.isfinite(fell).all(axis=0)
        rain = np.where(known, fell, rain)
        info = {
            "steps_measured": int(known.sum()),
            "newest_measured": ends[known][-1].isoformat() if known.any() else None,
        }
    at = np.arange(len(ends))
    temp = np.stack([np.interp(at, at[~missing], row[~missing]) for row in temp])
    evap = _hbv.pet(temp, (ends - STEP / 2).day_of_year.to_numpy())
    mm, _state, snow = _hbv.simulate(np, r.gauges.params, np.nan_to_num(rain), temp, evap)
    names = [used[k][0] for k in sorted(set(of_run[of_run >= 0].tolist()))]
    info |= {"newest_run": max(names).isoformat(), "steps_without_run": int(missing.sum())}
    weather = {"rain": np.nan_to_num(rain), "temp": temp, "snow": snow}
    return ends, mm * r.gauges.scale[:, None], weather, info


def code_of(s: SeriesInfo) -> str | None:
    found = CODE.match(s.key)
    return found[1] if found else None


def upstream(g: Gauges, series: Sequence[SeriesInfo], y: Array) -> Array:
    """The discharge at the gauges next above each, summed, against the sum of their means: [series, L]."""
    q = {code_of(s): i for i, s in enumerate(series) if s.quantity == "discharge"}
    out = np.full(y.shape, np.nan)
    known = np.isfinite(y)
    for i, s in enumerate(series):
        rows = [q[c] for c in g.above.get(code_of(s) or "", []) if c in q and known[q[c]].mean() > 0.8]
        if not rows:
            continue
        mean = np.array([np.nanmean(y[j]) for j in rows])
        base = (known[rows] * mean[:, None]).sum(axis=0)
        total = np.nansum(y[rows], axis=0)
        ok = base > 0
        out[i, ok] = total[ok] / base[ok]
    return out


def _of_series(
    g: Gauges,
    series: Sequence[SeriesInfo],
    grid: pd.DatetimeIndex,
    ends: pd.DatetimeIndex,
    q: Array,
    weather: dict[str, Array],
) -> tuple[Array, dict[str, Array], dict[int, int]]:
    """The flow and the weather of the catchment of every series on ``grid``, and which catchment each is of."""
    # a value is the mean of its six hours: it stands in their middle, and is read along straight lines between
    middle = (ends - STEP / 2 - ends[0]) / pd.Timedelta("1h")
    at = (grid - ends[0]) / pd.Timedelta("1h")
    row = {c: i for i, c in enumerate(g.codes)}
    values = np.full((len(series), len(grid)), np.nan)
    which = {i: row[c] for i, s in enumerate(series) if (c := code_of(s)) in row}
    for i, k in which.items():
        values[i] = np.interp(at, middle, q[k])
    # the weather of a catchment is that of the step an hour lies in, rain as mm an hour
    step = np.clip(np.searchsorted(ends, grid), 0, len(ends) - 1)
    fields = {}
    for name, x in zip(CATCHMENT, (weather["rain"] / _hbv.STEP_H, weather["temp"], weather["snow"]), strict=True):
        fields[name] = np.full(values.shape, np.nan)
        for i, k in which.items():
            fields[name][i] = x[k, step]
    return values, fields, which


def on_grid(
    r: Runoff,
    series: Sequence[SeriesInfo],
    y: Array,
    index: pd.DatetimeIndex,
    future: pd.DatetimeIndex,
    *,
    issue: pd.Timestamp,
    cutoff: pd.Timestamp | None,
    measured: pd.Timestamp | None = None,
) -> tuple[dict[str, Array], dict[str, Array], dict[str, Any]]:
    """``runoff`` and ``upstream`` over the context, ``runoff`` over the steps ahead, and what was used.
    With the rain of the stations in ``r`` the same once more (``STATIONS``), measured up to
    ``measured`` or the issue time."""
    grid = index.append(future)
    ends, q, weather, used = flow(r, index[0], future[-1], cutoff)
    newest = pd.Timestamp(used["newest_run"])
    if cutoff is not None and newest > min(cutoff, issue):
        raise Leak(f"the runoff of {issue} was driven by a run of {newest}; the newest it may read is of {cutoff}")
    values, fields, which = _of_series(r.gauges, series, grid, ends, q, weather)
    now = int(np.searchsorted(ends, index[-1]))
    lying = weather["snow"][:, min(now, len(ends) - 1)]
    info = {
        "source": SOURCE,
        "label": "oracle" if cutoff is None else "as_issued",
        "cutoff": cutoff.isoformat() if cutoff is not None else None,
        **used,
        "version": r.gauges.version,
        "with_runoff": len(which),
        "snow_mm": {r.gauges.codes[k]: round(float(lying[k]), 1) for k in sorted(set(which.values())) if lying[k] >= 1},
    }
    length = len(index)
    above = upstream(r.gauges, series, y)
    info["with_upstream"] = int(np.isfinite(above).any(axis=1).sum())
    behind = {"runoff": values[:, :length], "upstream": above, **{k: v[:, :length] for k, v in fields.items()}}
    coming = {"runoff": values[:, length:], **{k: v[:, length:] for k, v in fields.items()}}
    if r.stations is not None:
        ends, q, weather, seen = flow(r, index[0], future[-1], cutoff, min(measured or issue, issue))
        ratio = np.array([station_rain.ratios().get(c, 1.0) for c in r.gauges.codes])[:, None]
        again, fields, _ = _of_series(r.gauges, series, grid, ends, q, {**weather, "rain": weather["rain"] * ratio})
        for name, v in zip(STATIONS, (again, *(fields[k] for k in CATCHMENT)), strict=True):
            behind[name], coming[name] = v[:, :length], v[:, length:]
        info["stations"] = {k: seen[k] for k in ("steps_measured", "newest_measured")}
    return behind, coming, info
