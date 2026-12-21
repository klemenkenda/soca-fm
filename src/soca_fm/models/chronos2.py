"""Chronos-2, zero-shot: a pretrained model for time series, used as it comes (plan 13 step 7).

Nothing is trained here. Each series is given alone, as its context up to its newest known value;
the model answers with quantiles for the steps after it. A context that ends in values not yet
published is cut at its newest value and the forecast is made that much longer, so that every
series is forecast from what was really known (the same rule as in ``persistence``).

The model runs on the GPU when there is one, in half precision (D-013: the card has no native
bf16), else on the CPU. ``stats`` holds what the last call cost: seconds, the device and the peak
of GPU memory, which the run keeps with its inputs (acceptance check: under 9 GB).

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


class Chronos2:
    name = "chronos2"
    version = "1"
    kind = "tsfm"

    def __init__(self, weights: str = WEIGHTS, batch_size: int = 256, device: str | None = None, fp16: bool = True):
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
        if len(rows):
            gap = length - 1 - pos[rows]
            longest = horizon + int(gap.max())
            inputs = [y[r, : pos[r] + 1].astype(np.float32) for r in rows]
            pipe = _pipeline(self.weights, device)
            on_gpu = device.startswith("cuda")
            if on_gpu:
                torch.cuda.reset_peak_memory_stats()
            t = time.perf_counter()
            with torch.inference_mode(), torch.autocast("cuda", dtype=torch.float16, enabled=on_gpu and self.fp16):
                got, _mean = pipe.predict_quantiles(
                    inputs, prediction_length=longest, quantile_levels=list(quantiles), batch_size=self.batch_size
                )
            values = np.stack([g.float().cpu().numpy()[0] for g in got])  # [rows, longest, quantile]
            for i, r in enumerate(rows):
                out[r] = values[i, gap[i] : gap[i] + horizon]
            self.stats["seconds"] = round(time.perf_counter() - t, 3)
            self.stats["fp16"] = bool(on_gpu and self.fp16)
            if on_gpu:
                self.stats["gpu_peak_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 3)
            # quantiles of a pretrained model may cross by a hair: put them in order
            out[rows] = np.sort(out[rows], axis=2)
        return QuantileForecast([s.series_id for s in ctx.series], ctx.future_index[:horizon], list(quantiles), out)


def make(**params: Any) -> Chronos2:
    return Chronos2(**params)
