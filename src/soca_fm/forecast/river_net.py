"""A small neural network for the flow of the next days, made to go beyond what was ever measured (plan 13; D-103).

    net = river_net.net()
    x = river_net.features(state)                       # [gauge, day, feature]: of every day, from it and before
    q = net.forecast(x[:, -1], river_net.ahead(state, sim, rain, temp), state.y[:, -1], rows)

It answers in days: the mean flow of the first, second and third 24 hours after the last known one, as
quantiles, in units of the gauge's mean flow. What it is given (``features``) are the past flow and what
can be said of it in one number (changes, means, highest values), the same of the gauges next upstream and
of all gauges upstream together, the simulated flow of the catchment (``runoff.py``), its rain summed over
one to 28 days, its temperature and its snow; and for the days ahead (``ahead``) the simulated flow, rain,
temperature, melt, and rain times how wet the catchment is.

**Beyond the record.** The answer is the last flow plus a straight-line part in all of these plus a net of
rectified linear units. Both grow without bound with the rain, unlike a tree or a squashing unit, which
can only repeat the highest flow it was fitted on.

The same two functions serve the fit (``river_net_fit.py``, daily archive) and a live forecast (24-hour means
that end at the issue time), so the net can not be given one thing in training and another in use.
"""

from __future__ import annotations

import dataclasses
import functools
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from soca_fm.models.base import Array

FILE = Path(__file__).with_name("river_net.npz")
DAYS = 28  # days behind the last known one that `features` looks at: the context of the group
AHEAD = 3
REACH = 15.0  # the net sees its inputs up to this many standard deviations; the straight-line part sees all


@dataclasses.dataclass
class State:
    """What is known, per gauge and day: [gauge, day]. Flows in units of the gauge's mean; no NaN."""

    y: Array  # measured; where it is not, the simulated flow
    sim: Array
    above: Array  # the gauges next upstream; the gauge itself where there is none
    basin: Array  # [gauge, day, 3]: all gauges upstream: together, the highest, the plain mean
    rain: Array  # mm a day
    temp: Array  # °C
    snow: Array  # mm of water


def filled(y: Array, sim: Array, days: int = 5) -> Array:
    """The measured flow, held for a few days where it is missing, then the simulated one."""
    held = pd.DataFrame(y.T).ffill(limit=days).to_numpy().T
    return np.where(np.isfinite(held), held, sim)


def upstream(y: Array, mean: Array, codes: list[str], next_above: dict[str, list[str]]) -> tuple[Array, Array]:
    """(``above``, ``basin``) of ``State`` from the flows of the gauges ``codes``."""
    at = {c: i for i, c in enumerate(codes)}
    above, basin = y.copy(), np.stack([y, y, y], -1)
    for i, c in enumerate(codes):
        first = [at[a] for a in next_above.get(c, []) if a in at]
        if first:
            above[i] = mean[first] @ y[first] / mean[first].sum()
        every, todo = set(), list(next_above.get(c, []))
        while todo:
            a = todo.pop()
            if a not in every:
                every.add(a)
                todo += next_above.get(a, [])
        rows = [at[a] for a in sorted(every) if a in at]
        if rows:
            basin[i] = np.stack([mean[rows] @ y[rows] / mean[rows].sum(), y[rows].max(0), y[rows].mean(0)], -1)
    return above, basin


def _lag(a: Array, k: int) -> Array:
    out = np.roll(a, k, axis=1)
    out[:, :k] = a[:, :1]
    return out


def _roll(a: Array, k: int, how: str = "mean") -> Array:
    return np.asarray(getattr(pd.DataFrame(a.T).rolling(k, min_periods=1), how)().to_numpy().T)


def features(s: State) -> Array:
    """[gauge, day, feature]: of every day, from that day and the ``DAYS`` before it."""
    y, sim, rain = s.y, s.sim, s.rain
    out = [y] + [y - _lag(y, k) for k in range(1, 11)]
    out += [_roll(y, k) - y for k in (3, 7, 14, 28)] + [_roll(y, k, "max") - y for k in (3, 7, 28)]
    out += [sim - y] + [sim - _lag(sim, k) for k in (1, 2, 3, 5)]
    out += [s.above - y] + [s.above - _lag(s.above, k) for k in (1, 2, 3)]
    for j in range(3):
        b = s.basin[..., j]
        out += [b - y, b - _lag(b, 1), b - _lag(b, 2)]
    out += [_roll(s.basin[..., 0], 7) - y]
    out += [rain / 50] + [_lag(rain, k) / 50 for k in range(1, 5)]
    out += [_roll(rain, k, "sum") / (20 * k**0.5) for k in (3, 5, 7, 14, 28)]
    out += [_roll(s.temp, k) / 10 for k in (1, 3, 7)] + [s.snow / 100, (s.snow - _lag(s.snow, 3)) / 50]
    return np.stack(out, -1).astype("float32")


