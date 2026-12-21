"""Chronos-2 for river gauges, given what comes down the river (plan 13; D-102).

The mean, quantile by quantile, of three forecasts of the same pretrained model, nothing trained:

- from the gauge's own record alone, as ``chronos2``;
- given also the flow that a snow-and-runoff model of the catchment simulates, ahead with ECMWF's
  rain and temperature (``forecast/runoff.py``);
- given that and the discharge measured at the gauges next upstream.

The first is best in quiet weather and blind to rain that has not fallen; the others see a flood
coming and wander when nothing happens. Their mean was better than the first in quiet and in wet times.
A gauge without a simulated flow gets the same forecast three times: that of ``chronos2``.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import numpy as np

from .base import Context, QuantileForecast
from .chronos2 import RIVER, Chronos2


class Chronos2Runoff:
    name = "chronos2_runoff"
    version = "1"
    kind = "tsfm"
    runoff = True  # run.py fetches the inputs for the models that say so

    def __init__(self, **params: Any):
        self.members = [
            Chronos2(**params),
            Chronos2(**{**params, "covariates": True, "fields": RIVER[:1]}),
            Chronos2(**{**params, "covariates": True, "fields": RIVER}),
        ]
        self.stats: dict[str, Any] = {}

    def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast:
        if "runoff" not in ctx.future_covariates:
            raise ValueError(f"{self.name} reads the simulated flow and the context of {ctx.group} has none")
        got = [m.predict(ctx, horizon, quantiles) for m in self.members]
        stats = [m.stats for m in self.members]
        self.stats = {**stats[-1], "members": len(got), "seconds": round(sum(s.get("seconds", 0) for s in stats), 3)}
        return dataclasses.replace(got[0], values=np.mean([f.values for f in got], axis=0))


def make(**params: Any) -> Chronos2Runoff:
    return Chronos2Runoff(**params)
