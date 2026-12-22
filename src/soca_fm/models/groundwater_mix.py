"""Groundwater level of the next seven days: an LSTM, a small network and trees of each well, averaged (plan 13; D-121).

The inputs and the three models are in ``forecast/wells.py``. Each says how far the daily mean moves from the
last one known; their mean is taken, and the band is what the mix missed by on 2024 and 2025. A well
that was not in the archive the models were fitted on has no forecast.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

from .base import Context, QuantileForecast, last_valid

_CODE = re.compile(r"^arso:hydro:ground:([^:]+):")


class GroundwaterMix:
    name = "groundwater_mix"
    version = "1"
    kind = "statistical"
    wells = True

    def __init__(self) -> None:
        self.stats: dict[str, Any] = {}

    def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast:
        from soca_fm.forecast import wells

        if ctx.wells is None:
            raise ValueError(f"{self.name} needs the weather at the wells")
        if ctx.step != pd.Timedelta("1D") or horizon != wells.AHEAD:
            raise ValueError(f"{self.name} forecasts {wells.AHEAD} days by the day")
        net, forcing = ctx.wells
        if forcing.last + ctx.step != ctx.index[-1]:
            raise ValueError(f"the weather ends on {forcing.last}, the levels on {ctx.index[-1]}")
        out = np.full((len(ctx.series), horizon, len(quantiles)), np.nan)
        known = {c: i for i, c in enumerate(net.codes)}
        level = np.full((len(net.codes), ctx.y.shape[1]), np.nan)  # m; every well informs its neighbours
        rows = {}
        for i, s in enumerate(ctx.series):
            code = m[1] if (m := _CODE.match(s.key)) else ""
            if code in known:
                level[known[code]] = ctx.y[i] / 100
                if code in net.row:
                    rows[i] = known[code]
        self.stats = {"wells": len(rows), "net": net.version, "weather": forcing.info}
        if rows:
            here, at = list(rows), list(rows.values())
            band = net.bands(net.forecast(level, forcing), quantiles)
            last = last_valid(wells.held(level[at]))[1]
            out[here] = (last[:, None, None] + band[at]) * 100
        return QuantileForecast([s.series_id for s in ctx.series], ctx.future_index[:horizon], list(quantiles), out)


def make() -> GroundwaterMix:
    return GroundwaterMix()
