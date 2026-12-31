"""How much of the data came against how much was due (D-204): the one definition of "due". No database here.

A series says how often it measures (``period``), but that is not what we get: the traffic counters say 5 minutes and
are fetched every 15. So **due** is what the series usually brings in a unit (a day, or a month of history): the upper
quarter of the units before it that had any value, at most what the period allows. A series slower than the unit is due
again when one and a half of its usual steps have passed.

Nothing is due before the first value, after the end of a place, in a season in which the series never measures, or
while the provider's usual delay has not passed. A series that is silent for ``GONE`` days is no longer due; what it
once brought stays in ``once``, so that a feed that loses stations for good does not look complete again.
"""

from __future__ import annotations

import csv
import datetime as dt
import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import cache
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Europe/Ljubljana")
COMPLETE = 0.02  # so little missing still counts as complete
LEARN = 28  # days before a day that say what is usual
AROUND = 12  # months on each side of a month that say what was usual then
ENOUGH = 5  # days with values before anything is usual
GONE = 90  # days of silence after which a series is not due any more
DAY = dt.timedelta(days=1)
BY_HAND = ("hrastnica",)  # sources of files handed over now and then: their newest value is never "now" (D-239)


@dataclass(frozen=True)
class Feed:
    """How a feed is judged: ``time`` by its values, ``hours`` by the hours in which anything of it came (its series
    come and go), ``once`` by its values up to the last one, as an archive that is not asked again for what is newer,
    ``irregular`` not at all. ``delay_h``: a delay the provider publishes, else it is learned."""

    how: str = "time"
    delay_h: float | None = None

    @property
    def by_values(self) -> bool:
        return self.how in ("time", "once")


@cache
def _table() -> tuple[dict[tuple[str, str], Feed], dict[str, int], dict[str, dict[str, str]]]:
    with (Path(__file__).parent / "feeds.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    feeds = {
        (r["source"], r["feed"]): Feed(r["how"] or "time", float(r["delay_h"]) if r["delay_h"] else None)
        for r in rows
        if not r["how"].startswith("split")
    }
    parts: dict[str, dict[str, str]] = {}
    for r in rows:
        for start in (r["keys"] or "").split():
            parts.setdefault(r["source"], {})[start] = r["feed"]
    return feeds, {r["source"]: int(r["how"][5:] or 2) for r in rows if r["how"].startswith("split")}, parts


def split_sources() -> dict[str, int]:
    """The sources with several feeds, and which word of a series' key names them (the second; ``split3``: the third)."""
    return _table()[1]


def parts() -> dict[str, dict[str, str]]:
    """{source: {how the keys of some series begin: their feed}}: series that come at another time than the rest of the
    source. How late a feed is follows from its newest value, so slow series must not share one with quick ones.
    ``*`` stands for a part that differs; the longest beginning counts."""
    return _table()[2]


def several(source: str) -> bool:
    """Whether a source has more than one feed."""
    return source in split_sources() or source in parts()


def feed_of(source: str, key: str) -> str:
    starts = parts().get(source, {})
    for start in sorted(starts, key=len, reverse=True):
        if fnmatchcase(key, start + "*"):
            return starts[start]
    word = split_sources().get(source)
    return "".join(key.split(":")[word - 1 : word]) if word else ""


def rule_of(source: str, feed: str) -> Feed:
    feeds = _table()[0]
    return feeds.get((source, feed)) or feeds.get((source, "")) or Feed()


def upper[N: (int, float)](values: Sequence[N]) -> N:
    """The upper quarter: an outage of some days does not lower it."""
    s = sorted(values)
    return s[min(len(s) - 1, int(0.75 * len(s)))]


def pace(units: Sequence[int], own: float = 1) -> int:
    """The usual step between two units (days, months, by number) with values, at least ``own``."""
    s = sorted(units)
    steps = [b - a for a, b in itertools.pairwise(s)]
    return max(1, round(own), round(median(steps)) if len(steps) >= 3 else 1)


def _late(gap: int, step: int) -> bool:
    """Whether a slow series lacks a value just now: once per step, first after one and a half."""
    over = gap - int(1.5 * step) - 1
    return over >= 0 and over % step == 0


def most(period_s: float | None, days: int = 1) -> int | None:
    """The most values that so many days can have by the period of the series; None: it does not say."""
    if not period_s or period_s > 86400:
        return None
    return max(1, round(days * 86400 / period_s))


def usual_day(counts: Mapping[int, int], day: int, period_s: float | None) -> int | None:
    """What is due on a day (by its ordinal); None: too few days to tell."""
    before = [n for d, n in counts.items() if n and day - LEARN <= d < day]
    some = before if len(before) >= ENOUGH else [n for n in counts.values() if n]
    if len(some) < ENOUGH:
        return None
    cap = most(period_s)
    return min(upper(some), cap) if cap else upper(some)


