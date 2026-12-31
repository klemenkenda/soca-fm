"""What every forecasting model is given and gives back (plan 13 part C).

    class Forecaster(Protocol):
        name: str; version: str; kind: str
        def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast: ...

A ``Context`` is everything that was known at ``issue_time`` and nothing else: it is built by
``soca_fm.forecast.dataset.build_context`` and a model never reads the store itself. Time runs on
a grid of whole steps. A grid point ``e`` stands for the step that ends there, ``(e - step, e]``:
``ctx.index`` holds the last ``L`` such points up to the issue time and ``ctx.future_index`` the
``H`` points after it. Values that are missing, or were not yet published at the issue time, are
NaN, the newest ones included: a model must cope with a context that ends in NaN.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from typing import Any, Protocol

import numpy as np
import pandas as pd

Array = np.ndarray[Any, np.dtype[np.float64]]

# inputs of the river gauges (forecast/runoff.py): read only by the models that name them
RIVER = ("runoff", "upstream")
CATCHMENT = ("catchment_rain", "catchment_temp", "catchment_snow")
# the same with the rain of the stations behind the issue time (forecast/station_rain.py)
STATIONS = tuple(f"{k}_stations" for k in ("runoff", *CATCHMENT))


@dataclasses.dataclass(frozen=True)
class SeriesInfo:
    """A target series as the registry describes it."""

    series_id: int
    key: str
    source: str
    quantity: str | None = None
    unit: str | None = None
    statistic: str = "instant"
    period: dt.timedelta | None = None
    time_label: str = "instant"
    entity_id: int | None = None
    entity_type: str | None = None
    lat: float | None = None
    lon: float | None = None
    elevation_m: float | None = None
    valid_min: float | None = None
    valid_max: float | None = None
    history: tuple[SeriesInfo, ...] = ()  # the same quantity of the same entity from older sources
    beside: SeriesInfo | None = None  # the gauge that fills the hours this sensor did not send (forecast/beside.py)


@dataclasses.dataclass
class Context:
    group: str
    issue_time: pd.Timestamp
    step: pd.Timedelta
    series: list[SeriesInfo]
    index: pd.DatetimeIndex  # L step ends, the last one at or before the issue time
    y: Array  # [series, L]
    future_index: pd.DatetimeIndex  # H step ends after the issue time
    past_covariates: dict[str, Array] = dataclasses.field(default_factory=dict)  # name -> [series, L]
    future_covariates: dict[str, Array] = dataclasses.field(default_factory=dict)  # name -> [series, H]
    season: int = 24  # steps in the main cycle
    inputs: dict[str, Any] = dataclasses.field(default_factory=dict)  # kept with the run
    wells: Any = None  # groundwater: the models and the weather at the wells (forecast/wells.py)

    @property
    def static(self) -> pd.DataFrame:
        """What does not change with time, one row per series."""
        keep = ("series_id", "quantity", "unit", "entity_type", "lat", "lon", "elevation_m")
        return pd.DataFrame([{k: getattr(s, k) for k in keep} for s in self.series], columns=list(keep))


@dataclasses.dataclass
class QuantileForecast:
    series_ids: list[int]
    index: pd.DatetimeIndex  # H step ends
    quantiles: list[float]
    values: Array  # [series, H, quantile]; NaN where the model gives no forecast


class Forecaster(Protocol):
    name: str
    version: str
    kind: str  # baseline | statistical | tsfm | ...

    def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast: ...


MIN_RESIDUALS = 30


def residual_quantiles(y: Array, lag: int, quantiles: list[float], min_n: int = MIN_RESIDUALS) -> Array:
    """Spread of ``y[t] - y[t - lag]`` over the context, per series: [series, quantile].

    The differences are centred on their median, so that added to a naive forecast they leave its
    middle where the textbook puts it. Fewer than ``min_n`` differences give NaN.
    """
    n = y.shape[0]
    out = np.full((n, len(quantiles)), np.nan)
    if lag < 1 or lag >= y.shape[1]:
        return out
    d = y[:, lag:] - y[:, :-lag]
    enough = np.isfinite(d).sum(axis=1) >= min_n
    if enough.any():
        d = d[enough]
        centred = d - np.nanmedian(d, axis=1, keepdims=True)
        out[enough] = np.nanquantile(centred, quantiles, axis=1).T
    return out


def last_valid(y: Array) -> tuple[np.ndarray[Any, np.dtype[np.intp]], Array]:
    """Per series: the position of the newest value (-1: none) and the value."""
    ok = np.isfinite(y)
    length = y.shape[1]
    pos = np.where(ok.any(axis=1), length - 1 - np.argmax(ok[:, ::-1], axis=1), -1)
    value = np.where(pos >= 0, y[np.arange(y.shape[0]), np.maximum(pos, 0)], np.nan)
    return pos, value
