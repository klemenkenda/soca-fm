"""GPU sanity check & micro-benchmark for SOČA-FM workloads.

  python scripts/gpu_check.py            # device info, matmul TFLOPS, VRAM probe
  python scripts/gpu_check.py --chronos  # + Chronos-2 zero-shot smoke test (downloads weights)
"""
from __future__ import annotations

import argparse
import json
import platform
import time


def bench_matmul(torch, dtype, n=8192, iters=20):
    a = torch.randn(n, n, device="cuda", dtype=dtype)
    b = torch.randn(n, n, device="cuda", dtype=dtype)
    for _ in range(3):
        a @ b
    torch.cuda.synchronize()
    t = time.perf_counter()
    for _ in range(iters):
        a @ b
    torch.cuda.synchronize()
    dt = time.perf_counter() - t
    return 2 * n ** 3 * iters / dt / 1e12


def vram_probe(torch, step_gb=0.25):
    """Allocate up to 2x physical VRAM. On Windows the driver's 'CUDA sysmem
    fallback' may silently spill into system RAM: allocatable > physical means
    spill-over is enabled (OOM won't be raised, training just gets slow)."""
    limit = 2 * torch.cuda.get_device_properties(0).total_memory / 2 ** 30
    blocks, got = [], 0.0
    try:
        while got < limit:
            blocks.append(torch.empty(int(step_gb * 2 ** 30), dtype=torch.uint8, device="cuda"))
            got += step_gb
    except RuntimeError:
        pass
    del blocks
    torch.cuda.empty_cache()
    return got


def chronos_smoke(torch):
    import numpy as np
    import pandas as pd
    from chronos import BaseChronosPipeline

    pipe = BaseChronosPipeline.from_pretrained("amazon/chronos-2", device_map="cuda")
    # synthetic daily-seasonal hourly series (like temperature), 64 series × 2 weeks
    t = np.arange(24 * 14)
    df = pd.concat([pd.DataFrame({"id": f"s{i}", "timestamp": pd.date_range("2024-01-01", periods=len(t), freq="h"),
                                  "target": 10 + 5 * np.sin(2 * np.pi * (t + i) / 24) + np.random.randn(len(t))})
                    for i in range(64)])
    torch.cuda.synchronize()
    t0 = time.perf_counter()
    pred = pipe.predict_df(df, prediction_length=48, quantile_levels=[0.1, 0.5, 0.9],
                           id_column="id", timestamp_column="timestamp", target="target")
    torch.cuda.synchronize()
    return {"chronos2_series": 64, "horizon": 48, "seconds": round(time.perf_counter() - t0, 2),
            "pred_rows": len(pred), "peak_mem_gb": round(torch.cuda.max_memory_allocated() / 2 ** 30, 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chronos", action="store_true")
    args = ap.parse_args()
    import torch

    out = {"python": platform.python_version(), "torch": torch.__version__,
           "cuda_available": torch.cuda.is_available()}
    if not torch.cuda.is_available():
        print(json.dumps(out, indent=1))
        return
    p = torch.cuda.get_device_properties(0)
    out.update({"device": p.name, "capability": f"{p.major}.{p.minor}", "vram_gb": round(p.total_memory / 2 ** 30, 1),
                "sm_count": p.multi_processor_count, "torch_cuda": torch.version.cuda,
                "cudnn": torch.backends.cudnn.version(),
                "bf16_supported": torch.cuda.is_bf16_supported()})
    out["tflops_fp32"] = round(bench_matmul(torch, torch.float32), 1)
    out["tflops_fp16"] = round(bench_matmul(torch, torch.float16), 1)
    out["allocatable_vram_gb"] = vram_probe(torch)
    out["sysmem_fallback_active"] = out["allocatable_vram_gb"] > out["vram_gb"] + 0.5
    out["note_bf16"] = "Turing (7.x) has no native bf16: use fp16 autocast" if p.major < 8 else ""
    torch.cuda.reset_peak_memory_stats()
    if args.chronos:
        out["chronos"] = chronos_smoke(torch)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
