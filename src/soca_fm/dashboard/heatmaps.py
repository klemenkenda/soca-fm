"""Heatmaps for the sensor map. One entry in HEATMAPS = one more choice on the page.

Every heatmap, whatever it shows, is delivered as 0..255 colour steps (a grid, or stretches
of road) plus the scale that gives them meaning, so the page needs no change when a heatmap is
added. Three kinds look and mean different things:

  density   how many events happened around a place (earthquakes, lightning): adds up,
            fades out to nothing where there are none
  field     a quantity that has a value everywhere (temperature, PM10): must be
            interpolated or taken from a model, never summed; no data = transparent
  lines     a value per stretch of road, drawn on the road itself

The page shows one heatmap at a time: two colour scales on top of each other are unreadable.

To add one: write ``build(period, now) -> dict`` (``density_grid`` does the work for events)
and register it. Each heatmap names its own periods, because "all time" suits earthquakes
but not, say, the current air temperature.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

import pandas as pd

from ..ingest.common import DATA_DIR
from . import heatmap_sources as src
from .grids import PERIODS, _merc, _unmerc, density_grid, encode, since   # noqa: F401

RAW = DATA_DIR / "raw"


@dataclass(frozen=True)
class Heatmap:
    id: str
    label: str
    group: str                     # heading in the chooser once there are several
    kind: str                      # density | field | lines
    build: Callable[[str, pd.Timestamp], dict]
    attribution: str
    note: str = ""
    periods: tuple[str, ...] = ("week", "month", "year", "all")
    default: str = "month"
    ramp: str = "heat"             # colours, see RAMPS in static/sensors/heatmaps.js
    ready: Callable[[], bool] = lambda: True   # False: not offered (its data is not there yet)

    def meta(self) -> dict:
        return {"id": self.id, "label": self.label, "group": self.group, "kind": self.kind,
                "ramp": self.ramp, "attribution": self.attribution, "note": self.note, "default": self.default,
                "periods": [{"id": p, "label": PERIODS[p][0]} for p in self.periods]}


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


# ------------------------------------------------------------------ 112 interventions
def _interventions_file():
    from ..ingest.sos112 import NAME
    return RAW / NAME / "files" / "live_events.parquet"


def has_interventions() -> bool:
    return _interventions_file().exists()


def interventions(period: str, now: pd.Timestamp) -> dict:
    """The live list of SPIN. Its archive (2005 on) knows only the municipality, not the place."""
    from ..ingest.sos112 import LIVE_TYPES
    f = _interventions_file()
    ev = pd.read_parquet(f)
    first, start = ev["start"].min(), since(period, now)
    ev = ev[(ev["start"] >= start) & (ev["start"] <= now)]
    at = ev.dropna(subset=["lat", "lon"])
    out = density_grid(at["lat"], at["lon"], (45.4, 13.3, 46.9, 16.7), sigma_km=4.0)
    text = f"{len(at):,} intervention{'' if len(at) == 1 else 's'}"
    if len(at):
        kinds = at["type"].map(lambda t: LIVE_TYPES[t][1] if t in LIVE_TYPES else "Other").value_counts()
        text += ": " + ", ".join(f"{k[0].lower() + k[1:]} {n:,}" for k, n in kinds.items())
    if len(at) < len(ev):
        text += f". Without a place: {len(ev) - len(at):,}"
    if first > start + pd.Timedelta(hours=1):
        text += f". Since {first.day} {first:%b %Y}, when collection began"
    out.update(n=len(at), summary=text, unit="per 100 km²", updated=f.stat().st_mtime)
    return out


HEATMAPS = {h.id: h for h in [
    Heatmap("earthquakes", "Earthquakes", "Events", "density", earthquakes, ramp="violet",
            attribution='Earthquakes: <a href="https://www.seismicportal.eu">EMSC</a>, CC BY 4.0',
            note="Number of earthquakes, not their strength. Some are quarry blasts, and small ones were "
                 "recorded much more completely in some years than in others."),
    Heatmap("lightning", "Lightning", "Events", "density", lightning,
            periods=("day", "week", "month", "year", "all"), default="year", ramp="gold",
            attribution='Lightning: contains modified <a href="https://www.eumetsat.int">EUMETSAT</a> Meteosat data',
            note="Flashes seen by satellite, in clouds and to the ground together. Positions are good to "
                 "several kilometres."),
    Heatmap("interventions", "Emergency interventions (112)", "Events", "density", interventions,
            periods=("day", "week", "month"), default="day", ramp="teal", ready=has_interventions,
            attribution='Interventions: <a href="https://spin3.sos112.si/javno/zemljevid">URSZR, SPIN</a>',
            note="Calls to firefighters and other rescue units: fires, accidents, technical help, spills. Places are known to "
                 "about 1 km. Help to ill people is left out. Road accidents here can also be among the traffic accidents."),
    Heatmap("accidents", "Traffic accidents", "Roads", "lines", src.accidents, periods=("day", "week", "years3", "all"), default="years3",
            attribution=src.POLICE, ready=src.has_accidents,
            note="Accidents recorded by the police, counted along the road. Busy roads and towns have more accidents because "
                 "they have more traffic: this is not the risk per driver."),
    Heatmap("accidents_serious", "Serious and fatal accidents", "Roads", "lines", src.accidents_serious,
            periods=("years3", "all"), default="years3", ramp="magenta", attribution=src.POLICE, ready=src.has_accidents,
            note="Accidents in which someone was killed or seriously injured, counted along the road."),
    Heatmap("jams", "Slow traffic", "Roads", "lines", src.jams, periods=("now", "day", "week"), default="now", ramp="blue",
            attribution=src.NAP, ready=src.has_jams,
            note="Stretches where driving takes at least twice as long as on an empty road, from vehicle data. "
                 "Includes waiting at traffic lights."),
    Heatmap("temperature", "Air temperature", "Weather and air", "field", src.temperature, periods=("now",), default="now",
            ramp="temperature", attribution=f"{src.ARSO}, {src.NAP}, {src.SLOCLIM}", ready=src.has_climate,
            note="Estimated between stations: the usual temperature of the month at each place, shifted by how "
                 "much warmer or colder the nearby stations are now. Cold air in valleys can be missed."),
    Heatmap("pm10", "PM10 particles", "Weather and air", "field", src.pm10, periods=("day", "week"), default="day",
            attribution=src.ARSO, ready=src.has_climate,
            note="Only within 10 km of a measuring station; elsewhere there is nothing to base a value on. "
                 "Unchecked hourly data."),
    Heatmap("rain_climate", "Yearly precipitation", "Climate", "field", src.rain_climate, periods=src.CLIMATE,
            default="1991_2020", ramp="rain", attribution=src.SLOCLIM, ready=src.has_climate,
            note="Average per year. The colours mean the same in all three periods."),
    Heatmap("temperature_climate", "Mean temperature", "Climate", "field", src.temperature_climate, periods=src.CLIMATE,
            default="1991_2020", ramp="temperature", attribution=src.SLOCLIM, ready=src.has_climate,
            note="Average of the daily highs and lows. The colours mean the same in all three periods."),
]}

# ------------------------------------------------------------------ API
KEEP_S = 600
_cache: dict[tuple[str, str], tuple[float, dict]] = {}
_locks = {k: threading.Lock() for k in HEATMAPS}   # a slow one does not hold up the others


def listing() -> list[dict]:
    return [h.meta() for h in HEATMAPS.values() if h.ready()]


def grid(hid: str, period: str | None = None) -> dict | None:
    """The grid of one heatmap and period (kept for 10 minutes); None if there is no such choice."""
    h = HEATMAPS.get(hid)
    period = period or (h.default if h else None)
    if h is None or period not in h.periods or not h.ready():
        return None
    with _locks[hid]:
        hit = _cache.get((hid, period))
        if hit is None or time.time() - hit[0] > KEEP_S:
            hit = (time.time(), {"id": hid, "period": period, "kind": h.kind, "ramp": h.ramp, **h.build(period, pd.Timestamp.now("UTC"))})
            _cache[(hid, period)] = hit
    return hit[1]
