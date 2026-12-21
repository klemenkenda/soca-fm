"""ETS, exponential smoothing chosen by information criterion (plan 13 step 6).

One model is fitted per series on its context, by ``statsforecast``'s AutoETS: the error and the
trend are chosen by the method, the season is additive with the group's cycle. The method cannot
read gaps, so gaps inside a context are filled by a straight line between their neighbours; a
context that ends in values not yet published is cut at its newest value and the forecast is made
that much longer (the same rule as in ``persistence``). The quantiles are the method's own
prediction intervals, which are symmetric around the forecast.

Cycles longer than a day (the week of the power group) are beyond what the method fits; for those
MSTL is the plan's choice. Needs the extra ``models``.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np

from .base import Array, Context, QuantileForecast, last_valid

MIN_VALUES = 3  # cycles of known values a series needs to be fitted
MAX_SEASON = 24  # the longest cycle the method fits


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


def _levels(quantiles: list[float]) -> dict[float, tuple[int, str] | None]:
    """For each quantile, the prediction interval (in per cent) whose edge it is, and which edge."""
    out: dict[float, tuple[int, str] | None] = {}
    for q in quantiles:
        level = round(abs(1 - 2 * q) * 100)
        out[q] = None if level == 0 else (level, "lo" if q < 0.5 else "hi")
    return out


class Ets:
    name = "ets"
    version = "1"
    kind = "statistical"

    def __init__(self, spec: str = "ZZA", workers: int = 8):
        self.spec = spec
        self.workers = workers
        self.stats: dict[str, Any] = {}

    def _one(self, y: Array, season: int, h: int, levels: list[int]) -> dict[str, Array] | None:
        from statsforecast.models import AutoETS

        seasonal = 1 < season <= MAX_SEASON and len(y) >= MIN_VALUES * season
        spec = self.spec if seasonal else self.spec[:2] + "N"
        try:
            got: dict[str, Array] = AutoETS(season_length=season if seasonal else 1, model=spec).forecast(
                y, h=h, level=levels
            )
        except Exception:
            return None
        return got

    def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast:
        y = ctx.y
        n, length = y.shape
        out = np.full((n, horizon, len(quantiles)), np.nan)
        pos, _ = last_valid(y)
        need = MIN_VALUES * min(ctx.season, MAX_SEASON)
        rows = [int(r) for r in np.flatnonzero((pos >= 0) & (np.isfinite(y).sum(axis=1) >= need))]
        edges = _levels(quantiles)
        levels = sorted({e[0] for e in edges.values() if e})
        t = time.perf_counter()

        def work(r: int) -> tuple[int, dict[str, Array] | None]:
            gap = length - 1 - int(pos[r])
            return r, self._one(_filled(y[r]), ctx.season, horizon + gap, levels)

        failed = 0
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for r, got in pool.map(work, rows):
                if got is None:
                    failed += 1
                    continue
                gap = length - 1 - int(pos[r])
                for j, q in enumerate(quantiles):
                    edge = edges[q]
                    column = got["mean"] if edge is None else got[f"{edge[1]}-{edge[0]}"]
                    out[r, :, j] = column[gap : gap + horizon]
        self.stats = {
            "series": len(rows),
            "failed": failed,
            "seconds": round(time.perf_counter() - t, 3),
            "spec": self.spec,
        }
        return QuantileForecast([s.series_id for s in ctx.series], ctx.future_index[:horizon], list(quantiles), out)


def make(**params: Any) -> Ets:
    return Ets(**params)
