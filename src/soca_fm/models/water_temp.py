"""The temperature of a river in the next four days, from its last daily means and ECMWF's air temperature (D-234).

The inputs and the equations are in ``forecast/water_temp.py``. Without ECMWF's temperature there is no forecast.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .base import Context, QuantileForecast

ZERO = 273.15  # the store has ECMWF's temperature in kelvin


class WaterTemp:
    name = "water_temp"
    version = "1"
    kind = "statistical"
    covariates = True

    def __init__(self) -> None:
        self.stats: dict[str, Any] = {}

    def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast:
        from soca_fm.forecast import water_temp as water

        if ctx.step != pd.Timedelta("1D") or horizon > water.AHEAD:
            raise ValueError(f"{self.name} forecasts at most {water.AHEAD} days by the day")
        if "air" not in ctx.future_covariates:
            raise ValueError(f"{self.name} needs the forecast of the air temperature")
        fit = water.fitted()
        first = ctx.future_index[0] - ctx.step  # a point of the grid is the end of its day
        self.stats = {"fit": fit.version, "learned_from_days": fit.days}
        last, before = ctx.y[:, -1], ctx.y[:, -2]
        air = ctx.past_covariates["air"][:, -1] - ZERO
        ahead = ctx.future_covariates["air"][:, :horizon] - ZERO
        change = fit.change(last, before, air, ahead, np.full(len(last), first.day_of_year))
        out = (last[:, None] + change)[..., None] + fit.spread(first.month, horizon, quantiles)
        return QuantileForecast([s.series_id for s in ctx.series], ctx.future_index[:horizon], list(quantiles), out)


def make() -> WaterTemp:
    return WaterTemp()
