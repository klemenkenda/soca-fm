"""The level of Lake Cerknica in the next ten days: what the trees are given, and the trees (D-146).

One set of gradient-boosted trees says how far the daily mean at Dolenje Jezero moves from the last one known, from
the level and its changes of the last week, the rain of the last 1 to 90 days, the rain that is forecast up to the day,
and the season. It was fitted on 1990 to 2024 with the rain of ERA5-Land (``scripts/fit_cerknica_level.py``); live it
reads ECMWF's forecast as issued, and for the days behind the first day of each earlier run.

The band is what a fit on 1990 to 2022 missed by with ECMWF's own forecasts of 2023 and 2024, apart for much and for
little rain ahead, and widened until it held 9 of 10 values in either year. Fit and live forecast use the same ``features``, so the two cannot drift apart.
"""

from __future__ import annotations

import dataclasses
import functools
from pathlib import Path
from typing import Any

import numpy as np

from soca_fm.models.base import Array

FILE = Path(__file__).with_name("lake_level.npz")
AHEAD = 10
BACK = 90  # days of rain behind that are read
CHANGES = (1, 2, 3, 7)  # days over which the change of the level is taken
SUMS = (1, 3, 7, 15, 30, 90)  # days over which the rain behind is summed


def _sum(rain: Array, days: int) -> Array:
    """The rain of the last days; NaN when half of them or more are not known."""
    part = rain[:, -days:]
    return np.where(np.isfinite(part).sum(1) >= days // 2 + 1, np.nansum(part, axis=1), np.nan)


def features(level: Array, rain: Array, ahead: Array, day: Array, k: int) -> Array:
    """[case, feature] for the ``k``-th day ahead. ``level``: daily means in cm to the last known, [case, 8 or more];
    ``rain``: mm of the days behind, [case, BACK]; ``ahead``: mm of the days ahead, [case, k or more]; ``day``: the
    day of the year of the first day ahead."""
    last = level[:, -1]
    turn = 2 * np.pi * (np.asarray(day, float) + k - 1) / 365.25
    return np.column_stack([
        last, *(last - level[:, -1 - d] for d in CHANGES), *(_sum(rain, d) for d in SUMS),
        np.full(len(last), float(k)), ahead[:, :k].sum(1), ahead[:, k - 1], ahead[:, k - 2] if k > 1 else rain[:, -1],
        ahead[:, :k] @ np.arange(k, 0, -1.0), np.sin(turn), np.cos(turn),
    ])  # fmt: skip


@dataclasses.dataclass(frozen=True)
class Trees:
    start: float
    roots: Any  # the first node of each tree
    feature: Any  # -1: a leaf
    threshold: Any
    left: Any
    right: Any
    missing_left: Any
    value: Any
    rain_factor: float  # ECMWF's rain at the lake is a little less than that of ERA5-Land
    levels: Any  # the quantiles of the band
    band: Any  # cm: [little or much rain ahead, day ahead, quantile]
    much: float  # mm of rain ahead from which on it is much
    version: str

    def of(self, x: Array) -> Array:
        """The sum of the trees for every row."""
        at = np.repeat(self.roots[None, :], len(x), axis=0)
        row = np.arange(len(x))[:, None]
        while (self.feature[at] >= 0).any():
            f = self.feature[at]
            v = x[row, np.maximum(f, 0)]
            go = np.where(np.isnan(v), self.missing_left[at], v <= self.threshold[at])
            at = np.where(f < 0, at, np.where(go, self.left[at], self.right[at]))
        return np.asarray(self.start + self.value[at].sum(1))

    def change(self, level: Array, rain: Array, ahead: Array, day: Array) -> Array:
        """cm from the last known level, [case, day ahead]; NaN where the level or the rain ahead is not known."""
        days = ahead.shape[1]
        out = np.stack([self.of(features(level, rain, ahead, day, k)) * np.sqrt(k) for k in range(1, days + 1)], axis=1)
        out[np.isnan(level[:, -1])] = np.nan
        out[np.isnan(np.cumsum(ahead, axis=1))] = np.nan
        return out

    def bands(self, change: Array, ahead: Array, quantiles: list[float]) -> Array:
        """[case, day ahead, quantile] in cm from the last known level."""
        much = (np.nan_to_num(np.cumsum(ahead, axis=1)) > self.much).astype(int)
        spread = np.array([[np.interp(quantiles, self.levels, b) for b in side] for side in self.band])
        days = np.arange(change.shape[1])
        return np.asarray(change[..., None] + spread[much, days[None, :]])


@functools.lru_cache(maxsize=1)
def trees(file: Path = FILE) -> Trees:
    with np.load(file, allow_pickle=False) as z:
        d = {k: z[k] for k in z.files}
    for name in ("start", "rain_factor", "much"):
        d[name] = float(d[name])
    return Trees(**{**d, "version": str(d["version"])})