@dataclass(frozen=True)
class Unit:
    """A series in one unit. ``state``: ok | short | none | wait (not due yet) | new (cannot be told) | off."""

    state: str
    came: int = 0  # at most ``usual``
    usual: int = 0  # also where it is not due yet

    @property
    def due(self) -> int:
        return self.usual if self.state in ("ok", "short", "none") else 0

    @property
    def missing(self) -> int:
        return self.due - self.came if self.state in ("short", "none") else 0


OFF, NEW = Unit("off"), Unit("new")


def _state(came: int, usual: int, over: bool) -> Unit:
    kept = min(came, usual)
    if came >= usual * (1 - COMPLETE):
        return Unit("ok", usual, usual)
    return Unit("wait" if not over else "short" if came else "none", kept, usual)


def by_day(
    counts: Mapping[int, int], days: Sequence[int], *, first: int, end: int | None, period_s: float | None,
    now: dt.datetime, delay_s: float, usual: int | None = None, last: int | None = None, season: bool = False,
    step: int | None = None, asked: int | None = None,
) -> list[Unit]:  # fmt: skip
    """A series on each of ``days`` (ordinals). ``counts``: values per local day, of these days and ``LEARN`` before.
    ``usual``, ``step`` and ``last`` (the last day with values) are what the night's run learned, for one of two days.
    ``asked``: from this day on nobody asked the provider for more, so nothing is missing."""
    step = step or pace([d for d, n in counts.items() if n], (period_s or 0) / 86400)
    out = []
    for day in days:
        came = counts.get(day, 0)
        seen = max(
            [d for d, n in counts.items() if n and d <= day] + ([last] if last and last <= day else []), default=None
        )
        midnight = dt.datetime.combine(dt.date.fromordinal(day + 1), dt.time(), ZONE)
        over = midnight + dt.timedelta(seconds=delay_s) <= now and (asked is None or day < asked)
        outside = day <= first or (end is not None and day >= end)  # the first day is seldom whole
        if outside or (not came and (season or seen is None or day - seen > max(GONE, 3 * step))):
            out.append(OFF)
        elif step > 1:
            if came:
                out.append(Unit("ok", 1, 1))
            else:
                out.append(Unit("none", 0, 1) if seen and _late(day - seen, step) and over else Unit("wait"))
        else:
            due = usual if usual is not None else usual_day(counts, day, period_s)
            out.append(NEW if due is None else _state(came, due, over))
    return out


def month_number(day: dt.date) -> int:
    return day.year * 12 + day.month - 1


def month_start(month: int) -> dt.date:
    return dt.date(month // 12, month % 12 + 1, 1)


def _length(month: int) -> int:
    return (month_start(month + 1) - month_start(month)).days


def _season(counts: Mapping[int, int], month: int, first: int, last: int) -> bool:
    """Whether the series never measures in this month of the year: empty in all of at least three years around."""
    years = [month + 12 * k for k in range(-5, 6) if first <= month + 12 * k <= last]
    held = [m for m in years if any(counts.get(n) for n in range(m - 6, m + 7))]  # years with any value at all
    return len(held) >= 3 and not any(counts.get(m) for m in held)


def by_month(
    counts: Mapping[int, int], *, first: dt.date, last: dt.date, period_s: float | None, once: bool = False
) -> list[tuple[int, Unit]]:
    """The history of a series from its first value to its last: [(number of the month, unit)]. A hole inside is
    missing; what the provider never had cannot be told from the values. ``once``: an archive with a file per year; of a year
    without any value there is no file (yet), so it waits."""
    a, b = month_number(first), month_number(last)
    step = pace([m for m, n in counts.items() if n], (period_s or 0) / (30.4 * 86400))
    out, seen = [], a
    held = {m // 12 for m, n in counts.items() if n}
    for m in range(a, b + 1):
        came = counts.get(m, 0)
        if once and m // 12 not in held:
            out.append((m, Unit("wait")))
            continue
        seen = m if came else seen
        if step > 1:
            out.append((m, Unit("ok", 1, 1) if came else Unit("none", 0, 1) if _late(m - seen, step) else Unit("wait")))
            continue
        start, end = month_start(m), month_start(m + 1) - DAY
        days = (min(end, last) - max(start, first)).days + 1
        near = [n / _length(k) for k in range(m - AROUND, m + AROUND + 1) if a < k < b and (n := counts.get(k))]
        due = max(1, round((upper(near) if near else came / days) * days))
        cap = most(period_s, days)
        due = min(due, cap) if cap else due
        if not came and _season(counts, m, a, b):
            out.append((m, OFF))
        else:
            out.append((m, _state(came, due, True)))
    return out


__all__ = [
    "COMPLETE", "GONE", "LEARN", "ZONE", "Feed", "Unit", "by_day", "by_month", "feed_of", "month_number", "month_start",
    "pace", "parts", "rule_of", "several", "split_sources", "upper", "usual_day",
]  # fmt: skip
