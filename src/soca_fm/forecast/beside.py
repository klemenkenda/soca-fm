"""A young sensor that stands beside a gauge: its own values lead, and the gauge fills the hours it did not send (D-238).

``targets.yaml`` says which series stands beside which (``beside``). The sensor's values are taken as means of hours. An hour
without any gets that of the gauge plus the difference of the two, which is their mean difference over the hours
that both have of the last three days. With fewer than six such hours the difference is not known: nothing is added, and the
band is widened by what two instruments in one river may differ.

Only the start of a forecast is filled. What a forecast is judged by (``score.py``) are the sensor's own values alone.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from collections.abc import Sequence
from statistics import NormalDist
from typing import Any, Protocol

import numpy as np
import pandas as pd

from soca_fm.models.base import QuantileForecast, SeriesInfo

HOUR = pd.Timedelta("1h")
NEWEST = pd.Timedelta("3D")  # the difference is taken from so long before the issue time
SHARED = 6  # hours that both must have
UNKNOWN = 0.3  # the spread of a difference that is not known, in the unit of the series: a temperature, deg C
STEPS = 2  # the last so many steps are what a forecast starts from: of these the filled hours are counted
STARTS = ("period_start", "local_day")


class Lags(Protocol):
    def lag(self, source: str) -> pd.Timedelta: ...


def hourly(rows: pd.DataFrame, info: SeriesInfo, issue: pd.Timestamp, lags: Lags | None) -> pd.Series:
    """The means of the hours by their end, of the values known at the issue time and inside the valid range."""
    of = rows[(rows["series_id"] == info.series_id) & rows["value"].notna()]
    end = pd.DatetimeIndex(of["ts"])
    if info.time_label in STARTS and info.period:
        end = end + pd.Timedelta(info.period)
    value = of["value"].to_numpy(dtype=float)
    lo, hi = (
        (-np.inf if info.valid_min is None else info.valid_min),
        (np.inf if info.valid_max is None else info.valid_max),
    )
    known = np.asarray(end + (lags.lag(info.source) if lags else pd.Timedelta(0)) <= issue)
    keep = known & (value >= lo) & (value <= hi)
    return pd.Series(value[keep], index=end[keep].ceil("h")).groupby(level=0).mean()


def filled(
    rows: pd.DataFrame, series: Sequence[SeriesInfo], issue: pd.Timestamp, lags: Lags | None, step: pd.Timedelta
) -> tuple[pd.DataFrame, list[SeriesInfo], dict[str, dict[str, Any]]]:
    """The rows with those of each sensor beside a gauge made whole, the series as the grid is to read them, and what
    was done: {series: gauge, hours filled of the hours it starts from, hours shared, spread of the difference}."""
    out, parts, said = [], [], {}
    for s in series:
        if s.beside is None:
            out.append(s)
            continue
        own = hourly(rows, s, issue, lags)
        gauge = hourly(rows, s.beside, issue, lags)
        for older in s.beside.history:
            gauge = gauge.combine_first(hourly(rows, older, issue, lags))
        apart = (own - gauge).dropna()
        apart = apart[apart.index > issue - NEWEST]
        known = len(apart) >= SHARED
        whole = own.combine_first(gauge + (apart.mean() if known else 0.0)).dropna()
        last = issue.floor(step)
        start = whole[(whole.index > last - STEPS * step) & (whole.index <= last)]
        said[str(s.series_id)] = {
            "gauge": s.beside.series_id,
            "filled_hours": int((~start.index.isin(own.index)).sum()),
            "hours": len(start),
            "shared_hours": len(apart),
            "spread": round(float(apart.std()) if known else UNKNOWN, 3),
        }
        parts.append(pd.DataFrame({"series_id": s.series_id, "ts": whole.index, "value": whole.to_numpy()}))
        out.append(dataclasses.replace(s, period=dt.timedelta(hours=1), time_label="period_end", history=()))
    if not said:
        return rows, out, said
    others = rows.loc[~rows["series_id"].isin([int(i) for i in said]), ["series_id", "ts", "value"]]
    parts = [p.astype({"ts": others["ts"].dtype}) for p in parts if len(p)]
    return pd.concat([p for p in (others, *parts) if len(p)] or [others], ignore_index=True), out, said


def widen(fc: QuantileForecast, said: dict[str, dict[str, Any]]) -> QuantileForecast:
    """The band with the spread of the difference in it, by the share of the start that was filled."""
    if not said:
        return fc
    values = fc.values.copy()
    turn = np.array([NormalDist().inv_cdf(q) for q in fc.quantiles])
    for i, series_id in enumerate(fc.series_ids):
        of = said.get(str(series_id))
        if of is None or not of["hours"]:
            continue
        middle = values[i][:, [int(np.argmin(np.abs(np.array(fc.quantiles) - 0.5)))]]
        more = turn * of["spread"] * of["filled_hours"] / of["hours"]
        values[i] = middle + np.sign(turn) * np.hypot(values[i] - middle, more)
    return dataclasses.replace(fc, values=values)
