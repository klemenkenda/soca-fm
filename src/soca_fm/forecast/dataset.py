"""What a model may see: the context of a forecast, built so that nothing from after it leaks in.

    ctx = build_context(group, series, issue_time, reader=store_reader(conn), lags=None)      # live
    ctx = build_context(group, series, issue_time, reader=frame_reader(rows), lags=targets)   # a past issue time

One code path serves live runs and back-tests (plan 13 step 3). The two differ only in ``lags``:

- live, ``lags=None``: what the store holds now is what is known.
- a past issue time: a value counts as known from the end of its step plus the publication lag of
  its source (``targets.yaml``). The store keeps only the newest version of a value, so a source
  that corrects its values later still looks better in a back-test than it was on the day.

In both, a value is used only if the time it describes ended at or before the issue time.

**The grid.** A grid point ``e`` stands for the step ``(e - step, e]``. A value belongs to the step
in which the time it describes ends: an instant at its time stamp, a mean labelled by the start of
its period at ``ts + period``, one labelled by the end at ``ts``. A daily value labelled by its local day belongs to a grid of
whole days only, and counts as known from the following midnight UTC. How the values of a step become
one number follows the series' statistic: the last one for instants, the mean for means, the sum
for sums and counts. A step with too few values of a regular series is missing, not estimated, and
nothing is interpolated.

Forecasts of other models used as known-future covariates go through ``as_issued``: for every
series the newest run that had been published at the issue time, never a later one (D-005).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

import numpy as np
import pandas as pd
import psycopg

from soca_fm.auth import Access
from soca_fm.models.base import Array, Context, SeriesInfo
from soca_fm.store import db, read

from . import beside as beside_inputs
from . import runoff as runoff_inputs
from . import weather as weather_inputs
from .targets import RUNOFF_SOURCE, Group

MEASURED = "arso_live"  # the source of the stations' rain (station_rain.py)
MIN_COVERAGE = {"mean": 0.75, "median": 0.75, "min": 0.75, "max": 0.75, "sum": 1.0, "count": 1.0}
_RULE = {"instant": "last", "mean": "mean", "median": "mean", "sum": "sum", "count": "sum", "min": "min", "max": "max"}

# Labels that name the start of what a value describes. A local day is stored as 00:00 UTC of its
# date (D-004) and ends an hour or two before the next 00:00 UTC; it is taken to end there, which
# is later than the truth and so can let nothing in early.
STARTS = ("period_start", "local_day")

# start and end (both inclusive) -> series_id, ts, value
Reader = Callable[[Sequence[int], pd.Timestamp, pd.Timestamp], pd.DataFrame]


class Lags(Protocol):
    def lag(self, source: str) -> pd.Timedelta: ...


def utc(when: Any) -> pd.Timestamp:
    t = pd.Timestamp(when)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def store_reader(conn: psycopg.Connection[Any] | None = None) -> Reader:
    """Rows from the store, flags that mask already applied."""

    def reader(ids: Sequence[int], start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
        return read.read_series(ids, start, end, access=Access.system(), conn=conn)

    return reader


def frame_reader(rows: pd.DataFrame) -> Reader:
    """Rows read once for a whole back-test; every context takes its window from them."""
    rows = rows.sort_values("ts", kind="stable", ignore_index=True)
    ts = rows["ts"].dt.tz_convert(None).to_numpy()

    def reader(ids: Sequence[int], start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
        lo = np.searchsorted(ts, np.datetime64(start.tz_convert(None)), side="left")
        hi = np.searchsorted(ts, np.datetime64(end.tz_convert(None)), side="right")
        part = rows.iloc[lo:hi]
        return part[part["series_id"].isin(list(ids))]

    return reader


def finished(reader: Reader, series: Sequence[SeriesInfo], unfinished: Mapping[str, int]) -> Reader:
    """Without the newest values of the sources that give them before they are complete ({source: how many})."""
    leave = {x.series_id: unfinished[x.source] for s in series for x in (s, *s.history) if x.source in unfinished}
    if not leave:
        return reader

    def cut(ids: Sequence[int], start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
        rows = reader(ids, start, end).reset_index(drop=True)
        known = rows[rows["value"].notna()].sort_values("ts", kind="stable")
        from_end = known.groupby("series_id").cumcount(ascending=False)
        late = from_end[from_end < known["series_id"].map(leave).fillna(0)].index
        return rows.drop(index=late)

    return cut


def label_offset(info: SeriesInfo, step: pd.Timedelta) -> pd.Timedelta:
    """From a grid point (the end of a step) back to the time stamp the series itself would carry."""
    return step if info.time_label in STARTS else pd.Timedelta(0)


def to_grid(
    rows: pd.DataFrame,
    series: Sequence[SeriesInfo],
    step: pd.Timedelta,
    ends: pd.DatetimeIndex,
    *,
    known_at: pd.Timestamp | None = None,
    lags: Lags | None = None,
    least: int | None = None,
) -> Array:
    """Rows (series_id, ts, value) on the grid: [series, len(ends)], NaN where nothing is known.

    ``known_at``: leave out every value whose time ends after it, or, with ``lags``, was not yet
    published by then. Values outside the valid range of the quantity count as missing. ``least``: a step
    needs only so many readings (``_part``).
    """
    out = np.full((len(series), len(ends)), np.nan)
    if not len(rows) or not len(series):
        return out
    position = {s.series_id: i for i, s in enumerate(series)}
    rows = rows[rows["series_id"].isin(list(position)) & rows["value"].notna()]
    if not len(rows):
        return out
    by_id = {s.series_id: s for s in series}
    ids = rows["series_id"].to_numpy()
    zero = pd.Timedelta(0)

    def per_series(f: Callable[[SeriesInfo], Any]) -> np.ndarray[Any, Any]:
        table = {i: f(s) for i, s in by_id.items()}
        return np.asarray(pd.Series(ids).map(table))

    shift = per_series(lambda s: pd.Timedelta(s.period) if s.time_label in STARTS and s.period else zero)
    end = pd.DatetimeIndex(rows["ts"]) + pd.to_timedelta(shift)
    value = rows["value"].to_numpy(dtype="float64")
    lo = per_series(lambda s: -np.inf if s.valid_min is None else s.valid_min).astype("float64")
    hi = per_series(lambda s: np.inf if s.valid_max is None else s.valid_max).astype("float64")
    keep = (value >= lo) & (value <= hi)
    if known_at is not None:
        lag = pd.to_timedelta(per_series(lambda s: lags.lag(s.source) if lags else zero))
        keep &= np.asarray(end + lag <= known_at)
    frame = pd.DataFrame({"i": pd.Series(ids).map(position).to_numpy(), "e": end.ceil(step), "end": end, "v": value})
    frame = frame[keep]
    frame = frame[frame["e"].isin(ends)]
    if not len(frame):
        return out
    column = pd.Series(np.arange(len(ends)), index=ends)
    for i, part in frame.groupby("i", sort=False):
        info = series[int(i)]
        rule = _RULE.get(info.statistic, "mean")
        grouped = part.sort_values("end", kind="stable").groupby("e", sort=True)["v"]
        cell = grouped.agg(rule)
        if info.period and info.statistic in MIN_COVERAGE:
            expected = step / pd.Timedelta(info.period)
            enough = least if least is not None else MIN_COVERAGE[info.statistic] * expected
            cell = cell[grouped.count() >= enough - 1e-9]
        out[int(i), column.loc[cell.index].to_numpy()] = cell.to_numpy()
    return out


def stitched(
    rows: pd.DataFrame,
    series: Sequence[SeriesInfo],
    step: pd.Timedelta,
    ends: pd.DatetimeIndex,
    *,
    known_at: pd.Timestamp | None = None,
    lags: Lags | None = None,
    least: int | None = None,
) -> tuple[Array, np.ndarray[Any, np.dtype[np.bool_]]]:
    """The targets on the grid, gaps filled from their history series; and which cells were filled."""
    y = to_grid(rows, series, step, ends, known_at=known_at, lags=lags, least=least)
    filled = np.zeros(y.shape, dtype=bool)
    depth = max((len(s.history) for s in series), default=0)
    for level in range(depth):
        have = [(i, s.history[level]) for i, s in enumerate(series) if len(s.history) > level]
        older = to_grid(rows, [h for _, h in have], step, ends, known_at=known_at, lags=lags, least=least)
        for j, (i, _) in enumerate(have):
            take = np.isnan(y[i]) & np.isfinite(older[j])
            y[i, take] = older[j, take]
            filled[i] |= take
    return y, filled


def _part(
    rows: pd.DataFrame,
    series: Sequence[SeriesInfo],
    step: pd.Timedelta,
    last: pd.Timestamp,
    least: int,
    y: Array,
    known_at: pd.Timestamp,
    lags: Lags | None,
) -> dict[str, int]:
    """Fill the newest step of ``y`` from its first readings where the rest is not published yet, and say from how
    many: {series: readings}. Only the start of a forecast: such a step is no measured mean, so it does not
    count towards ``min_context``, and neither ``score.py`` nor a fit ever sees it."""
    few, _ = stitched(rows, series, step, pd.DatetimeIndex([last]), known_at=known_at, lags=lags, least=least)
    take = np.isnan(y[:, -1]) & np.isfinite(few[:, 0])
    y[take, -1] = few[take, 0]
    n = rows[(rows["ts"] > last - step) & (rows["ts"] <= last) & rows["value"].notna()].groupby("series_id").size()
    return {
        str(s.series_id): max(int(n.get(i, 0)) for i in all_ids([s])) for s, t in zip(series, take, strict=True) if t
    }


def all_ids(series: Sequence[SeriesInfo]) -> list[int]:
    every = [*series, *(s.beside for s in series if s.beside is not None)]
    return sorted({s.series_id for s in every} | {h.series_id for s in every for h in s.history})


def read_margin(series: Sequence[SeriesInfo], step: pd.Timedelta) -> pd.Timedelta:
    """How far before the first step's end a row that belongs to it may be stamped."""
    periods = [pd.Timedelta(x.period) for s in series for x in (s, *s.history) if x.period]
    return step + max(periods, default=pd.Timedelta(0))


