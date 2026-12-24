"""Which of the judged series form the data set, and into which part of it each falls (D-207). No database here.

``choose`` leaves out what the values cannot tell: copies, licences, many of a kind. ``sort`` puts a series that stays
into its group, for a split and a least length the reader may move: both only add up the months that are stored.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from functools import cache
from pathlib import Path
from typing import Any

import yaml

from .judge import Reason

CONFIG = Path(__file__).resolve().parents[3] / "configs" / "corpus" / "v1.yaml"
WHOLE, SHORT, TRAIN, LEFT = "whole", "short", "train", "left"
PARTS = ("train", "validation", "test")
MEASURED, SATELLITE = "measured", "satellite"
DAYS = {"1h": 1 / 24, "1d": 1, "1w": 7}  # of a step


@cache
def config() -> dict[str, Any]:
    out: dict[str, Any] = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    return out


@dataclass
class Series:
    """A judged series. ``used``: values by month from ``month0`` (months since 1970), inside the stretches only."""

    id: int
    source: str
    quantity: str
    variable: str
    statistic: str
    entity: int | None
    step: str  # 1h | 1d | 1w
    stretches: list[tuple[dt.date, dt.date]] = field(default_factory=list)
    month0: int = 0
    used: list[int] = field(default_factory=list)
    reason: Reason | None = None
    copy_of: int | None = None
    key: str = ""
    origin: str = MEASURED

    @property
    def licence(self) -> str:
        return licence(self.source, self.key)

    @property
    def values(self) -> int:
        return sum(self.used)

    @property
    def longest(self) -> tuple[dt.date, dt.date] | None:
        return max(self.stretches, key=lambda s: s[1] - s[0], default=None)

    @property
    def usable_years(self) -> float:
        s = self.longest
        return ((s[1] - s[0]).days + 1) / 365.25 if s else 0.0


def data_set(source: str, key: str) -> str:
    """The name under which the licence stands: the source, or ``published:<set>`` where each set has its own."""
    return ":".join(key.split(":")[:2]) if source == "published" else source


def licence(source: str, key: str = "") -> str:
    """``open``, ``inside`` or ``no``. A source or a set that is not listed is not used."""
    table = config()["licence"]
    return str(table.get(data_set(source, key), table["default"]))


def left_from_space(key: str) -> str | None:
    """Why a series of a satellite is no target, by its key."""
    rules: dict[str, str] = config()["satellite"]["leave"]
    return next((why for pattern, why in rules.items() if fnmatchcase(key, pattern)), None)


def days_of(key: str) -> int:
    """How many days a value sums up, from the one it names on."""
    table: dict[str, int] = config()["satellite"]["days"]
    return next((n for start, n in table.items() if key.startswith(start)), 1)


def few(s: Series) -> int | None:
    """How many of its kind are taken; None: all."""
    cfg = config()
    table: dict[str, int] = (cfg["satellite"] if s.origin == SATELLITE else cfg)["few"]
    return table.get(s.quantity)


def leave(s: Series, reason: Reason, copy_of: int | None = None) -> None:
    s.reason, s.copy_of, s.stretches = reason, copy_of, []
    s.used = [0] * len(s.used)


def choose(series: Sequence[Series], copies: Iterable[tuple[int, int, float]]) -> None:
    """Mark what is left out although its values are good."""
    cfg = config()
    for s in series:
        if s.reason is None and s.licence == "no":
            leave(s, Reason("licence"))
        elif s.reason is None and (of := cfg["customers"].get(s.source)) and (who := of.get(s.quantity, of.get("*"))):
            leave(s, Reason(who))
        elif s.reason is None and s.quantity in cfg["needs"]:
            leave(s, Reason(cfg["needs"][s.quantity]))
    same: dict[tuple[Any, ...], list[Series]] = defaultdict(list)
    for s in series:
        if s.reason is None and s.step == cfg["one_of_step"] and s.quantity in cfg["one_of_quantities"]:
            same[s.source, s.entity, s.quantity].append(s)
    order = cfg["one_of"]
    for group in same.values():
        group.sort(key=lambda s: (order.index(s.statistic) if s.statistic in order else len(order), s.id))
        for s in group[1:]:
            leave(s, Reason("duplicate"), group[0].id)
    by_id = {s.id: s for s in series}

    def better(s: Series) -> tuple[bool, int, int]:
        return s.licence == "open", s.values, -s.id

    pairs = sorted(copies, key=lambda c: -c[2])
    for i, j, equal in pairs:
        a, b = by_id[i], by_id[j]
        if a.reason is None and b.reason is None:
            keep, drop = (a, b) if better(a) >= better(b) else (b, a)
            leave(drop, Reason("duplicate", equal), keep.id)
    orbits: dict[tuple[Any, ...], list[Series]] = defaultdict(list)
    for s in series:
        if s.reason is None and s.origin == SATELLITE and s.quantity in cfg["satellite"]["one_per_place"]:
            orbits[s.source, s.entity, s.quantity, s.variable].append(s)
    for group in orbits.values():
        for s in sorted(group, key=better, reverse=True)[1:]:
            leave(s, Reason("many_alike", 1))
    kinds: dict[tuple[str, str, str], list[Series]] = defaultdict(list)
    for s in series:
        if s.reason is None and few(s) is not None:
            kinds[s.origin, s.quantity, s.variable].append(s)
    for group in kinds.values():
        most = few(group[0]) or 0
        places: set[int | None] = set()
        kept = 0
        for s in sorted(group, key=better, reverse=True):
            if kept < most and s.entity not in places:
                kept += 1
                places.add(s.entity)
            else:
                leave(s, Reason("many_alike", most))


def month(day: dt.date) -> int:
    return (day.year - 1970) * 12 + day.month - 1


def parts(s: Series, split: Mapping[str, dt.date]) -> dict[str, float]:
    """Years of values in each part of the split; the parts end with a month."""
    a, b = month(split["train_to"]) + 1 - s.month0, month(split["validation_to"]) + 1 - s.month0
    per = config()["steps"][s.step]["per_year"]
    a, b = max(a, 0), max(b, 0)
    return {n: sum(x) / per for n, x in zip(PARTS, (s.used[:a], s.used[a:b], s.used[b:]), strict=True)}


def sort(s: Series, split: Mapping[str, dt.date], least: float = 0.0) -> str:
    """The group of a series. ``least``: years its longest stretch must have; 0: the floor of the judgement."""
    if s.reason is not None or round(s.usable_years, 2) < least:  # 365 days are a year
        return LEFT
    have, want = parts(s, split), config()["whole"][s.step]
    if all(have[p] >= want[p] for p in PARTS):
        return WHOLE
    return TRAIN if not have["validation"] and not have["test"] else SHORT
