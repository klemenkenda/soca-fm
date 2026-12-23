"""What-if runs (plan 14, docs/SCENARIOS.md): stated assumptions, computed consequences, their limits.

    base.py        what a scenario type is, what it writes, the list of indicators, the limits all share
    exposure.py    type 1: what lies inside a footprint
    closure.py     type 2: closed roads, and the ways to hospitals and fire stations
    breaks.py      the state roads on which one break does the most, computed after each import (not a type)
    worker.py      the service: runs what the queue ``scenario`` holds

A type is a class in ``TYPES``. ``scenario.type`` names it, ``scenario.spec`` holds its assumptions.
"""

from __future__ import annotations

from .base import INDICATORS, BadSpec, ScenarioType
from .closure import RoadClosure
from .exposure import Exposure

TYPES: dict[str, ScenarioType] = {t.code: t for t in (Exposure(), RoadClosure())}

__all__ = ["INDICATORS", "TYPES", "BadSpec", "ScenarioType"]
