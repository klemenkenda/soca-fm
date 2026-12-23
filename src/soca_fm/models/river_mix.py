"""River gauges: Chronos-2 with the runoff of the catchment, mixed with a net made for floods (plan 13; D-104).

``chronos2_runoff`` knows how a gauge behaves hour by hour and where it stands now, and is timid: it
rarely goes beyond what it sees in its four weeks of context. The net (``forecast/river_net.py``) was fitted
on thirty years of days of every gauge, floods first, and goes as high as the rain sends it, but knows only
whole days. So the hours are those of the first, moved so that the mean of each 24 hours comes ``WEIGHTS``
of the way to that of the net, quantile by quantile. The move starts at nothing at the issue time and
runs along straight lines through the middles of the days.

**Water level.** The net answers in m3/s. The level of the same gauge is moved by what its rating curve
(level against flow, days of the last ten years of the archive) says the move of the flow is worth; only the
difference is taken, so a gauge whose zero was shifted does no harm.

**What it always misses by.** The archive ends in 2024, and some gauges have carried less water since (or a new
zero). The net is asked for the last fourteen days too, and if it missed to the same side on nearly all
of them, the median of its misses is taken off.

A gauge the net was not fitted on, or without a rating curve, keeps the forecast of ``chronos2_runoff``.
"""

from __future__ import annotations

import dataclasses
import re
from typing import Any

import numpy as np
import pandas as pd

from .base import CATCHMENT, Array, Context, QuantileForecast
from .chronos2_runoff import Chronos2Runoff

WEIGHTS = (0.25, 0.5, 0.5)  # of the net on the first, second and third day: chosen on the summer of 2020
DAY = 24
MIN_HOURS = 12  # known values of a day for its mean to count
CHECK = 14  # days behind on which the net is asked too, to see what it always misses by
ALWAYS = 0.8  # the share of those days on which it must have missed to the same side
_CODE = re.compile(r"^arso:hydro:surface:(\d+):")


def days(x: Array, least: int = 1) -> Array:
    """Means of whole days that end where ``x`` ends: [..., day]; NaN with fewer than ``least`` values."""
    n = x.shape[-1] // DAY
    cut = x[..., x.shape[-1] - n * DAY :].reshape(*x.shape[:-1], n, DAY)
    known = np.isfinite(cut)
    total = np.where(known, cut, 0).sum(-1)
    return np.asarray(np.where(known.sum(-1) >= least, total / np.maximum(known.sum(-1), 1), np.nan))


def ramp(move: Array, horizon: int) -> Array:
    """[..., day, quantile] -> [..., hour, quantile]: nothing now, the whole move in the middle of its day."""
    n = move.shape[-2]
    at = np.r_[0.0, (np.arange(n) + 0.5) * DAY]
    nodes = np.concatenate([np.zeros_like(move[..., :1, :]), move], axis=-2)
    h = np.clip(np.arange(1, horizon + 1) - 0.5, 0, at[-1])
    j = np.clip(np.searchsorted(at, h) - 1, 0, n - 1)
    f = ((h - at[j]) / (at[j + 1] - at[j]))[:, None]
    return np.asarray(nodes[..., j, :] * (1 - f) + nodes[..., j + 1, :] * f)