def build_context(
    group: Group,
    series: Sequence[SeriesInfo],
    issue_time: Any,
    *,
    reader: Reader,
    lags: Lags | None,
    weather: weather_inputs.Weather | None = None,
    oracle: bool = False,
    runoff: runoff_inputs.Runoff | None = None,
) -> Context:
    """The context of one forecast. ``lags``: None for a live run, the lag table for a past issue time.

    ``weather``: the provider's forecasts the group names as covariates, as they stood at the issue
    time. ``oracle``: read later runs too, on purpose; the context then says so (weather.py). ``runoff``:
    for river gauges, the simulated flow of their catchments and the gauges upstream (runoff.py)."""
    issue = utc(issue_time)
    step = group.step
    last = issue.floor(step)
    index = pd.date_range(end=last, periods=group.context, freq=step)
    future = pd.date_range(start=last + step, periods=group.horizon, freq=step)
    rows = reader(all_ids(series), index[0] - read_margin(series, step), issue)
    rows, whole, made = beside_inputs.filled(rows, series, issue, lags, step)
    y, filled = stitched(rows, whole, step, index, known_at=issue, lags=lags)
    part = _part(rows, whole, step, index[-1], group.first_readings, y, issue, lags) if group.first_readings else {}
    known = np.isfinite(y)
    newest = np.where(known.any(axis=1), group.context - 1 - np.argmax(known[:, ::-1], axis=1), -1)
    inputs: dict[str, Any] = {
        "group": group.name,
        "availability": "lagged" if lags is not None else "store",
        "context": [index[0].isoformat(), index[-1].isoformat()],
        "step": str(step),
        "missing_share": {str(s.series_id): round(float(1 - known[i].mean()), 4) for i, s in enumerate(series)},
        "from_history": {str(s.series_id): int(filled[i].sum()) for i, s in enumerate(series) if filled[i].any()},
        "stale_steps": {str(s.series_id): int(group.context - 1 - newest[i]) for i, s in enumerate(series)},
        "covariate_runs": [],
    }
    if part:
        inputs["part_of_step"] = part
    if made:
        inputs["beside"] = made
    past: dict[str, Array] = {}
    coming: dict[str, Array] = {}
    if weather is not None:
        cutoff = None if oracle else issue - lags.lag(weather.covariates.source) if lags is not None else issue
        past, coming, used = weather_inputs.on_grid(weather, series, index, future, issue=issue, cutoff=cutoff)
        inputs["covariates"] = used
        inputs["covariate_runs"] = used["runs_ahead"]
    if runoff is not None:
        cutoff = None if oracle else issue - lags.lag(RUNOFF_SOURCE) if lags is not None else issue
        behind, ahead, used = runoff_inputs.on_grid(runoff, series, y, index, future, issue=issue, cutoff=cutoff,
                                                     measured=issue - lags.lag(MEASURED) if lags is not None else issue)  # fmt: skip
        past.update(behind)
        coming.update(ahead)
        inputs["runoff"] = used
    if oracle and weather is None and runoff is None:
        raise ValueError("an oracle needs weather to be one of")
    return Context(group.name, issue, step, list(series), index, y, future, past_covariates=past,
                   future_covariates=coming, season=group.season, inputs=inputs)  # fmt: skip


