"""Rain and snow into river flow: a small conceptual model of a catchment (HBV; Bergström 1992).

    flow, state, snow = simulate(np, params, rain, temp, pet(temp, day_of_year))      # [gauge, step] each

A step is six hours, the interval of ECMWF's open runs. Per gauge, water passes through

1. **snow**: in five bands of elevation (colder and warmer than the mean by ``spread``) precipitation
   falls as snow below about 0 °C, lies, and melts by degree-days, faster when it rains on it;
2. **soil**: takes up water until it is wet, gives it back by evaporation; the wetter, the more runs off;
3. **two stores**: a fast one with a threshold (a flood) and a slow one (the flow of a dry month);
4. **the channel**: two equal reservoirs in a row delay and flatten the wave.

The same function runs on numpy (a forecast) and on torch (the calibration, thousands of parameter
sets at once): ``xp`` is the module. All depths are in mm over the catchment. What turns the mm of a
step into m3/s is fitted too (``scale`` in runoff.json) and stands for the area, which is not taken
from a map.
"""

from __future__ import annotations

from typing import Any

import numpy as np

STEP_H = 6
BANDS = (-1.4, -0.7, 0.0, 0.7, 1.4)
# name -> lower bound, upper bound, searched on a logarithmic scale
BOUNDS: dict[str, tuple[float, float, bool]] = {
    "warmer": (-6.0, 4.0, False),  # °C, the catchment against its weather points
    "spread": (0.2, 5.0, False),  # °C, half the range of the bands
    "wetter": (0.6, 1.8, False),  # precipitation of the catchment over that of its points
    "melt": (0.2, 2.0, True),  # mm per °C and step
    "field": (40.0, 600.0, True),  # mm, what the soil holds
    "beta": (0.8, 6.0, False),
    "dry": (0.3, 1.0, False),  # share of `field` from which evaporation is held back
    "evap": (0.4, 1.6, False),
    "crest": (2.0, 80.0, True),  # mm, threshold of the fast store
    "k0": (0.03, 0.9, True),
    "k1": (0.005, 0.4, True),
    "perc": (0.02, 2.0, True),  # mm per step into the slow store
    "k2": (0.0002, 0.03, True),
    "route": (0.05, 12.0, True),  # steps
}


def pet(temp: Any, day_of_year: Any, lat: float = 46.1) -> Any:
    """Potential evaporation in mm per step (Oudin et al. 2005): radiation at the top of the air and temperature."""
    phi = np.radians(lat)
    d = 0.409 * np.sin(2 * np.pi * day_of_year / 365 - 1.39)
    ws = np.arccos(np.clip(-np.tan(phi) * np.tan(d), -1, 1))
    near = 1 + 0.033 * np.cos(2 * np.pi * day_of_year / 365)
    ra = 37.6 * near * (ws * np.sin(phi) * np.sin(d) + np.cos(phi) * np.cos(d) * np.sin(ws))  # MJ/m2/day
    return ra / 2.45 * np.clip(temp + 5, 0, None) / 100 * STEP_H / 24


def simulate(
    xp: Any, p: dict[str, Any], rain: Any, temp: Any, evap: Any, state: dict[str, Any] | None = None
) -> tuple[Any, dict[str, Any], Any]:
    """Runoff in mm per step, the state after the last step, and the snow (mm of water) at each step.

    ``rain``, ``temp``, ``evap``: [..., time]; every parameter and state broadcasts against [...]."""
    n = rain.shape[-1]
    zero = rain[..., 0] * p["wetter"] * 0
    s = state or {}
    snow = s.get("snow", zero[..., None] * p["tiers"])
    soil = s.get("soil", zero + 0.6 * p["field"])
    fast, slow = s.get("fast", zero), s.get("slow", zero + 10)
    r1, r2 = s.get("r1", zero), s.get("r2", zero)
    out, pack = [], []
    keep = xp.exp(-1 / p["route"])
    for t in range(n):
        fall = rain[..., t] * p["wetter"]
        warm = temp[..., t] + p["warmer"]
        tb = warm[..., None] + p["tiers"]
        wet = 1 / (1 + xp.exp(-(tb - 0.7) / 0.6))  # the share that falls as rain
        lies = snow + fall[..., None] * (1 - wet)
        gone = xp.minimum(lies, xp.clip(tb, 0, None) * (p["melt"][..., None] + 0.0125 * fall[..., None] * wet))
        snow = lies - gone
        water = (fall[..., None] * wet + gone).mean(-1)
        pack.append(snow.mean(-1))
        full = xp.clip(soil / p["field"], 0, 1)
        runs = water * full ** p["beta"]
        soil = soil + water - runs
        over = xp.clip(soil - p["field"], 0, None)
        soil = soil - over
        soil = xp.clip(soil - evap[..., t] * p["evap"] * xp.clip(soil / (p["dry"] * p["field"]), 0, 1), 0, None)
        fast = fast + runs + over
        down = xp.minimum(fast, p["perc"])
        fast, slow = fast - down, slow + down
        q0 = p["k0"] * xp.clip(fast - p["crest"], 0, None)
        q1 = p["k1"] * (fast - q0)
        q2 = p["k2"] * slow
        fast, slow = fast - q0 - q1, slow - q2
        r1 = r1 + q0 + q1 + q2
        o1 = r1 * (1 - keep)
        r1, r2 = r1 - o1, r2 + o1
        o2 = r2 * (1 - keep)
        r2 = r2 - o2
        out.append(o2)
    end = {"snow": snow, "soil": soil, "fast": fast, "slow": slow, "r1": r1, "r2": r2}
    return xp.stack(out, -1), end, xp.stack(pack, -1)


def tiers(xp: Any, spread: Any) -> Any:
    """How much warmer each band is than the mean of the catchment, °C: [..., band]."""
    return xp.stack([spread * b for b in BANDS], -1)


def scaled(xp: Any, unit: Any) -> dict[str, Any]:
    """Parameters from numbers in 0..1: ``unit`` is [..., parameter] in the order of ``BOUNDS``."""
    out = {}
    for i, (name, (lo, hi, log)) in enumerate(BOUNDS.items()):
        u = unit[..., i]
        out[name] = lo * xp.exp(u * float(np.log(hi / lo))) if log else lo + u * (hi - lo)
    out["tiers"] = tiers(xp, out["spread"])
    return out
