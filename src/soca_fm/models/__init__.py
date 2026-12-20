"""Forecasting models behind one interface (plan 13 part C).

A model is one file in this package with a function ``make(**params)`` that returns a
``Forecaster``, and one line in ``forecast/targets.yaml`` that names the file. Nothing else changes.

    from soca_fm import models
    model = models.load("seasonal_naive")
"""

from __future__ import annotations

import importlib
import re
from typing import Any

from .base import Context, Forecaster, QuantileForecast, SeriesInfo


def load(name: str, **params: Any) -> Forecaster:
    """The model of the file ``models/<name>.py``. Its libraries are imported only now."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or name in ("base",):
        raise ValueError(f"not a model name: {name!r}")
    try:
        module = importlib.import_module(f"{__name__}.{name}")
    except ModuleNotFoundError as e:
        if e.name == f"{__name__}.{name}":
            raise ValueError(f"no such model: {name!r} (there is no models/{name}.py)") from None
        raise
    model: Forecaster = module.make(**params)
    return model


__all__ = ["Context", "Forecaster", "QuantileForecast", "SeriesInfo", "load"]
