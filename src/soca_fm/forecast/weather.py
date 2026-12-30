"""Weather as an input of a forecast: a provider's forecasts as they stood at the issue time (plan 13 step 4).

    w = weather.from_store(group.covariates, group.step, conn)                  # live: read at each call
    w = weather.loaded(group.covariates, group.step, conn, first, last)         # a back-test: read once
    ctx = dataset.build_context(group, series, issue_time, reader=..., lags=..., weather=w)

**As issued.** A numerical weather model publishes a run some hours after the time the run is named
by. A forecast made at ``issue_time`` may read only runs that were out by then: those named at or
before ``issue_time`` minus the publication lag of the source (``targets.yaml``). A live run reads
what the store holds. For every step the newest such run that covers it is used, for the days
behind the issue time as for those ahead: the past of a weather input is therefore the provider's
own shortest forecast of each hour, the same kind of number as its future, and no measurement is
needed.

**Oracle.** With ``oracle=True`` no run is held back: the steps ahead of the issue time are filled
from runs made after it, which is close to giving the model the weather that came. That is a leak,
made on purpose, to see how much a perfect weather forecast would be worth. Such a context is
labelled ``oracle``; its forecasts are never stored and its scores never kept (run.py, backtest.py).
A context that is not labelled so and yet holds a run from after its cutoff raises ``Leak``.

**The grid point.** Every target takes the nearest grid point of the provider that has values in
the runs used. The provider's grid changed in 2024 (D-016), so the point is found among the runs at
hand and not by its key. For a river the nearest point to the gauge is a poor stand-in for the rain
over its catchment; the mean over the catchment replaces it once catchments are in the registry.

**Onto the steps.** A run gives values every 6 hours, later every 12 and 24. ``level`` reads
between them along a straight line; ``mean`` takes the mean of that line over the step; ``rate`` takes the growth of a sum counted from the start of
the run and spreads it evenly over the steps of each interval; ``speed`` is the length of a vector.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
import pandas as pd
import psycopg

from soca_fm.models.base import Array, SeriesInfo
from soca_fm.store import db

from .targets import Covariates

COLUMNS = ["field", "point", "issue_time", "e", "value"]
MARGIN = pd.Timedelta("1D")  # the longest interval between two values of a run
# Read that much on both sides of a window: a step is filled from the run's values before and after it,
# and far ahead those are a day apart.


class Leak(Exception):
    """A context holds something that was not known at its issue time and does not say so."""


@dataclasses.dataclass
class Weather:
    covariates: Covariates
    points: pd.DataFrame  # point, lat, lon
    read: Callable[[pd.Timestamp, pd.Timestamp], pd.DataFrame]  # first and last step end -> COLUMNS


_POINTS = """
SELECT r.series_id, r.key, r.variable,
       ST_Y(ST_Centroid(e.geom)) AS lat, ST_X(ST_Centroid(e.geom)) AS lon
  FROM series r JOIN source s USING (source_id) LEFT JOIN entity e USING (entity_id)
 WHERE s.name = %(source)s AND r.variable = ANY(%(variables)s)
 ORDER BY r.series_id
"""
_IN_KEY = re.compile(r":(-?\d+(?:\.\d+)?)_(-?\d+(?:\.\d+)?):")  # ecmwf:<lat>_<lon>:<variable>
# q: -1 is a provider's single value, 500 the median of one that gives quantiles
_RUNS = """
SELECT v.series_id, v.valid_ts, v.value, r.issue_time
  FROM forecast_value v JOIN forecast_run r USING (run_id)
 WHERE v.series_id = ANY(%(ids)s) AND v.valid_ts >= %(lo)s AND v.valid_ts <= %(hi)s AND v.q IN (-1, 500)
   AND r.scenario_run_id IS NULL AND r.status = 'done'