class RiverMix:
    name = "river_mix"
    version = "1"
    kind = "tsfm"
    runoff = True
    suffix = ""  # of the inputs it reads

    def __init__(self, weights: tuple[float, ...] = WEIGHTS, net: Any = None, **params: Any):
        self.weights = weights
        self.base = Chronos2Runoff(**params)
        self._net = net
        self.stats: dict[str, Any] = {}

    def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast:
        first = self.base.predict(ctx, horizon, quantiles)
        out, used = self.mix(ctx, first.values, quantiles)
        self.stats = {**self.base.stats, **used}
        return dataclasses.replace(first, values=out)

    def fitted(self) -> Any:
        from soca_fm.forecast import river_net

        return self._net or river_net.net()

    @staticmethod
    def habit(said: Array, y: Array, quantiles: list[float]) -> Array:
        """What the net has been missing by, lately and always: [gauge, day ahead].

        The median of measured less forecast over the last ``CHECK`` days, had it been asked on each of them,
        where nearly all of them (``ALWAYS``) go the same way; else nothing: the misses are then only scatter.
        A river that was diverted, or a gauge that was moved, since the archive ends is off by the same every
        day; a flood it missed is a day or two of fourteen, and does not move a median."""
        n = said.shape[2]
        middle = said[..., int(np.argmin(np.abs(np.array(quantiles) - 0.5)))]
        out = np.zeros((len(y), n))
        for h in range(n):  # asked at the end of day -CHECK - 1 + j, the first day ahead is y[:, j]
            miss = y[:, h:] - middle[:, : y.shape[1] - h, h]
            one_way = np.maximum((miss > 0).mean(axis=1), (miss < 0).mean(axis=1)) >= ALWAYS
            out[:, h] = np.where(one_way, np.median(miss, axis=1), 0)
        return out

    def mix(self, ctx: Context, base: Array, quantiles: list[float]) -> tuple[Array, dict[str, Any]]:
        """``base``, [series, hour, quantile], moved towards the net; and what was moved."""
        from soca_fm.forecast import river_net, runoff

        net, own = self.fitted(), self.suffix
        if f"runoff{own}" not in ctx.future_covariates:
            raise ValueError(f"{self.name} reads runoff{own} and the context of {ctx.group} has none")
        horizon = base.shape[1]
        if ctx.step != pd.Timedelta("1h") or horizon != river_net.AHEAD * DAY:
            raise ValueError(f"{self.name} forecasts {river_net.AHEAD} days by the hour")
        code = [m[1] if (m := _CODE.match(s.key)) else "" for s in ctx.series]
        ready = np.isfinite(ctx.future_covariates[f"runoff{own}"]).all(axis=1) & np.isfinite(base).all(axis=(1, 2))
        rows = [i for i, s in enumerate(ctx.series) if s.quantity == "discharge" and code[i] in net.row and ready[i]]
        used: dict[str, Any] = {"net": net.version, "net_flow": len(rows), "net_level": 0, "net_weights": list(self.weights)}  # fmt: skip
        out = base.copy()
        if not rows:
            return out, used
        codes = [code[i] for i in rows]
        which = np.array([net.row[c] for c in codes])
        mean = net.mean[which]
        rain, temp, snow = CATCHMENT
        past = {k: days(ctx.past_covariates[k + own][rows]) for k in ("runoff", *CATCHMENT)}
        coming = {k: days(ctx.future_covariates[k + own][rows]) for k in ("runoff", *CATCHMENT)}
        sim = past["runoff"] / mean[:, None]
        y = river_net.filled(days(ctx.y[rows], MIN_HOURS) / mean[:, None], sim)
        above, basin = river_net.upstream(y, mean, codes, runoff.gauges().above)
        # snow: what lies at the end of a day
        lying = ctx.past_covariates[snow + own][rows][:, ::-1][:, ::DAY][:, ::-1][:, -sim.shape[1] :]
        state = river_net.State(y, sim, above, basin, past[rain] * DAY, past[temp], lying)
        x = river_net.features(state)
        weather = (coming["runoff"] / mean[:, None], coming[rain] * DAY, coming[temp])
        flow_rain_temp = zip((sim, state.rain, state.temp), weather, strict=True)
        after = [river_net.later(np.concatenate([a, b], axis=1))[:, : sim.shape[1]] for a, b in flow_rain_temp]
        every = net.forecast(
            x[:, -CHECK - 1 :].reshape(-1, x.shape[-1]),
            river_net.ahead(state, *after)[:, -CHECK - 1 :].reshape(len(rows) * (CHECK + 1), -1),
            y[:, -CHECK - 1 :].reshape(-1),
            np.repeat(which, CHECK + 1),
        ).reshape(len(rows), CHECK + 1, river_net.AHEAD, -1)
        got = every[:, -1]
        got = np.clip(got + self.habit(every[:, :-1], y[:, -CHECK:], net.quantiles)[:, :, None], 0, None)
        got = np.stack([[np.interp(quantiles, net.quantiles, d) for d in g] for g in got])
        mine = np.swapaxes(days(np.swapaxes(base[rows], 1, 2)), 1, 2) / mean[:, None, None]  # [gauge, day, quantile]
        w = np.array(self.weights)[None, :, None]
        out[rows] = np.clip(base[rows] + ramp(w * (got - mine) * mean[:, None, None], horizon), 0, None)
        at = {c: k for k, c in enumerate(codes)}
        for i, s in enumerate(ctx.series):
            if s.quantity != "water_level" or code[i] not in at or not np.isfinite(base[i]).all():
                continue
            k = at[code[i]]
            move = net.level(int(which[k]), got[k]) - net.level(int(which[k]), np.clip(mine[k], 0, None))
            if np.isfinite(move).all():
                out[i] = base[i] + ramp(w[0] * move, horizon)
                used["net_level"] += 1
        return np.sort(out, axis=2), used


def make(**params: Any) -> RiverMix:
    return RiverMix(**params)
