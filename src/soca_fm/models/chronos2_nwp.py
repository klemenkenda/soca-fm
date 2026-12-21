"""Chronos-2 given the weather forecasts of the group as known future (plan 13 steps 4 and 7).

The same pretrained model as ``chronos2``, nothing trained; it also reads the fields that
``forecast/weather.py`` puts into the context. A group that names no covariates cannot run it.
"""

from __future__ import annotations

from typing import Any

from .chronos2 import Chronos2


def make(**params: Any) -> Chronos2:
    return Chronos2(**{"name": "chronos2_nwp", "covariates": True, **params})
