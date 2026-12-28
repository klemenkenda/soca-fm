"""Bands that hold what they say (plan 13, acceptance: the 10-90 % band covers 70 to 90 %).

A model's band may be too narrow or too wide for a group. The remedy is the simplest conformal
one: every quantile is moved away from (or towards) the median by one factor per lead bucket, the
same for all series of the group. The factor is read off a back-test: for each scored cell, how
many half-widths of the band the measured value lay from the median (``stretch``); the factor is
the 80th percentile of that, the number by which the band must be multiplied to have held 80 % of
the values. It is written into ``targets.yaml`` by hand (``calibration`` of a group), so that it
is reviewed like code, and it must be judged on issue times after the ones it was read from.

The median is never moved: the error scores of a model do not change, only its band.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Collection, Mapping
from typing import Any

import numpy as np
import pandas as pd

from soca_fm.models.base import QuantileForecast

from .targets import lead_bucket

TARGET = 0.8  # what the 10-90 % band should hold


def stretch(y: Any, p10: Any, p50: Any, p90: Any) -> np.ndarray[Any, np.dtype[np.float64]]:
    """How many half-widths of the band each measured value lies from the median."""
    y, p10, p50, p90 = (np.asarray(a, dtype=np.float64) for a in (y, p10, p50, p90))
    below = y < p50
    half = np.where(below, p50 - p10, p90 - p50)
    away = np.abs(y - p50)
    with np.errstate(divide="ignore", invalid="ignore"):
        widths: np.ndarray[Any, np.dtype[np.float64]] = np.where(
            away == 0, 0.0, np.where(half > 0, away / half, np.inf)
        )
    return widths


def factors(cells: pd.DataFrame, target: float = TARGET) -> dict[str, dict[int, float]]:
    """model -> lead bucket -> the factor that would have made the band hold ``target`` of the cells."""
    out: dict[str, dict[int, float]] = {}
    if not len(cells):
        return out
    for (model, bucket), part in cells.groupby(["model", "lead_bucket"]):
        k = float(np.quantile(part["stretch"].to_numpy(), target))
        if np.isfinite(k):
            out.setdefault(str(model), {})[int(bucket)] = round(k, 3)
    return out


def widen(
    fc: QuantileForecast, by: Mapping[int, float], step: pd.Timedelta, only: Collection[int] | None = None
) -> QuantileForecast:
    """Every quantile moved from the median by the factor of its lead bucket (1 where none is given); ``only``: of
    these series."""
    if not by or 0.5 not in fc.quantiles:
        return fc
    lead_h = np.ceil(np.arange(1, len(fc.index) + 1) * (step / pd.Timedelta("1h")) - 1e-9)
    k = np.array([by.get(int(b), 1.0) for b in lead_bucket(lead_h)])[None, :, None]
    if only is not None:
        k = np.where(np.isin(fc.series_ids, list(only))[:, None, None], k, 1.0)
    middle = fc.values[:, :, [fc.quantiles.index(0.5)]]
    return dataclasses.replace(fc, values=middle + k * (fc.values - middle))
