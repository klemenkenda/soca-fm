"""Seasonal naive: the value one cycle earlier (same hour yesterday, or last week).

This is the reference every other model is measured against (plan 13 step 14), so it is the
textbook method and nothing more. Where the value one cycle back is missing or not yet published
it takes the one two cycles back, and so on. The quantiles come from the context: the spread of
``y[t] - y[t - c * season]`` for the number of cycles ``c`` that was used.
"""

from __future__ import annotations

import numpy as np

from .base import Context, QuantileForecast, residual_quantiles

MAX_CYCLES_BACK = 8


class SeasonalNaive:
    name = "seasonal_naive"
    version = "1"
    kind = "baseline"

    def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast:
        y, m = ctx.y, ctx.season
        n, length = y.shape
        out = np.full((n, horizon, len(quantiles)), np.nan)
        most = min(MAX_CYCLES_BACK + (horizon - 1) // m, (length + horizon - 1) // m)
        spread = {c: residual_quantiles(y, m * c, quantiles) for c in range(1, most + 1)}
        for k in range(1, horizon + 1):
            todo = np.ones(n, dtype=bool)
            for c in range((k - 1) // m + 1, most + 1):
                p = length - 1 + k - m * c  # where in the context the value c cycles before step k is
                if p < 0:
                    break
                take = todo & np.isfinite(y[:, p]) & np.isfinite(spread[c][:, 0])
                out[take, k - 1, :] = y[take, p, None] + spread[c][take]
                todo &= ~take
                if not todo.any():
                    break
        return QuantileForecast([s.series_id for s in ctx.series], ctx.future_index[:horizon], list(quantiles), out)


def make() -> SeasonalNaive:
    return SeasonalNaive()
