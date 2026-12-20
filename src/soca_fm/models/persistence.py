"""Persistence: the newest known value stays.

The quantiles come from the context itself: how far the series moved in ``h`` steps, over all
pairs of values ``h`` steps apart, where ``h`` counts from the newest known value (so a series
whose last hours are not yet published gets the wider spread it deserves).
"""

from __future__ import annotations

import numpy as np

from .base import Context, QuantileForecast, last_valid, residual_quantiles


class Persistence:
    name = "persistence"
    version = "1"
    kind = "baseline"

    def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast:
        y = ctx.y
        n, length = y.shape
        out = np.full((n, horizon, len(quantiles)), np.nan)
        pos, value = last_valid(y)
        gap = np.where(pos >= 0, length - 1 - pos, 0)  # steps between the newest value and the end of the context
        have = pos >= 0
        for h in range(1, horizon + int(gap.max(initial=0)) + 1):
            k = h - gap  # the step of the forecast this distance belongs to, per series
            rows = np.flatnonzero(have & (k >= 1) & (k <= horizon))
            if not len(rows):
                continue
            spread = residual_quantiles(y[rows], h, quantiles)
            out[rows, k[rows] - 1, :] = value[rows, None] + spread
        return QuantileForecast([s.series_id for s in ctx.series], ctx.future_index[:horizon], list(quantiles), out)


def make() -> Persistence:
    return Persistence()
