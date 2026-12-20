"""Lightning flashes seen by the satellite (EUMETSAT MTG Lightning Imager), one event per flash.

Counted on sentinel on 2026-12-20: 298 thousand flashes in the second half of 2024, 379 thousand in
2025, 430 thousand in 2026. That is far below the 5 million a year at which the plan asks for a
table of their own, so flashes are rows of ``event`` (D-035). The satellite has no id for a flash:
the id is its time and place as the file writes them.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .store import Parsed


def parse(path: Path) -> Parsed:
    """``raw/lightning/files/flashes_<YYYY-MM>.csv``. The place is the centre of light seen from
    above, on pixels of about 7 km: ``approximate``. Magnitude is the number of light pulses
    (groups) of the flash."""
    d = pd.read_csv(path, dtype={"time": str})
    d = d.dropna(subset=["time", "lat", "lon"])
    t = pd.to_datetime(d["time"], utc=True, format="ISO8601")
    lat, lon = d["lat"].round(4), d["lon"].round(4)

    def whole(c: str) -> pd.Series:
        return d[c].round().astype("Int64") if c in d else pd.Series(pd.NA, index=d.index)

    attrs = [
        {"duration_ms": a, "footprint_px": b, "pixel_events": c}
        for a, b, c in zip(whole("duration_ms"), whole("footprint_px"), whole("events"), strict=True)
    ]
    rows = pd.DataFrame(
        {
            "type": "lightning",
            "ext_id": (d["time"] + "|" + lat.map("{:.4f}".format) + "|" + lon.map("{:.4f}".format)).to_numpy(),
            "t_start": t.to_numpy(),
            "x": lon.to_numpy(),
            "y": lat.to_numpy(),
            "srid": 4326,
            "geom_quality": "approximate",
            "magnitude": d["groups"].to_numpy() if "groups" in d else None,
            "attrs": attrs,
        }
    )
    return Parsed(rows, rows_read=len(d))


__all__ = ["parse"]
