"""The temperature of a river over the next four days: what the equations are given, and the equations (D-234).

The daily mean moves towards the temperature of the air. One linear equation for each day ahead says how far it moves from
the last one known, from the air of ECMWF's forecast (of the day behind and of the days ahead), the change since the
day before and the season. Only the change is forecast, so that a sensor of a few days' age can start from its own last value.

The equations were fitted on ARSO's daily means at three gauges of the Sora rivers in 2023 and 2024 with ECMWF's forecasts as they
were issued (``scripts/fit_water_temp.py``). The band is what they missed by in months that they had not seen, apart for
the cold and the warm half of the year. Fit and live forecast use the same ``features``, so the two cannot drift apart.
"""

from __future__ import annotations

import dataclasses
import functools
import json
from pathlib import Path

import numpy as np

from soca_fm.models.base import Array

FILE = Path(__file__).with_name("water_temp.json")
AHEAD = 4
COLD = (11, 12, 1, 2, 3)  # months of the cold half: its errors are larger


def features(last: Array, before: Array, air: Array, ahead: Array, day: Array, k: int) -> Array:
    """[case, feature] for the ``k``-th day ahead, all in deg C. ``last``, ``before``: the last known daily mean of the water and
    that of the day before; ``air``: the air of the last known day; ``ahead``: that of the days ahead, [case, k or
    more]; ``day``: the day of the year of the first day ahead."""
    turn = 2 * np.pi * np.asarray(day, float) / 365.25
    warmer = ahead[:, :k].mean(1) - last
    return np.column_stack([
        air - last, warmer, ahead[:, k - 1] - last, last - before, np.sin(turn), np.cos(turn),
        warmer * np.sin(turn), warmer * np.cos(turn),
    ])  # fmt: skip


@dataclasses.dataclass(frozen=True)
class Fit:
    start: Array  # [day ahead]
    weights: Array  # [day ahead, feature]
    levels: Array  # the quantiles of the band
    band: Array  # deg C: [cold or warm half, day ahead, quantile]
    days: int  # it was learned from so many
    version: str

    def change(self, last: Array, before: Array, air: Array, ahead: Array, day: Array) -> Array:
        """deg C from the last known daily mean, [case, day ahead]; NaN where something is not known."""
        return np.stack([self.start[k - 1] + features(last, before, air, ahead, day, k) @ self.weights[k - 1]
                         for k in range(1, ahead.shape[1] + 1)], axis=1)  # fmt: skip

    def spread(self, month: int, days: int, quantiles: list[float]) -> Array:
        """[day ahead, quantile] in deg C around the forecast."""
        side = self.band[0 if month in COLD else 1]
        return np.array([np.interp(quantiles, self.levels, side[k]) for k in range(days)])


@functools.lru_cache(maxsize=1)
def fitted(file: Path = FILE) -> Fit:
    d = json.loads(file.read_text(encoding="utf-8"))
    arrays = {k: np.array(d[k], dtype=float) for k in ("start", "weights", "levels", "band")}
    return Fit(**arrays, days=int(d["days"]), version=str(d["version"]))
