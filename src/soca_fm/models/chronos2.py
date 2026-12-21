"""Chronos-2, zero-shot: a pretrained model for time series, used as it comes (plan 13 step 7).

Nothing is trained here. Each series is given alone, as its context up to its newest known value;
the model answers with quantiles for the steps after it. A context that ends in values not yet
published is cut at its newest value and the forecast is made that much longer, so that every
series is forecast from what was really known (the same rule as in ``persistence``).

The model runs on the GPU when there is one, in half precision (D-013: the card has no native
bf16), else on the CPU. ``stats`` holds what the last call cost: seconds, the device and the peak
of GPU memory, which the run keeps with its inputs (acceptance check: under 9 GB).

**With covariates** (``chronos2_nwp``): the model is also given the weather fields of the context,
their past beside the target and their future over the steps asked for (the interface of
``chronos-forecasting`` 3: a dictionary per series with ``target``, ``past_covariates`` and
``future_covariates``). Series whose newest value is equally old are asked together, because the
future of a covariate must be exactly as long as the forecast. A series without a grid point, or
with a field that has no value ahead, is forecast without covariates, and ``stats`` counts them.

``fields`` names the inputs that are read (by default the weather, not the flow of ``forecast/runoff.py``);
one of them without a future is given as past only, and a series that lacks it goes without it.

Needs the extra ``tsfm`` (``torch`` and ``chronos-forecasting``); both are imported at the first
forecast only, so that naming the model costs nothing where it is not run.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import numpy as np

from .base import Context, QuantileForecast, last_valid

WEIGHTS = "amazon/chronos-2"
RIVER = ("runoff", "upstream")  # inputs of the river gauges: read by the models that name them (chronos2_runoff)
MIN_VALUES = 32  # a series with fewer known values in its context is not forecast

_lock = threading.Lock()
_pipelines: dict[tuple[str, str], Any] = {}


def _pipeline(weights: str, device: str) -> Any:
    with _lock:
        if (weights, device) not in _pipelines:
            from chronos import BaseChronosPipeline

            try:  # the weights already on this machine, without asking the hub whether they are the newest
                pipe = BaseChronosPipeline.from_pretrained(weights, device_map=device, local_files_only=True)
            except OSError:
                pipe = BaseChronosPipeline.from_pretrained(weights, device_map=device)
            _pipelines[weights, device] = pipe
        return _pipelines[weights, device]


def _whole(x: Any) -> Any:
    """A covariate without holes: read along a straight line between its values, held at the ends."""
    ok = np.isfinite(x)
    if ok.all():
        return x
    at = np.arange(len(x))
    return np.interp(at, at[ok], x[ok])


class Chronos2:
    version = "1"
    kind = "tsfm"

    def __init__(
        self,
        weights: str = WEIGHTS,
        batch_size: int = 256,
        device: str | None = None,
        fp16: bool = True,
        covariates: bool = False,
        name: str = "chronos2",
        fields: tuple[str, ...] | None = None,
    ):
        self.fields = fields
        self.name = name
        self.covariates = covariates
        self.weights = weights
        self.batch_size = batch_size
        self.device = device
        self.fp16 = fp16
        self.stats: dict[str, Any] = {}

    def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast:
        import torch

        y = ctx.y
        n, length = y.shape
        out = np.full((n, horizon, len(quantiles)), np.nan)
        pos, _ = last_valid(y)
        enough = np.isfinite(y).sum(axis=1) >= MIN_VALUES
        rows = np.flatnonzero((pos >= 0) & enough)
        device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.stats = {"device": device, "series": len(rows), "weights": self.weights}
        names: list[str] = []
        behind: list[str] = []  # inputs known up to the issue time only
        if self.covariates:
            mine = [k for k in ctx.past_covariates if (k in self.fields if self.fields else k not in RIVER)]
            names = sorted(set(mine) & set(ctx.future_covariates))
            behind = sorted(set(mine) - set(names)) if self.fields else []
            if not names:
                raise ValueError(f"{self.name} reads weather inputs and the context of {ctx.group} has none")
        if len(rows):
            gap = length - 1 - pos[rows]
            pipe = _pipeline(self.weights, device)
            on_gpu = device.startswith("cuda")
            if on_gpu:
                torch.cuda.reset_peak_memory_stats()
            t = time.perf_counter()
            # past and future of every field in one row per series, so that it can be cut where the target ends
            full = {k: np.concatenate([ctx.past_covariates[k], ctx.future_covariates[k]], axis=1) for k in names}
            given = np.array(
                [bool(names) and all(np.isfinite(full[k][r, pos[r] + 1 :]).any() for k in names) for r in rows],
                dtype=bool,
            )
            calls: list[tuple[Any, int, list[Any]]] = []  # which of `rows`, how far, what the model is given
            plain = np.flatnonzero(~given)
            if len(plain):
                series = [y[rows[i], : pos[rows[i]] + 1].astype(np.float32) for i in plain]
                calls.append((plain, horizon + int(gap[plain].max()), series))
            also = np.array(
                [bool(behind) and all(np.isfinite(ctx.past_covariates[k][r]).any() for k in behind) for r in rows]
            )
            # one call takes series of one length ahead and with the same inputs
            for g, more in sorted({(int(a), bool(b)) for a, b in zip(gap[given], also[given], strict=True)}):
                same = np.flatnonzero(given & (gap == g) & (also == more))
                tasks = []
                for i in same:
                    r, cut = rows[i], pos[rows[i]] + 1
                    whole = {k: _whole(full[k][r]).astype(np.float32) for k in names}
                    past = {k: v[:cut] for k, v in whole.items()}
                    if more:
                        past |= {k: _whole(ctx.past_covariates[k][r]).astype(np.float32)[:cut] for k in behind}
                    tasks.append(
                        {
                            "target": y[r, :cut].astype(np.float32),
                            "past_covariates": past,
                            "future_covariates": {k: v[cut : cut + g + horizon] for k, v in whole.items()},
                        }
                    )
                calls.append((same, horizon + g, tasks))
            with torch.inference_mode(), torch.autocast("cuda", dtype=torch.float16, enabled=on_gpu and self.fp16):
                for which, ahead, inputs in calls:
                    got, _mean = pipe.predict_quantiles(
                        inputs, prediction_length=ahead, quantile_levels=list(quantiles), batch_size=self.batch_size
                    )
                    for i, g in zip(which, got, strict=True):
                        values = g.float().cpu().numpy()[0]  # [ahead, quantile]
                        out[rows[i]] = values[gap[i] : gap[i] + horizon]
            if names:
                self.stats.update(covariates=names + behind, with_covariates=int(given.sum()))
                if behind:
                    self.stats["with_past_only"] = int((given & also).sum())
            self.stats["seconds"] = round(time.perf_counter() - t, 3)
            self.stats["fp16"] = bool(on_gpu and self.fp16)
            if on_gpu:
                self.stats["gpu_peak_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 3)
            # quantiles of a pretrained model may cross by a hair: put them in order
            out[rows] = np.sort(out[rows], axis=2)
        return QuantileForecast([s.series_id for s in ctx.series], ctx.future_index[:horizon], list(quantiles), out)


def make(**params: Any) -> Chronos2:
    return Chronos2(**params)