"""


def series_of(cov: Covariates, conn: psycopg.Connection[Any] | None = None) -> pd.DataFrame:
    """The provider's series of the variables named: series_id, point, variable, lat, lon.

    A grid point is where the key of the series says it is (the connector writes the coordinates
    into it; not every grid point has an entity with a geometry), else where its entity lies."""
    variables = sorted({v for f in cov.fields for v in f.variables})
    frame = db.fetch_df(_POINTS, {"source": cov.source, "variables": variables}, conn=conn)
    return located(frame)


def located(frame: pd.DataFrame) -> pd.DataFrame:
    """series_id, key, variable, lat, lon -> the series that have a place, each with its ``point``."""
    found = frame["key"].str.extract(_IN_KEY).astype("float64")
    lat = found[0].where(found[0].notna(), frame["lat"].astype("float64"))
    lon = found[1].where(found[1].notna(), frame["lon"].astype("float64"))
    out = frame.assign(lat=lat, lon=lon)
    out = out[out["lat"].notna() & out["lon"].notna()].copy()
    out["point"] = out["lat"].map("{:.3f}".format) + "_" + out["lon"].map("{:.3f}".format)
    return out[["series_id", "point", "variable", "lat", "lon"]].reset_index(drop=True)


def runs(ids: Sequence[int], lo: pd.Timestamp, hi: pd.Timestamp, conn: psycopg.Connection[Any] | None) -> pd.DataFrame:
    """Every stored value of the series valid from ``lo`` to ``hi``, whichever run it is from."""
    params = {"ids": [int(i) for i in ids], "lo": lo.to_pydatetime(), "hi": hi.to_pydatetime()}
    frame = db.fetch_df(_RUNS, params, conn=conn)
    for c in ("valid_ts", "issue_time"):
        frame[c] = pd.to_datetime(frame[c], utc=True)
    return frame


def expand(rows: pd.DataFrame, series: pd.DataFrame, cov: Covariates, step: pd.Timedelta) -> pd.DataFrame:
    """Runs (series_id, valid_ts, value, issue_time) as fields on the steps: field, point, issue_time, e, value."""
    out: list[pd.DataFrame] = []
    rows = rows.merge(series[["series_id", "point", "variable"]], on="series_id")
    for issue, part in rows.groupby("issue_time", sort=True):
        wide = part.pivot_table(index="valid_ts", columns=["variable", "point"], values="value", aggfunc="last")
        wide = wide.sort_index()
        have = set(wide.columns.get_level_values(0))
        grid = pd.date_range(wide.index[0].ceil(step), wide.index[-1].floor(step), freq=step)
        if not len(grid):
            continue
        for f in cov.fields:
            if not set(f.variables) <= have:
                continue
            if f.how == "rate":
                total = wide[f.variables[0]]
                # a sum cannot fall; where the files say so by a hair, nothing fell
                total = total.diff().clip(lower=0).fillna(0).cumsum()
                ends = grid[grid - step >= total.index[0]]  # a step that began before the run is not known whole
                at = total.reindex(total.index.union(ends).union(ends - step)).interpolate(method="time")
                value = at.reindex(ends) - at.reindex(ends - step).to_numpy()
            elif f.how == "mean":
                line = wide[f.variables[0]].interpolate(method="time", limit_area="inside")
                hours = pd.Series(line.index, index=line.index).diff() / pd.Timedelta("1h")
                area = ((line + line.shift()) / 2).mul(hours, axis=0).fillna(0).cumsum().where(line.notna())
                ends = grid[grid - step >= area.index[0]]
                at = area.reindex(area.index.union(ends).union(ends - step)).interpolate(
                    method="time", limit_area="inside"
                )
                value = (at.reindex(ends) - at.reindex(ends - step).to_numpy()) / (step / pd.Timedelta("1h"))
            else:
                if f.how == "speed":
                    u, v = wide[f.variables[0]], wide[f.variables[1]]
                    at = np.sqrt(u**2 + v[u.columns] ** 2)
                else:
                    at = wide[f.variables[0]]
                value = at.reindex(at.index.union(grid)).interpolate(method="time", limit_area="inside").reindex(grid)
            long = value.rename_axis(index="e", columns="point").stack().rename("value").reset_index()
            long = long[long["value"].notna()]
            long.insert(0, "field", f.name)
            long.insert(2, "issue_time", issue)
            out.append(long[COLUMNS])
    if not out:
        return pd.DataFrame(
            {c: pd.Series(dtype=t) for c, t in zip(COLUMNS, ["object", "object", "datetime64[ns, UTC]", "datetime64[ns, UTC]", "float64"], strict=True)}
        )  # fmt: skip
    return pd.concat(out, ignore_index=True)


def _points(series: pd.DataFrame) -> pd.DataFrame:
    return series.drop_duplicates("point")[["point", "lat", "lon"]].reset_index(drop=True)


def from_rows(cov: Covariates, step: pd.Timedelta, series: pd.DataFrame, rows: pd.DataFrame) -> Weather:
    """Runs read once (a back-test, a test): every context takes its window from them."""
    fields = expand(rows, series, cov, step)

    def read(first: pd.Timestamp, last: pd.Timestamp) -> pd.DataFrame:
        return fields[(fields["e"] >= first) & (fields["e"] <= last)]

    return Weather(cov, _points(series), read)


def loaded(
    cov: Covariates, step: pd.Timedelta, conn: psycopg.Connection[Any] | None, first: pd.Timestamp, last: pd.Timestamp
) -> Weather:
    series = series_of(cov, conn)
    return from_rows(cov, step, series, runs(series["series_id"].tolist(), first - MARGIN, last + MARGIN, conn))


def from_store(cov: Covariates, step: pd.Timedelta, conn: psycopg.Connection[Any] | None = None) -> Weather:
    series = series_of(cov, conn)

    def read(first: pd.Timestamp, last: pd.Timestamp) -> pd.DataFrame:
        fields = expand(runs(series["series_id"].tolist(), first - MARGIN, last + MARGIN, conn), series, cov, step)
        return fields[(fields["e"] >= first) & (fields["e"] <= last)]

    return Weather(cov, _points(series), read)


def newest(fields: pd.DataFrame, cutoff: pd.Timestamp | None) -> pd.DataFrame:
    """For every field, point and step the value of the newest run named at or before ``cutoff``."""
    if cutoff is not None:
        fields = fields[fields["issue_time"] <= cutoff]
    fields = fields.sort_values("issue_time", kind="stable")
    return fields.drop_duplicates(["field", "point", "e"], keep="last")


def _km(lat: Array, lon: Array, lat2: Array, lon2: Array) -> Array:
    """Great-circle distances, [len(lat), len(lat2)]."""
    a, b = np.radians(lat)[:, None], np.radians(lat2)[None, :]
    d = np.radians(lon2)[None, :] - np.radians(lon)[:, None]
    h = np.sin((b - a) / 2) ** 2 + np.cos(a) * np.cos(b) * np.sin(d / 2) ** 2
    return np.asarray(6371.0 * 2 * np.arcsin(np.sqrt(h)))


def on_grid(
    weather: Weather,
    series: Sequence[SeriesInfo],
    index: pd.DatetimeIndex,
    future: pd.DatetimeIndex,
    *,
    issue: pd.Timestamp,
    cutoff: pd.Timestamp | None,
) -> tuple[dict[str, Array], dict[str, Array], dict[str, Any]]:
    """The fields at every target's nearest point: past [series, L], future [series, H], and what was used.

    ``cutoff``: the newest run that may be read; None reads them all and is the oracle."""
    cov = weather.covariates
    grid = index.append(future)
    used = newest(weather.read(grid[0], grid[-1]), cutoff)
    ahead = used[used["e"] > index[-1]]
    info: dict[str, Any] = {
        "source": cov.source,
        "label": "oracle" if cutoff is None else "as_issued",
        "cutoff": cutoff.isoformat() if cutoff is not None else None,
        "fields": [f.name for f in cov.fields],
        "point": "nearest",
        # what was really read, found from the values and not from the rule that chose them
        "newest_run": used["issue_time"].max().isoformat() if len(used) else None,
        "runs_ahead": sorted({t.isoformat() for t in ahead["issue_time"].unique()}),
    }
    if cutoff is not None and len(used) and used["issue_time"].max() > min(cutoff, issue):
        raise Leak(f"a run of {used['issue_time'].max()} in a context of {issue} whose newest run may be of {cutoff}")
    past: dict[str, Array] = {}
    coming: dict[str, Array] = {}
    lat = np.array([np.nan if s.lat is None else s.lat for s in series], dtype="float64")
    lon = np.array([np.nan if s.lon is None else s.lon for s in series], dtype="float64")
    placed = np.isfinite(lat) & np.isfinite(lon)
    far = 0.0
    where = weather.points.set_index("point")
    for f in cov.fields:
        part = used[used["field"] == f.name]
        values = np.full((len(series), len(grid)), np.nan)
        wide = part.pivot(index="point", columns="e", values="value").reindex(columns=grid)
        wide = wide[wide[future].notna().any(axis=1)] if len(wide) else wide  # points of the runs at hand
        if len(wide) and placed.any():
            at = where.loc[wide.index]
            km = _km(lat[placed], lon[placed], at["lat"].to_numpy(), at["lon"].to_numpy())
            near = km.argmin(axis=1)
            values[placed] = wide.to_numpy()[near]
            far = max(far, float(km[np.arange(len(near)), near].max()))
        past[f.name], coming[f.name] = values[:, : len(index)], values[:, len(index) :]
    info["farthest_point_km"] = round(far, 1)
    info["without_point"] = int((~placed).sum())
    info["missing_ahead"] = {k: round(float(np.isnan(v).mean()), 4) if v.size else 1.0 for k, v in coming.items()}
    return past, coming, info
