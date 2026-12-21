"""ETS, exponential smoothing chosen by information criterion (plan 13 step 6).

One model is fitted per series on its context, with ``statsmodels``: additive errors, the
group's cycle as an additive season, and either no trend or a damped one, whichever has the
smaller AICc. The method cannot read gaps, so gaps inside a context are filled by a straight line
between their neighbours; a context that ends in values not yet published is cut at its newest
value and the forecast is made that much longer (the same rule as in ``persistence``). The
quantiles are the method's own prediction intervals, which are symmetric around the forecast.

``statsmodels`` and not ``statsforecast`` (which the plan names): the latter asks for pandas 2,
the corpus runs on pandas 3 (D-057). Cycles longer than a day (the week of the power group) are
beyond what is fitted here; for those MSTL is the plan's choice. Needs the extra ``models``.
"""

from __future__ import annotations

import time
import warnings
from typing import Any

import numpy as np
import pandas as pd

from .base import Array, Context, QuantileForecast, last_valid

MIN_CYCLES = 3  # cycles of known values a series needs to be fitted
MAX_SEASON = 24  # the longest cycle fitted
TRENDS: tuple[dict[str, Any], ...] = ({"trend": None}, {"trend": "add", "damped_trend": True})


def _filled(y: Array) -> Array:
    """The series from its first to its last known value, gaps filled by a straight line."""
    ok = np.flatnonzero(np.isfinite(y))
    part = y[ok[0] : ok[-1] + 1]
    gaps = ~np.isfinite(part)
    if gaps.any():
        at = np.arange(len(part))
        part = part.copy()
        part[gaps] = np.interp(at[gaps], at[~gaps], part[~gaps])
    return part.astype(np.float64)


def _fit(y: Array, season: int, h: int, quantiles: list[float]) -> Array | None:
    """[h, quantile] of the better of the two fits, or None where neither can be made."""
    from statsmodels.tsa.exponential_smoothing.ets import ETSModel

    seasonal = 1 < season <= MAX_SEASON and len(y) >= MIN_CYCLES * season
    extra: dict[str, Any] = {"seasonal": "add", "seasonal_periods": season} if seasonal else {}
    series = pd.Series(y)
    best = None
    for trend in TRENDS:
        try:
            fit = ETSModel(series, error="add", initialization_method="heuristic", **trend, **extra).fit(disp=False)
        except Exception:
            continue  # a series one form cannot be fitted to may still take the other
        if np.isfinite(fit.aicc) and (best is None or fit.aicc < best.aicc):
            best = fit
    if best is None:
        return None
    prediction = best.get_prediction(start=len(y), end=len(y) + h - 1)
    mean = np.asarray(prediction.predicted_mean, dtype=np.float64)
    out = np.empty((h, len(quantiles)))
    for j, q in enumerate(quantiles):
        if abs(q - 0.5) < 1e-9:
            out[:, j] = mean
        else:
            edges = np.asarray(prediction.pred_int(alpha=1 - abs(1 - 2 * q)), dtype=np.float64)
            out[:, j] = edges[:, 0 if q < 0.5 else 1]
    return out if np.isfinite(out).all() else None


class Ets:
    name = "ets"
    version = "1"
    kind = "statistical"

    def __init__(self) -> None:
        self.stats: dict[str, Any] = {}

    def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast:
        y = ctx.y
        n, length = y.shape
        out = np.full((n, horizon, len(quantiles)), np.nan)
        pos, _ = last_valid(y)
        need = MIN_CYCLES * min(ctx.season, MAX_SEASON)
        rows = np.flatnonzero((pos >= 0) & (np.isfinite(y).sum(axis=1) >= need))
        failed = 0
        t = time.perf_counter()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # the optimiser says so for every flat series
            for r in rows:
                gap = length - 1 - int(pos[r])
                got = _fit(_filled(y[r]), ctx.season, horizon + gap, quantiles)
                if got is None:
                    failed += 1
                else:
                    out[r] = got[gap : gap + horizon]
        self.stats = {"series": len(rows), "failed": failed, "seconds": round(time.perf_counter() - t, 3)}
        return QuantileForecast([s.series_id for s in ctx.series], ctx.future_index[:horizon], list(quantiles), out)


def make() -> Ets:
    return Ets()
