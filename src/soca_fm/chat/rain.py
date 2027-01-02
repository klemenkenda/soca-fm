"""How much rain fell, from ARSO's running total (D-209).

``tp_12h_acc`` is the rain since 06 or 18 UTC, read every 10 minutes (until 2 January 2027 every half hour); the reading at 06 or 18 UTC closes its twelve
hours, and the next one begins at 0. So the rain between two readings of the same twelve hours is their difference, and a
reading that is missing between them loses nothing. What fell between the last reading and the restart is not known when
the reading at the restart is missing: then the amount is "at least", and the parts that are known are named.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import itertools

import pandas as pd

RUN = pd.Timedelta(hours=12)
FIRST = pd.Timedelta(hours=6)  # the restarts are at 06 and 18 UTC
NEAR = pd.Timedelta(minutes=30)  # a reading so near to an end of the time asked about stands for it
SAME = 1e-6
Part = tuple[pd.Timestamp, pd.Timestamp]


@dataclasses.dataclass(frozen=True)
class Rain:
    amount: float  # mm, in the parts that are known
    parts: tuple[Part, ...]  # the times that are known, one after another
    whole: bool  # they are all of the time asked about, or of its readings nearest to it
    gaps: tuple[Part, ...] = ()  # the times between and beside them of which nothing is known
    usable: bool = True  # False: the total falls where it must not, so nothing is computed


def _run(at: pd.Timestamp) -> pd.Timestamp:
    """The restart at or before this instant."""
    return (at - FIRST).floor("12h") + FIRST


def _at(known: pd.Series, t: pd.Timestamp, near: bool) -> tuple[pd.Timestamp, float] | None:
    """The total at ``t``: read then, or the same before and after it, or (``near``) of the nearest reading."""
    before, after = known[known.index <= t], known[known.index >= t]
    if len(before) and len(after) and abs(after.iloc[0] - before.iloc[-1]) < SAME:
        return t, float(before.iloc[-1])
    beside = [(abs(x.index[i] - t), x.index[i], float(x.iloc[i])) for x, i in ((before, -1), (after, 0)) if len(x)]
    if near and beside and min(beside)[0] <= NEAR:
        return min(beside)[1:]
    return None


def fallen(total: pd.Series, lo: dt.datetime, hi: dt.datetime) -> Rain:
    """The rain from ``lo`` to ``hi``. ``total``: the readings by their time (UTC), from twelve hours before to twelve after."""
    total = total.dropna().sort_index()
    first, end = pd.Timestamp(lo), pd.Timestamp(hi)
    amount, parts, whole, a = 0.0, list[Part](), True, first
    begins = ends = False  # does a reading stand for the edge of the time asked about
    while a < end:
        start = _run(a)
        b = min(end, start + RUN)
        inside = total[(total.index > start) & (total.index <= start + RUN)]
        if (inside.diff() < -SAME).any():
            return Rain(0.0, (), whole=False, usable=False)
        known = pd.concat([pd.Series([0.0], index=pd.DatetimeIndex([start])), inside])
        one, two = _at(known, a, near=a == first), _at(known, b, near=b == end)
        whole = whole and one is not None and two is not None
        edges = one is not None, two is not None
        if one is None:
            later = known[known.index > a]
            one = (later.index[0], float(later.iloc[0])) if len(later) else None
        if two is None:
            two = known.index[known.index <= b][-1], float(known[known.index <= b].iloc[-1])
        if one is not None and one[0] < two[0]:
            amount += two[1] - one[1]
            if parts and parts[-1][1] == one[0]:
                parts[-1] = parts[-1][0], two[0]
            else:
                parts.append((one[0], two[0]))
            begins = begins or (a == first and edges[0])
            ends = b == end and edges[1]
        else:
            whole = False
        a = b
    whole = whole and len(parts) == 1
    return Rain(amount, tuple(parts), whole, () if whole else _gaps(parts, first, end, begins, ends))


def _gaps(parts: list[Part], first: pd.Timestamp, end: pd.Timestamp, begins: bool, ends: bool) -> tuple[Part, ...]:
    if not parts:
        return ((first, end),)
    between = [(x[1], y[0]) for x, y in itertools.pairwise(parts)]
    before = [] if begins else [(first, parts[0][0])]
    after = [] if ends else [(parts[-1][1], end)]
    return tuple((a, b) for a, b in before + between + after if a < b)
