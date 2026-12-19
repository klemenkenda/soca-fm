"""Grids for the map's heatmaps: smoothing, interpolation and the compact form sent to the page."""
from __future__ import annotations

import base64
import math

import numpy as np
import pandas as pd

EARTH = 6378137.0
PERIODS = {   # id -> label, days back from now (None = not a rolling window)
    "now": ("Now", 0), "day": ("24 h", 1), "week": ("Week", 7), "month": ("Month", 30), "year": ("Year", 365),
    "years3": ("3 years", 1096), "all": ("All", None),
    "1961_1990": ("1961–90", None), "1991_2020": ("1991–2020", None), "2015_2024": ("2015–24", None),
}

def _merc(lat):
    return EARTH * np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))


def _unmerc(y):
    return math.degrees(2 * math.atan(math.exp(y / EARTH)) - math.pi / 2)


def encode(v: np.ndarray, vmax: float, scale: str = "linear", vmin: float = 0.0) -> str:
    """Values -> base64 bytes, row by row from the north-west: 0 = nothing / no data, 1..255 = vmin..vmax."""
    t = np.clip((v - vmin) / ((vmax - vmin) or 1.0), 0, 1)
    if scale == "sqrt":
        t = np.sqrt(t)
    b = np.where(np.isfinite(v), 1 + np.round(np.nan_to_num(t) * 254), 0).astype(np.uint8)
    return base64.b64encode(b.tobytes()).decode()


def density_grid(lat, lon, box, sigma_km: float = 5.0, cell_km: float = 1.5) -> dict:
    """Events per 100 km2, smoothed with a Gaussian of ``sigma_km``.

    ``box`` = (lat_min, lon_min, lat_max, lon_max) of the data. Rows are evenly spaced in web
    Mercator, like the map, so the stretched picture stays in place. The square root scale
    keeps single events visible next to a place with hundreds."""
    s, w, n, e = box
    shrink = math.cos(math.radians((s + n) / 2))     # ground km per Mercator km at this latitude
    cell = cell_km * 1000 / shrink
    pad = 3 * sigma_km * 1000 / shrink               # room for blobs at the edge of the data
    x0, x1 = math.radians(w) * EARTH - pad, math.radians(e) * EARTH + pad
    y0, y1 = float(_merc(s)) - pad, float(_merc(n)) + pad
    nx, ny = math.ceil((x1 - x0) / cell), math.ceil((y1 - y0) / cell)
    x1, y0 = x0 + nx * cell, y1 - ny * cell
    x = np.radians(np.asarray(lon, float)) * EARTH
    y = _merc(np.asarray(lat, float))
    h, _, _ = np.histogram2d(y1 - y, x - x0, bins=(ny, nx), range=((0, ny * cell), (0, nx * cell)))
    r = math.ceil(3 * sigma_km / cell_km)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) * cell_km / sigma_km) ** 2)
    k /= k.sum()
    h = np.apply_along_axis(np.convolve, 0, h, k, mode="same")
    h = np.apply_along_axis(np.convolve, 1, h, k, mode="same")
    h *= 100 / cell_km ** 2
    vmax = float(h.max())
    return {"bounds": [[_unmerc(y0), math.degrees(x0 / EARTH)], [_unmerc(y1), math.degrees(x1 / EARTH)]],
            "nx": nx, "ny": ny, "min": 0.0, "max": vmax, "scale": "sqrt",
            "values": encode(np.where(h > vmax * 1e-4, h, np.nan), vmax, "sqrt")}


def since(period: str, now: pd.Timestamp) -> pd.Timestamp | None:
    days = PERIODS[period][1]
    return None if days is None else now - pd.Timedelta(days=days)


def field_grid(values, lat, lon, vmin: float, vmax: float) -> dict:
    """A quantity on a regular lat/lon grid (cell centres, north first); NaN = no data."""
    dy, dx = (lat[0] - lat[-1]) / (len(lat) - 1), (lon[-1] - lon[0]) / (len(lon) - 1)
    n, s = lat[0] + dy / 2, lat[-1] - dy / 2
    y = np.linspace(_merc(n), _merc(s), 2 * len(lat) + 1)[1::2]          # even rows on the map
    rows = np.clip(((n - np.degrees(2 * np.arctan(np.exp(y / EARTH)) - np.pi / 2)) / dy).astype(int), 0, len(lat) - 1)
    return {"bounds": [[s, lon[0] - dx / 2], [n, lon[-1] + dx / 2]], "nx": len(lon), "ny": len(lat),
            "min": float(vmin), "max": float(vmax), "scale": "linear",
            "values": encode(np.asarray(values, float)[rows], vmax, vmin=vmin)}


def interpolate(slat, slon, v, lat, lon, reach_km: float | None = None, nearest: int = 8) -> np.ndarray:
    """Inverse-distance weighting of station values onto a grid; NaN farther than ``reach_km`` from any station."""
    v, slat, slon = (np.asarray(a, "float32") for a in (v, slat, slon))
    kx, ky = 111.195 * math.cos(math.radians(float(np.mean(lat)))), 111.195
    k = min(nearest, len(v))
    out = np.full((len(lat), len(lon)), np.nan, "float32")
    for i, la in enumerate(lat):
        d2 = ((np.asarray(lon, "float32")[:, None] - slon) * kx) ** 2 + ((la - slat) * ky) ** 2
        j = np.argpartition(d2, k - 1, axis=1)[:, :k]
        d = np.take_along_axis(d2, j, 1)
        w = 1 / (d + 1)                                                  # 1 km2: no spikes at the stations
        out[i] = (w * v[j]).sum(1) / w.sum(1)
        if reach_km is not None:
            out[i, d.min(1) > reach_km ** 2] = np.nan
    return out


def drop_outliers(slat, slon, v, limit: float, nearest: int = 6) -> np.ndarray:
    """True for stations within ``limit`` of the median of their neighbours."""
    v, slat, slon = (np.asarray(a, float) for a in (v, slat, slon))
    if len(v) <= nearest:
        return np.ones(len(v), bool)
    d2 = ((slon[:, None] - slon) * 0.69) ** 2 + (slat[:, None] - slat) ** 2
    j = np.argsort(d2, axis=1)[:, 1:nearest + 1]
    return np.abs(v - np.median(v[j], axis=1)) <= limit
