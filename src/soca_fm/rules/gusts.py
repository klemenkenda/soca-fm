"""The limits for measured wind gusts, as ``gusts.csv`` has them (D-240). They are the project's own, not ARSO's.

One row per area or station, in km/h (the series are in m/s):

  place     ``inland`` or ``south_west`` for an area; else the code of the station in the source ``arso_live``
  name      for the reader of the table
  area      of a station: whose limits hold for it; empty: none, so the station opens no alert
  warning, alarm
            of an area: its limits. Of a station from 900 m up, or a very windy one: its own, which hold in place
            of those of its area, but never below them. From 900 m up they are what the station reached on about
            2 days a year (warning) and about once in 2 years (alarm) since December 2016
  false_ms  values in m/s, "|" between them, that the station sends in error: they are no measurement

To change a limit, change its number here. A station without a row has no limits.
"""

from __future__ import annotations

import csv
import dataclasses
import functools
from pathlib import Path
from typing import Any

TABLE = Path(__file__).with_name("gusts.csv")
COLUMNS = ("place", "name", "area", "warning", "alarm", "false_ms")
AREAS = ("inland", "south_west")
LEVELS = ("warning", "alarm")
KMH = 3.6  # km/h in one m/s
RULES = "gust_"  # how the codes of these rules begin
NAMES = {"quantity_en": "Wind gust", "quantity_sl": "Sunek vetra"}  # their quantity is the speed of the wind


@dataclasses.dataclass(frozen=True)
class Limits:
    own: bool  # the station has limits of its own
    kmh: dict[str, float]
    false_ms: tuple[float, ...] = ()


def read(path: Path | None = None) -> dict[str, Limits]:
    """{station: its limits}. Raises ValueError, naming the row, for anything that cannot be meant."""
    with (path or TABLE).open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"gusts.csv: the columns are {', '.join(COLUMNS)}")
        rows = list(reader)
    areas: dict[str, dict[str, float]] = {}
    out: dict[str, Limits] = {}
    for r in rows:
        place = r["place"]
        said = {k: float(r[k]) for k in LEVELS if r[k]}
        if place in areas or place in out:
            raise ValueError(f"gusts.csv: {place} stands twice")
        if place in AREAS:
            if set(said) != set(LEVELS):
                raise ValueError(f"gusts.csv, {place}: an area needs every limit")
            areas[place] = limits = said
        elif not r["area"] and not said:
            continue
        elif r["area"] not in areas:
            raise ValueError(f"gusts.csv, {place}: the area {r['area']!r} is not above it")
        elif said and set(said) != set(LEVELS):
            raise ValueError(f"gusts.csv, {place}: its own limits are warning and alarm, both or none")
        else:
            area = areas[r["area"]]
            limits = {k: max(v, area[k]) for k, v in said.items()} or area
            out[place] = Limits(bool(said), limits, tuple(float(x) for x in r["false_ms"].split("|") if x))
        in_order = [limits[k] for k in LEVELS if k in limits]
        if in_order != sorted(set(in_order)):
            raise ValueError(f"gusts.csv, {place}: the limits do not rise")
    return out


@functools.lru_cache(maxsize=1)
def _table() -> dict[str, Limits]:
    return read()


def _of(key: str) -> Limits | None:
    """Of the series ``arso:obs:<station>:<variable>``."""
    parts = key.split(":")
    return _table().get(parts[2]) if len(parts) == 4 else None


def false_values(key: str) -> tuple[float, ...]:
    """What the station of this series sends in error."""
    found = _of(key)
    return found.false_ms if found else ()


def limit(key: str, whose: str, level: str) -> float | None:
    """The limit in m/s for this series, if it is the one of ``whose`` (area or own)."""
    found = _of(key)
    if found is None or found.own != (whose == "own") or level not in found.kmh:
        return None
    return found.kmh[level] / KMH


def in_words(a: dict[str, Any]) -> dict[str, Any]:
    """An alert (a row of it) as people are told of it: a gust by its name and in km/h. Any other comes back as it is."""
    if not str(a.get("rule") or "").startswith(RULES):
        return a
    out = {**a, **NAMES}
    if a.get("unit") != "m/s":  # said in km/h before
        return out
    evidence = dict(a.get("evidence") or {})
    if evidence.get("threshold") is not None:
        evidence["threshold"] = round(evidence["threshold"] * KMH)
    for k in ("peak_value", "last_value"):
        if a.get(k) is not None:
            out[k] = round(a[k] * KMH)
    return {**out, "evidence": evidence, "unit": "km/h"}
