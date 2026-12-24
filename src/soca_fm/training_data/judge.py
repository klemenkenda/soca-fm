"""Whether a measured series can be learned from, and what of it (D-207). Numbers in, a judgement out; no database here.

A series is an array on its steps of an hour or a day, from its first value to its last, NaN where nothing is known.
Readings of a sensor that stands still are taken out first. A long hole does not spoil what lies on both sides of it:
the array is cut there, and every **stretch** long enough for a context and a forecast is used. Length does not throw a
series out, it sorts (``sets.py``): one model learns from all of them together.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

A = np.ndarray[Any, Any]


@dataclass(frozen=True)
class Reason:
    """Why a series is left out. The page words ``code``; ``n`` is what was found, ``of`` what is asked."""

    code: str
    n: float | None = None
    of: float | None = None


@dataclass
class Found:
    known: A  # which steps have a value that can be used
    stretches: list[tuple[int, int]] = field(default_factory=list)  # first and one past the last step
    stuck: float = 0.0  # share of the values that stood still and were taken out
    distinct: int = 0
    reason: Reason | None = None

    @property
    def used(self) -> A:
        out = np.zeros(len(self.known), dtype=bool)
        for a, b in self.stretches:
            out[a:b] = self.known[a:b]
        return out


def runs(mask: A) -> tuple[A, A]:
    """First and one-past-last positions of the stretches where ``mask`` is true."""
    edge = np.flatnonzero(np.diff(np.concatenate(([False], mask, [False])).astype(np.int8)))
    return edge[::2], edge[1::2]


def stretches(known: A, hole: int, least: int, filled: float) -> list[tuple[int, int]]:
    """What lies between holes longer than ``hole`` steps, is ``least`` steps long and has the share ``filled``."""
    a, b = runs(~known)
    big = b - a > hole
    starts = np.concatenate(([0], b[big])).astype(int)
    ends = np.concatenate((a[big], [len(known)])).astype(int)
    return [
        (int(s), int(e)) for s, e in zip(starts, ends, strict=True) if e - s >= least and known[s:e].mean() >= filled
    ]


def still(y: A, least: int, zero_is_normal: bool) -> A:
    """Where the values belong to at least ``least`` equal ones in a row. Holes between them are passed over."""
    at = np.flatnonzero(np.isfinite(y))
    out = np.zeros(len(y), dtype=bool)
    v = y[at]
    if len(v) < least:
        return out
    same = np.abs(np.diff(v)) < 1e-9
    if zero_is_normal:
        same &= np.abs(v[1:]) > 1e-9
    for a, b in zip(*runs(same), strict=True):
        if b - a + 1 >= least:
            out[at[a : b + 1]] = True
    return out


def usual_step(known: A) -> float:
    """The usual number of steps from one value to the next."""
    at = np.flatnonzero(known)
    return float(np.median(np.diff(at))) if len(at) > 2 else float("inf")


def judge(y: A, rule: Mapping[str, Any], *, zero_is_normal: bool = False) -> Found:
    """``rule``: the block of the step in ``configs/corpus/v1.yaml``."""
    known = np.isfinite(y)
    n = int(known.sum())
    if not n:
        return Found(known, reason=Reason("gaps", 0, rule["filled"]))
    idle = still(y, rule["still"], zero_is_normal)
    out = Found(known & ~idle, stuck=float(idle.sum() / n))
    out.distinct = len(np.unique(y[known]))
    out.stretches = stretches(out.known, rule["hole"], rule["floor"], rule["filled"])
    years = len(y) / rule["per_year"]
    if out.distinct < rule["distinct"]:
        out.reason = Reason("constant", out.distinct, rule["distinct"])
    elif out.stuck > rule["stuck"]:
        out.reason = Reason("stuck", round(out.stuck, 3), rule["stuck"])
    elif not out.stretches:
        if len(y) < rule["floor"]:
            out.reason = Reason("too_short", round(years, 2), round(rule["floor"] / rule["per_year"], 2))
        elif usual_step(known) > 1:
            out.reason = Reason("samples", round(n / years, 1), round(rule["per_year"]))
        else:
            out.reason = Reason("gaps", round(float(known.mean()), 3), rule["filled"])
    if out.reason:
        out.stretches = []
    return out


def copies(start: Sequence[int], arrays: Sequence[A], share: float, least: int) -> list[tuple[int, int, float]]:
    """Pairs (i, j, share of equal values) of arrays of days that say the same where both are known.

    ``start``: the day of the first value of each. The arrays must be of one quantity and unit. Equal is what lies
    within a two hundredth of the usual spread; zeros on both sides tell nothing: two rain gauges are dry together."""
    out = []
    for i in range(len(arrays)):
        for j in range(i + 1, len(arrays)):
            lo = max(start[i], start[j])
            hi = min(start[i] + len(arrays[i]), start[j] + len(arrays[j]))
            if hi - lo < least:
                continue
            a, b = arrays[i][lo - start[i] : hi - start[i]], arrays[j][lo - start[j] : hi - start[j]]
            tell = np.isfinite(a) & np.isfinite(b)
            if int(tell.sum()) < least:
                continue
            tell &= ~((a == 0) & (b == 0))
            if int(tell.sum()) < least // 4:
                continue
            low, high = np.percentile(a[tell], (5, 95))
            if high <= low:
                continue
            equal = float((np.abs(a[tell] - b[tell]) <= 0.005 * (high - low)).mean())
            if equal >= share:
                out.append((i, j, round(equal, 4)))
    return out
