"""The level of Lake Cerknica in the next ten days: trees over the level, the rain behind and the rain ahead (D-146).

The inputs and the trees are in ``forecast/lake_level.py``. Without ECMWF's rain there is no forecast.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

from .base import Context, QuantileForecast

LAKE = re.compile(r"^soca:cerknica:level:daily$")


class LakeLevel:
    name = "lake_level"
    version = "1"
    kind = "statistical"
    covariates = True

    def __init__(self) -> None:
        self.stats: dict[str, Any] = {}

    def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast:
        from soca_fm.forecast import lake_level as lake

        if ctx.step != pd.Timedelta("1D") or horizon > lake.AHEAD:
            raise ValueError(f"{self.name} forecasts at most {lake.AHEAD} days by the day")
        if "rain" not in ctx.future_covariates:
            raise ValueError(f"{self.name} needs the rain forecast")
        out = np.full((len(ctx.series), horizon, len(quantiles)), np.nan)
        net = lake.trees()
        rows = [i for i, s in enumerate(ctx.series) if LAKE.match(s.key)]
        self.stats = {"trees": len(net.roots), "fit": net.version}
        if rows:
            mm = 1000 * net.rain_factor  # the store has ECMWF's rain in metres, the trees were fitted on millimetres
            rain = ctx.past_covariates["rain"][rows][:, -lake.BACK :] * mm
            ahead = ctx.future_covariates["rain"][rows][:, :horizon] * mm
            level = ctx.y[rows]
            first = (ctx.future_index[0] - ctx.step).day_of_year
            change = net.change(level, rain, ahead, np.full(len(rows), first))
            out[rows] = level[:, -1][:, None, None] + net.bands(change, ahead, quantiles)
        return QuantileForecast([s.series_id for s in ctx.series], ctx.future_index[:horizon], list(quantiles), out)


def make() -> LakeLevel:
    return LakeLevel()
