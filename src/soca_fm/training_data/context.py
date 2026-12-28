"""What may stand beside a target, chosen by rules (D-207). No database here.

``past``   measured beside it, known up to the moment of the forecast only: gauges upstream, other quantities at the
           place, the same quantity or the weather nearby. Only series that are in the data set themselves.
``ahead``  known in advance: the calendar, the day-ahead price and the day-ahead forecasts of the grid operator, and the
           weather forecasts **as issued**. Never weather that was measured or computed afterwards (D-005).

A companion must share half of the target's months, so that it does not cost more examples than it helps; only the
weather forecasts may be shorter, as nothing longer exists. Of what is nearby the nearest comes first, but the sources
of ``beside_last`` (amateur stations) come after all others.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import cos, hypot, radians
from typing import Any

import numpy as np

from .sets import SATELLITE, Series, config, month

WEATHER_FROM = dt.date(2023, 1, 18)  # the first run of ECMWF's open data that we hold
SCHOOL_FROM = dt.date(2019, 1, 1)
PAST, AHEAD = "past", "ahead"
SHARED = 0.5

RIVER = {"discharge", "water_level", "water_temperature", "sediment_concentration", "sediment_transport", "turbidity"}
AIR = {"pm10", "pm2_5", "no2", "nox", "o3", "so2", "co", "benzene"}
# the weather that a kind of target gets from nearby: quantity, how many, within how many km
NEARBY: dict[str, list[tuple[str, int, float]]] = {
    "river": [("precipitation", 3, 30)],
    "ground": [("precipitation", 2, 30), ("water_level", 2, 15)],
    "air": [("wind_speed", 1, 20), ("air_temperature", 1, 20), ("precipitation", 1, 20), ("air_pressure", 1, 40)],
    "radiation": [("precipitation", 1, 20), ("dose_rate", 2, 40)],
    "weather": [],
}
SAME_PLACE = {
    "river": 2,
    "ground": 1,
    "air": 4,
    "radiation": 1,
    "weather": 4,
    "sea": 4,
    "energy": 4,
    "fuel": 2,
    "space": 4,
}
FIELDS = {  # of the weather as issued
    "river": ("tp", "2t"), "ground": ("tp", "2t"), "air": ("wind", "2t", "tp"), "radiation": ("tp",),
    "weather": ("2t", "tp", "wind"), "sea": ("wind", "2t"), "energy": ("2t", "wind"),
}  # fmt: skip


@dataclass(frozen=True)
class Place:
    lat: float | None
    lon: float | None


@dataclass(frozen=True)
class Beside:
    """``series`` is None for what is no measured series: ``code`` then says what it is."""

    series: int | None
    known: str
    why: str  # upstream | same_place | near | calendar | weather_issued | day_ahead
    code: str = ""
    km: float | None = None


def kind(s: Series) -> str:
    q = s.quantity
    if s.origin == SATELLITE:
        return "space"
    if q == "groundwater_level":
        return "ground"
    if s.source == "nib_buoy" or q.startswith("sea_"):
        return "sea"
    if q == "fuel_price":
        return "fuel"
    if q in AIR:
        return "air"
    if q == "dose_rate":
        return "radiation"
    if q in RIVER:
        return "river"
    if s.source in ("eles", "eles_slovenija", "entsoe", "energy_charts", "jao", "borzen", "gie", "entsog",
                    "elektro_ljubljana", "sunseed"):  # fmt: skip
        return "energy"
    if s.source in ("traffic", "published", "atena"):
        return "other"
    return "weather"


def km(a: Place, b: Place) -> float:
    if a.lat is None or a.lon is None or b.lat is None or b.lon is None:
        return float("inf")
    return hypot((a.lat - b.lat) * 111.2, (a.lon - b.lon) * 111.2 * cos(radians((a.lat + b.lat) / 2)))


def months(s: Series) -> tuple[int, Any]:
    return s.month0, np.asarray(s.used) > 0


def shared(a: Series, b: Series) -> float:
    """The share of the months of ``a`` in which ``b`` has values too."""
    lo, hi = max(a.month0, b.month0), min(a.month0 + len(a.used), b.month0 + len(b.used))
    mine = int((np.asarray(a.used) > 0).sum())
    if hi <= lo or not mine:
        return 0.0
    both = (np.asarray(a.used[lo - a.month0 : hi - a.month0]) > 0) & (
        np.asarray(b.used[lo - b.month0 : hi - b.month0]) > 0
    )
    return int(both.sum()) / mine


def choose(
    series: Sequence[Series],
    places: Mapping[int, Place],
    above: Mapping[int, Sequence[int]],
    day_ahead: Mapping[str, int],
) -> dict[int, list[Beside]]:
    """{target: what stands beside it}. ``above``: gauge -> the gauges next upstream of it, by entity.
    ``day_ahead``: what the market and the grid operator publish the day before, code -> series."""
    taken = [s for s in series if s.reason is None]
    at: dict[tuple[int | None, str], list[Series]] = defaultdict(list)
    of: dict[tuple[str, str], list[Series]] = defaultdict(list)
    for s in taken:
        at[s.entity, s.step].append(s)
        of[s.quantity, s.step].append(s)
    nowhere = Place(None, None)
    last_of_all = set(config()["beside_last"])

    def where(s: Series) -> Place:
        return places.get(s.entity, nowhere) if s.entity is not None else nowhere

    out: dict[int, list[Beside]] = {}
    for s in taken:
        k = kind(s)
        found: list[Beside] = []
        have = {s.id}

        def add(o: Series, why: str, far: float | None = None, into: list[Beside] = found, seen: set[int] = have,
                target: Series = s) -> bool:  # fmt: skip
            if o.id in seen or shared(target, o) < SHARED:
                return False
            seen.add(o.id)
            into.append(Beside(o.id, PAST, why, km=None if far is None else round(far, 1)))
            return True

        if k == "river" and s.entity is not None:
            for gauge in above.get(s.entity, ()):
                for o in at[gauge, s.step]:
                    if o.quantity == s.quantity:
                        add(o, "upstream", km(where(s), where(o)))
        quantities: set[tuple[str, str]] = {(s.quantity, s.statistic)}
        left = SAME_PLACE.get(k, 0)
        for o in sorted(at[s.entity, s.step], key=lambda o: (-shared(s, o), -o.values, o.id)) if s.entity else []:
            if not left:
                break
            if (
                k == "weather" and kind(o) != "weather"
            ):  # radiation says nothing about the weather, but the other way round
                continue
            key = (o.quantity, o.variable if k in ("energy", "fuel") else o.statistic)
            if key not in quantities and add(o, "same_place"):
                quantities.add(key)
                left -= 1
        near = [*NEARBY.get(k, []), *([(s.quantity, 2, 40.0)] if k == "weather" else [])]
        for quantity, most, within in near:
            n = 0
            reach = [(d, o) for o in of[quantity, s.step] if (d := km(where(s), where(o))) <= within]
            for d, o in sorted(reach, key=lambda x: (x[1].source in last_of_all, x[0], x[1].id)):
                if n >= most:
                    break
                if o.statistic in ("max", "min") and quantity != s.quantity:
                    continue
                if o.entity == s.entity and any(b.series == o.id for b in found):
                    n += 1  # already there as a series of the same place
                    continue
                n += add(o, "near", d)
        if k != "space":  # holidays change nothing in a week seen from space
            found.append(Beside(None, AHEAD, "calendar", "calendar"))
        if k == "energy" and s.step == "1h" and s.source not in ("sunseed", "elektro_ljubljana"):
            for code, number in day_ahead.items():
                if number != s.id and not (code == "price" and s.quantity == "electricity_price"):
                    found.append(Beside(number, AHEAD, "day_ahead", code))
        last = s.month0 + len(s.used) - 1
        if k in FIELDS and last > month(WEATHER_FROM):
            found += [Beside(None, AHEAD, "weather_issued", f) for f in FIELDS[k]]
        out[s.id] = found
    return out


def together(s: Series, others: Sequence[Series | None], weather: bool) -> list[int]:
    """The target's values by month, from its ``month0``, where everything beside it has values too."""
    used = np.asarray(s.used)
    ok = used > 0
    for o in others:
        if o is None:
            continue
        full = np.zeros(len(used), dtype=bool)
        lo, hi = max(s.month0, o.month0), min(s.month0 + len(used), o.month0 + len(o.used))
        if hi > lo:
            full[lo - s.month0 : hi - s.month0] = np.asarray(o.used[lo - o.month0 : hi - o.month0]) > 0
        ok &= full
    if weather:
        ok[: max(0, month(WEATHER_FROM) + 1 - s.month0)] = False
    return [int(x) for x in np.where(ok, used, 0)]