def later(a: Array) -> Array:
    """The AHEAD days after each day: [gauge, day, AHEAD]; NaN where the record has ended."""
    whole = np.concatenate([a, np.full((len(a), AHEAD), np.nan)], axis=1)
    return np.stack([whole[:, h : h + a.shape[1]] for h in range(1, AHEAD + 1)], -1)


def ahead(s: State, sim: Array, rain: Array, temp: Array) -> Array:
    """What is known of the days ahead of each day: [gauge, day, feature]; ``sim``, ``rain``, ``temp``: [gauge, day, AHEAD]."""
    fallen = np.cumsum(rain, -1) / 50
    wet = (_roll(s.rain, 28, "sum") / 100)[..., None]
    melt = np.minimum(s.snow, 100)[..., None] / 100 * np.clip(temp, 0, None) / 10
    flow = np.minimum(s.y, 10)[..., None]
    parts = [sim - s.sim[..., None], rain / 50, temp / 10, fallen * wet, fallen * flow, fallen**2, melt, melt * fallen]
    return np.concatenate(parts, -1).astype("float32")


@dataclasses.dataclass(frozen=True)
class Net:
    codes: list[str]
    mean: Array  # m3/s
    quantiles: list[float]
    scale: Array  # what each input is divided by
    members: list[dict[str, Any]]  # weights of the nets whose answers are averaged
    levels: Array  # [gauge, point]: water level (cm) at `flows` times the mean flow, NaN where not known
    flows: Array
    version: str

    @functools.cached_property
    def row(self) -> dict[str, int]:
        return {c: i for i, c in enumerate(self.codes)}

    def forecast(self, x: Array, coming: Array, last: Array, rows: Any) -> Array:
        """[case, AHEAD, quantile] in units of the mean flow; ``rows``: which gauge each case is of."""
        z = np.concatenate([x, coming], -1) / self.scale
        total = np.zeros((len(z), AHEAD * len(self.quantiles)))
        for w in self.members:
            e = w["gauge"][rows]
            h = np.concatenate([np.clip(z, -REACH, REACH), e], -1)
            for k in ("1", "2"):
                h = np.maximum(h @ w["w" + k].T + w["b" + k], 0)
            line = (z * (1 + e @ w["wf"].T + w["bf"])) @ w["wl"].T + w["bl"]
            total += line + h @ w["w3"].T + w["b3"]
        out = total.reshape(len(z), AHEAD, -1) / len(self.members) + last[:, None, None]
        return np.asarray(np.sort(np.clip(out, 0, None), axis=2))

    def level(self, row: int, flow: Array) -> Array:
        """Water level (cm) at a flow in units of the mean; above the highest known point along its last slope."""
        known = np.isfinite(self.levels[row])
        if known.sum() < 5:
            return np.full(np.shape(flow), np.nan)
        x, y = self.flows[known], self.levels[row][known]
        slope = (y[-1] - y[-3]) / (x[-1] - x[-3])
        return np.asarray(np.interp(flow, x, y) + np.clip(flow - x[-1], 0, None) * slope)


def save(path: Path, n: Net) -> None:
    arrays: dict[str, Any] = {"codes": np.array(n.codes), "mean": n.mean.astype("float32"), "version": n.version,
                              "quantiles": np.array(n.quantiles), "scale": n.scale.astype("float32"),
                              "levels": n.levels.astype("float32"), "flows": n.flows.astype("float32"),
                              "members": len(n.members)}  # fmt: skip
    for i, m in enumerate(n.members):
        arrays |= {f"m{i}_{k}": v.astype("float16") for k, v in m.items()}
    np.savez_compressed(path, **arrays)


def load(path: Path) -> Net:
    with np.load(path) as z:
        members = [
            {k.split("_", 1)[1]: z[k].astype("float64") for k in z.files if k.startswith(f"m{i}_")}
            for i in range(int(z["members"]))
        ]
        wide = {k: z[k].astype("float64") for k in ("mean", "scale", "levels", "flows")}
        return Net([str(c) for c in z["codes"]], wide["mean"], [float(q) for q in z["quantiles"]], wide["scale"],
                   members, wide["levels"], wide["flows"], str(z["version"]))  # fmt: skip


@functools.cache
def net(path: Path = FILE) -> Net:
    return load(path)
