"""Hot spots that satellites see (NASA FIRMS): one event for each pixel at each pass.

A hot spot is no fire report. In Slovenia three of four, from 2012 to 2025, are the cement works at Anhovo and the
steelworks at Jesenice. ``heat_places.csv`` holds these two and nine places where the signal came back on at least
ten days, in at least seven years and almost only by day; there stand shopping centres, factories and greenhouses,
so it is probably the sun on a roof. What is seen there is ``satellite_heat_known`` and not ``satellite_hotspot``.
The military ground of Poček by Postojna comes back too (19 days in 10 years), but what is seen there may burn: it
is not in the list.

Counted on 23 December 2026 from NASA's yearly files: 5,590 rows of 14 years.
"""

from __future__ import annotations

import csv
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from .store import Parsed

SATELLITES = {"N": "Suomi NPP", "N20": "NOAA-20", "N21": "NOAA-21"}


@lru_cache(maxsize=1)
def places() -> list[dict[str, Any]]:
    with (Path(__file__).parent / "heat_places.csv").open(encoding="utf-8", newline="") as f:
        return [r | {k: float(r[k]) for k in ("lat", "lon", "radius_km")} for r in csv.DictReader(f)]


def known(lat: float, lon: float) -> dict[str, Any] | None:
    """The place of ``heat_places.csv`` this one lies at."""
    for p in places():
        north, east = (lat - p["lat"]) * 111.2, (lon - p["lon"]) * 111.3 * math.cos(math.radians(p["lat"]))
        if math.hypot(north, east) <= p["radius_km"]:
            return p
    return None


def parse(path: Path) -> Parsed:
    """``raw/firms/files/hotspots.csv``, all there is: a row that NASA has replaced goes. Magnitude is the radiated
    power in MW. The place is the centre of a pixel of 375 m or more: ``approximate``."""
    d = pd.read_csv(path, dtype={"satellite": str, "time": str})
    at = [known(a, b) for a, b in zip(d["latitude"], d["longitude"], strict=True)]
    attrs = []
    for r, p in zip(d.to_dict("records"), at, strict=True):
        a = {"satellite": SATELLITES.get(r["satellite"], r["satellite"]), "confidence": r["confidence"]}
        if p:
            a |= {"heat": p["kind"], "place": p["name_sl"], "place_en": p["name_en"]}
        attrs.append(a)
    rows = pd.DataFrame(
        {
            "type": ["satellite_heat_known" if p else "satellite_hotspot" for p in at],
            "ext_id": [
                f"{s}|{t}|{a:.5f}|{b:.5f}"
                for s, t, a, b in zip(d["satellite"], d["time"], d["latitude"], d["longitude"], strict=True)
            ],
            "t_start": pd.to_datetime(d["time"], utc=True, format="ISO8601").to_numpy(),
            "x": d["longitude"].to_numpy(),
            "y": d["latitude"].to_numpy(),
            "srid": 4326,
            "geom_quality": "approximate",
            "magnitude": d["frp"].to_numpy(),
            "attrs": attrs,
        }
    )
    return Parsed(rows, whole=True, rows_read=len(d))


__all__ = ["known", "parse", "places"]
