"""Climate averages for the heatmaps, from the daily 500 m SLOCLIM v2 grids (1950-2024).

Reading the 16 GB of daily grids takes minutes, the result never changes: run once after SLOCLIM
is downloaded. Until the file exists the climate heatmaps are simply not offered.

  python -m soca_fm.dashboard.climate_grids [--source DIR] [--out FILE]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from ..ingest.common import DATA_DIR

SOURCE = DATA_DIR / "raw" / "published" / "files" / "sloclim_v2"
OUT = DATA_DIR / "dashboard" / "heatmaps" / "climate.npz"
PERIODS = {"1961_1990": (1961, 1990), "1991_2020": (1991, 2020), "2015_2024": (2015, 2024)}


def accumulate(path: Path, var: str):
    """-> lat, lon, {year*100+month: (sum, days)} of one daily file."""
    import h5py
    out = {}
    with h5py.File(path) as h:
        d = h[var]
        month = np.datetime64("1970-01-01") + h["time"][:].astype("timedelta64[D]")
        month = month.astype("datetime64[M]").astype(int)
        step = (d.chunks or (1000,))[0]
        for i in range(0, d.shape[0], step):      # whole chunks: each is unpacked once
            block = d[i:i + step].astype("float32")
            block[block <= -9000] = np.nan
            for m in np.unique(month[i:i + step]):
                b = block[month[i:i + step] == m]
                s, n = out.get(m, (0.0, 0))
                out[m] = (s + b.sum(axis=0, dtype="float64"), n + len(b))
            print(f"{var} {min(i + step, d.shape[0])}/{d.shape[0]}", flush=True)
        return h["latitude"][:], h["longitude"][:], {(1970 + m // 12) * 100 + m % 12 + 1: v for m, v in out.items()}


def build(source: Path, out: Path) -> None:
    res = {}
    lat, lon, p = accumulate(source / "sloclim_v2_pcp.nc", "pcp")
    _, _, hi = accumulate(source / "sloclim_v2_tmax.nc", "tmax")
    _, _, lo = accumulate(source / "sloclim_v2_tmin.nc", "tmin")
    t = {k: ((hi[k][0] + lo[k][0]) / 2, hi[k][1]) for k in hi}
    for name, (a, b) in PERIODS.items():
        ks = [k for k in p if a <= k // 100 <= b]
        res[f"pcp_{name}"] = sum(p[k][0] for k in ks) / (b - a + 1)                        # mm per year
        res[f"t_{name}"] = sum(t[k][0] for k in ks) / sum(t[k][1] for k in ks)              # mean of daily max and min
    for m in range(1, 13):
        ks = [k for k in t if 1991 <= k // 100 <= 2020 and k % 100 == m]
        res[f"t_month_{m}"] = sum(t[k][0] for k in ks) / sum(t[k][1] for k in ks)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp.npz")
    np.savez_compressed(tmp, lat=lat, lon=lon, **{k: v.astype("float32") for k, v in res.items()})
    tmp.replace(out)
    print("saved", out, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", type=Path, default=SOURCE)
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    build(a.source, a.out)