def usable(ctx: Context, group: Group) -> np.ndarray[Any, np.dtype[np.bool_]]:
    """Which series of a context may be forecast: enough known steps, and a recent one among them."""
    known = np.isfinite(ctx.y)
    newest = np.where(known.any(axis=1), ctx.y.shape[1] - 1 - np.argmax(known[:, ::-1], axis=1), -1)
    stale = ctx.y.shape[1] - 1 - newest
    part = ctx.inputs.get("part_of_step", {})
    whole = known.sum(axis=1) - np.array([str(s.series_id) in part for s in ctx.series], dtype=int)
    ok: np.ndarray[Any, np.dtype[np.bool_]] = (whole >= group.min_context) & (newest >= 0) & (stale <= group.max_stale)
    return ok


# ------------------------------------------------------------------ forecasts of others, as issued
_AS_ISSUED = """
SELECT v.series_id, v.valid_ts, v.q, v.value, p.run_id, p.issue_time
  FROM unnest(%(ids)s::int[]) AS s(series_id)
  CROSS JOIN LATERAL (
    SELECT r.run_id, r.issue_time FROM forecast_run r
     WHERE r.scenario_run_id IS NULL AND r.status = 'done' AND r.issue_time <= %(before)s
       AND (%(models)s::smallint[] IS NULL OR r.model_id = ANY(%(models)s))
       AND EXISTS (SELECT FROM forecast_value x WHERE x.run_id = r.run_id AND x.series_id = s.series_id)
     ORDER BY r.issue_time DESC LIMIT 1) p
  JOIN forecast_value v ON v.run_id = p.run_id AND v.series_id = s.series_id
 WHERE v.valid_ts > %(lo)s AND v.valid_ts <= %(hi)s
 ORDER BY v.series_id, v.valid_ts, v.q
"""


