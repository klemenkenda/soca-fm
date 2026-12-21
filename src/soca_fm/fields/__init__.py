"""Quantities that have a value everywhere (air temperature, PM10, the climate), as grids for the map.

A field is estimated between stations or read from the climate averages; it is never a sum of
events (those are cells, ``store.queries.events.density``). D-024 has the rules.

``climate.npz`` (``fields.climate``, built once from SLOCLIM) gives the grid and the usual
temperature of each month. Without it no field is offered.
"""

from __future__ import annotations

import base64
import dataclasses
import functools
import math
from pathlib import Path
from typing import Any

import numpy as np

from soca_fm.config import get_settings

EARTH = 6378137.0
FAR_K = 7.0  # a station this far from its neighbours (as a difference from the normal) is broken
REACH_KM = 10.0  # PM10: farther from a station there is nothing to base a value on
FEWEST = 10  # stations for a temperature map of the country
CLIMATE = ("1961_1990", "1991_2020", "2015_2024")

Array = np.ndarray[Any, np.dtype[Any]]


@dataclasses.dataclass(frozen=True)
class Field:
    """A choice on the map. ``periods``: the first is what it starts with."""

    id: str
    unit: str
    periods: tuple[str, ...]


FIELDS = {
    f.id: f
    for f in (
        Field("air_temperature", "Cel", ("now",)),
        Field("pm10", "ug/m3", ("day", "week")),
        Field("precipitation_climate", "mm", ("1991_2020", "1961_1990", "2015_2024")),
        Field("temperature_climate", "Cel", ("1991_2020", "1961_1990", "2015_2024")),
    )
}


def climate_file() -> Path:
    return get_settings().data_dir / "fields" / "climate.npz"


@functools.lru_cache(maxsize=1)
def _load(path: str, mtime: float) -> dict[str, Array]:
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


def climate() -> dict[str, Array] | None:
    """The climate averages, or None where they were not built."""
    path = climate_file()
    try:
        return _load(str(path), path.stat().st_mtime)
    except FileNotFoundError:
        return None


# ------------------------------------------------------------------ between stations
def interpolate(
    slat: Array, slon: Array, v: Array, lat: Array, lon: Array, reach_km: float | None = None, nearest: int = 8
) -> Array:
    """Station values on a grid, weighted by the inverse of the square distance; NaN farther than
    ``reach_km`` from every station."""
    kx, ky = 111.195 * math.cos(math.radians(float(np.mean(lat)))), 111.195
    k = min(nearest, len(v))
    out = np.full((len(lat), len(lon)), np.nan, "float32")
    for i, la in enumerate(lat):
        d2 = ((lon[:, None] - slon) * kx) ** 2 + ((la - slat) * ky) ** 2
        j = np.argpartition(d2, k - 1, axis=1)[:, :k]
        d = np.take_along_axis(d2, j, 1)
        w = 1 / (d + 1)  # 1 km2: no spikes at the stations
        out[i] = (w * v[j]).sum(1) / w.sum(1)
        if reach_km is not None:
            out[i, d.min(1) > reach_km**2] = np.nan
    return out


def like_neighbours(slat: Array, slon: Array, v: Array, limit: float, nearest: int = 6) -> Array:
    """True for the stations within ``limit`` of the median of their neighbours."""
    if len(v) <= nearest:
        return np.ones(len(v), bool)
    d2 = ((slon[:, None] - slon) * 0.69) ** 2 + (slat[:, None] - slat) ** 2
    j = np.argsort(d2, axis=1)[:, 1 : nearest + 1]
    out: Array = np.abs(v - np.median(v[j], axis=1)) <= limit
    return out


def temperature(slat: Array, slon: Array, v: Array, month: int, c: dict[str, Array]) -> tuple[Array, Array] | None:
    """The temperature now: the usual one of the month at each place (which knows the height), moved
    by how much warmer or colder the stations around are. Also which stations were used. None: too few."""
    lat, lon, normal = c["lat"], c["lon"], c[f"t_month_{month}"]
    i = np.round((lat[0] - slat) / (lat[0] - lat[1])).astype(int)
    j = np.round((slon - lon[0]) / (lon[1] - lon[0])).astype(int)
    inside = (i >= 0) & (i < len(lat)) & (j >= 0) & (j < len(lon))
    diff = np.full(len(v), np.nan)
    diff[inside] = v[inside] - normal[i[inside], j[inside]]
    used = np.isfinite(diff)
    used[used] = like_neighbours(slat[used], slon[used], diff[used], FAR_K)
    if used.sum() < FEWEST:
        return None
    return normal + interpolate(slat[used], slon[used], diff[used], lat, lon), used


# ------------------------------------------------------------------ for the page
def _merc(lat: float) -> float:
    return EARTH * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def packed(values: Array, lat: Array, lon: Array, vmin: float, vmax: float) -> dict[str, Any]:
    """A grid (cell centres, north first) as one byte a cell: 0 = no value, 1 to 255 = ``vmin`` to
    ``vmax``. Its rows are evenly spaced in web Mercator, so that a picture of it fits the map."""
    dy, dx = float(lat[0] - lat[-1]) / (len(lat) - 1), float(lon[-1] - lon[0]) / (len(lon) - 1)
    north, south = float(lat[0]) + dy / 2, float(lat[-1]) - dy / 2
    y = np.linspace(_merc(north), _merc(south), 2 * len(lat) + 1)[1::2]
    rows = (north - np.degrees(2 * np.arctan(np.exp(y / EARTH)) - np.pi / 2)) / dy
    v = np.asarray(values, float)[np.clip(rows.astype(int), 0, len(lat) - 1)]
    t = np.clip((v - vmin) / ((vmax - vmin) or 1.0), 0, 1)
    steps = np.where(np.isfinite(v), 1 + np.round(np.nan_to_num(t) * 254), 0).astype(np.uint8)
    return {
        "bounds": [[south, float(lon[0]) - dx / 2], [north, float(lon[-1]) + dx / 2]],
        "nx": len(lon),
        "ny": len(lat),
        "min": float(vmin),
        "max": float(vmax),
        "values": base64.b64encode(steps.tobytes()).decode(),
    }


def climate_field(id: str, period: str, c: dict[str, Array]) -> dict[str, Any]:
    """An average of a period, on one scale for all periods, so that they can be compared."""
    var = "pcp" if id == "precipitation_climate" else "t"
    every = np.concatenate([c[f"{var}_{p}"].ravel() for p in CLIMATE])
    low, high = np.nanquantile(every, [0.002, 0.998])
    v = c[f"{var}_{period}"]
    return {
        **packed(v, c["lat"], c["lon"], float(low), float(high)),
        "mean": float(np.nanmean(v)),
        "change": float(np.nanmean(c[f"{var}_{CLIMATE[-1]}"]) - np.nanmean(c[f"{var}_{CLIMATE[0]}"])),
    }
