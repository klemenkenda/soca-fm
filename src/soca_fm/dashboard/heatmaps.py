"""Heatmaps for the sensor map. One entry in HEATMAPS = one more choice on the page.

Every heatmap, whatever it shows, is delivered as a grid of 0..255 colour steps plus the
scale that gives them meaning, so the page has one way of drawing and needs no change when
a heatmap is added. Two kinds look and mean different things:

  density   how many events happened around a place (earthquakes, accidents): adds up,
            fades out to nothing where there are none
  field     a quantity that has a value everywhere (temperature, PM10): must be
            interpolated or taken from a model, never summed; no data = transparent

The page shows one heatmap at a time: two colour scales on top of each other are unreadable.

To add one: write ``build(period, now) -> dict`` (``density_grid`` does the work for events)
and register it. Each heatmap names its own periods, because "all time" suits earthquakes
but not, say, the current air temperature.
"""
from __future__ import annotations

import base64
import math
import threading
import time
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from ..ingest.common import DATA_DIR

RAW = DATA_DIR / "raw"
PERIODS = {"week": ("Week", 7), "month": ("Month", 30), "year": ("Year", 365), "all": ("All", None)}
EARTH = 6378137.0


@dataclass(frozen=True)
class Heatmap:
    id: str
    label: str
    group: str                     # heading in the chooser once there are several
    kind: str                      # density | field
    build: Callable[[str, pd.Timestamp], dict]
    attribution: str
    note: str = ""
    periods: tuple[str, ...] = ("week", "month", "year", "all")
    default: str = "month"

    def meta(self) -> dict:
        return {"id": self.id, "label": self.label, "group": self.group, "kind": self.kind,
                "attribution": self.attribution, "note": self.note, "default": self.default,
                "periods": [{"id": p, "label": PERIODS[p][0]} for p in self.periods]}


# ------------------------------------------------------------------ grids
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


# ------------------------------------------------------------------ earthquakes
def earthquakes(period: str, now: pd.Timestamp) -> dict:
    """EMSC event list for every period, so that switching compares like with like. The ARSO
    feed lists more small events but goes back only to November 2026."""
    from ..ingest.seismic_emsc import BOX, NAME
    files = sorted((RAW / NAME / "files").glob("events_*.csv"))
    start = since(period, now)
    if start is not None:
        files = [f for f in files if int(f.stem[-4:]) >= start.year]
    cols = ["Time", "Latitude", "Longitude", "Magnitude", "EventLocationName"]
    ev = pd.concat([pd.read_csv(f, usecols=cols) for f in files]) if files else pd.DataFrame(columns=cols)
    ev["Time"] = pd.to_datetime(ev["Time"], utc=True, format="ISO8601")
    ev = ev.dropna(subset=["Time", "Latitude", "Longitude"])
    if start is not None:
        ev = ev[ev["Time"] >= start]
    out = density_grid(ev["Latitude"], ev["Longitude"], (BOX["minlat"], BOX["minlon"], BOX["maxlat"], BOX["maxlon"]))
    text = f"{len(ev):,} earthquake{'' if len(ev) == 1 else 's'}"
    if period == "all" and len(ev):
        text += f" since {ev['Time'].min().year}"
    if ev["Magnitude"].notna().any():
        top = ev.sort_values("Magnitude").dropna(subset=["Magnitude"]).iloc[-1]
        text += f", strongest M{top['Magnitude']:.1f} on {top['Time'].day} {top['Time']:%b %Y}"
    out.update(n=len(ev), summary=text, unit="per 100 km²",
               updated=max((f.stat().st_mtime for f in files), default=None))
    return out


# ------------------------------------------------------------------ lightning
def lightning(period: str, now: pd.Timestamp) -> dict:
    """Single flashes of the MTG Lightning Imager."""
    from ..ingest.lightning import BOX, NAME
    files = sorted((RAW / NAME / "files").glob("flashes_*.csv"))
    start = since(period, now)
    if start is not None:
        files = [f for f in files if f.stem[-7:] >= f"{start:%Y-%m}"]
    cols = ["time", "lat", "lon"]
    ev = pd.concat([pd.read_csv(f, usecols=cols) for f in files]) if files else pd.DataFrame(columns=cols)
    ev["time"] = pd.to_datetime(ev["time"], utc=True, format="ISO8601")
    if start is not None:
        ev = ev[ev["time"] >= start]
    out = density_grid(ev["lat"], ev["lon"], (BOX["minlat"], BOX["minlon"], BOX["maxlat"], BOX["maxlon"]))
    text = f"{len(ev):,} flash{'' if len(ev) == 1 else 'es'} in and around Slovenia"
    if len(ev):
        if period == "all":
            text += f" since {ev['time'].min():%b %Y}"
        day = ev["time"].dt.floor("D").value_counts()
        text += f", most on {day.index[0].day} {day.index[0]:%b %Y} ({day.iloc[0]:,})"
    out.update(n=len(ev), summary=text, unit="flashes per 100 km²",
               updated=max((f.stat().st_mtime for f in files), default=None))
    return out


HEATMAPS = {h.id: h for h in [
    Heatmap("earthquakes", "Earthquakes", "Events", "density", earthquakes,
            attribution='Earthquakes: <a href="https://www.seismicportal.eu">EMSC</a>, CC BY 4.0',
            note="Number of earthquakes, not their strength. Some are quarry blasts, and small ones were "
                 "recorded much more completely in some years than in others."),
    Heatmap("lightning", "Lightning", "Events", "density", lightning, default="year",
            attribution='Lightning: contains modified <a href="https://www.eumetsat.int">EUMETSAT</a> Meteosat data',
            note="Flashes seen by satellite, in clouds and to the ground together. Positions are good to "
                 "several kilometres."),
]}

# ------------------------------------------------------------------ API
KEEP_S = 600
_cache: dict[tuple[str, str], tuple[float, dict]] = {}
_lock = threading.Lock()


def listing() -> list[dict]:
    return [h.meta() for h in HEATMAPS.values()]


def grid(hid: str, period: str | None = None) -> dict | None:
    """The grid of one heatmap and period (kept for 10 minutes); None if there is no such choice."""
    h = HEATMAPS.get(hid)
    period = period or (h.default if h else None)
    if h is None or period not in h.periods:
        return None
    with _lock:
        hit = _cache.get((hid, period))
        if hit is None or time.time() - hit[0] > KEEP_S:
            hit = (time.time(), {"id": hid, "period": period, "kind": h.kind, **h.build(period, pd.Timestamp.now("UTC"))})
            _cache[(hid, period)] = hit
    return hit[1]