def as_issued(
    series_ids: Sequence[int],
    issue_time: Any,
    hi: Any,
    *,
    available_after: pd.Timedelta,
    lo: Any = None,
    model_ids: Sequence[int] | None = None,
    conn: psycopg.Connection[Any] | None = None,
) -> pd.DataFrame:
    """Forecast values for ``lo < valid_ts <= hi`` as they stood at ``issue_time``.

    For every series: the newest run whose own issue time plus ``available_after`` is not later
    than ``issue_time``. A provider's issue time is the nominal start of its run (00 UTC, say) and
    the files come hours later, so ``available_after`` is not optional: leaving it out would let a
    back-test see a run before anyone could. Columns: series_id, valid_ts, q, value, run_id,
    issue_time (of the run).
    """
    issue = utc(issue_time)
    params = {
        "ids": sorted({int(i) for i in series_ids}),
        "before": (issue - available_after).to_pydatetime(),
        "models": list(model_ids) if model_ids is not None else None,
        "lo": utc(lo if lo is not None else issue).to_pydatetime(),
        "hi": utc(hi).to_pydatetime(),
    }
    frame = db.fetch_df(_AS_ISSUED, params, conn=conn)
    for c in ("valid_ts", "issue_time"):
        frame[c] = pd.to_datetime(frame[c], utc=True)
    return frame
