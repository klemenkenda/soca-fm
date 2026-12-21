"""Climate averages for the map, from the daily 500 m grids of SLOCLIM v2 (1950 to 2024).

    python -m soca_fm.fields.climate [--source DIR] [--out FILE]

Reads the 16 GB of daily grids that the connector ``published`` keeps, once: the result (yearly
precipitation and mean temperature of three periods, the usual temperature of each month) does not
change. It is kept on cells of 1 km, which is what a map of the country needs.
"""

from __future__ import annotations

import argparse
import logging
import warnings
from pathlib import Path
from typing import Any

import numpy as np

from soca_fm.config import get_settings

from . import Array, climate_file

log = logging.getLogger("soca_fm.fields.climate")
PERIODS = {"1961_1990": (1961, 1990), "1991_2020": (1991, 2020), "2015_2024": (2015, 2024)}
Months = dict[int, tuple[Array, int]]  # year * 100 + month -> (sum of the days, their number)


def accumulate(path: Path, var: str) -> tuple[Array, Array, Months]:
    """Latitudes, longitudes and the sums per month of one daily file."""
    import h5py

    out: Months = {}
    with h5py.File(path) as h:
        d = h[var]
        month = (np.datetime64("1970-01-01") + h["time"][:].astype("timedelta64[D]")).astype("datetime64[M]")
        number = month.astype(int)
        step = (d.chunks or (1000,))[0]
        for i in range(0, d.shape[0], step):  # whole chunks: each is unpacked once
            block = d[i : i + step].astype("float32")
            block[block <= -9000] = np.nan
            for m in np.unique(number[i : i + step]):
                b = block[number[i : i + step] == m]
                s, n = out.get(int(m), (np.zeros(b.shape[1:]), 0))
                out[int(m)] = (s + b.sum(axis=0, dtype="float64"), n + len(b))
        return h["latitude"][:], h["longitude"][:], {(1970 + m // 12) * 100 + m % 12 + 1: v for m, v in out.items()}


def coarser(v: Array, by: int = 2) -> Array:
    """Means of ``by`` x ``by`` cells; a cell with any value has one."""
    ny, nx = v.shape[0] // by * by, v.shape[1] // by * by
    blocks = v[:ny, :nx].reshape(ny // by, by, nx // by, by)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # a cell without a value stays without
        out: Array = np.nanmean(blocks, axis=(1, 3)).astype("float32")
    return out


def averages(pcp: Months, tmax: Months, tmin: Months) -> dict[str, Array]:
    """Precipitation in mm a year; temperature as the mean of the daily highest and lowest."""

    def mean_t(months: list[int]) -> Array:
        total: Array = np.sum([(tmax[k][0] + tmin[k][0]) / 2 for k in months], axis=0)
        out: Array = total / sum(tmax[k][1] for k in months)
        return out

    res: dict[str, Array] = {}
    for name, (a, b) in PERIODS.items():
        res[f"pcp_{name}"] = np.sum([v for k, (v, _) in pcp.items() if a <= k // 100 <= b], axis=0) / (b - a + 1)
        res[f"t_{name}"] = mean_t([k for k in tmax if a <= k // 100 <= b])
    for m in range(1, 13):
        res[f"t_month_{m}"] = mean_t([k for k in tmax if 1991 <= k // 100 <= 2020 and k % 100 == m])
    return res


def build(source: Path, out: Path) -> None:
    lat, lon, pcp = accumulate(source / "sloclim_v2_pcp.nc", "pcp")
    log.info("precipitation read")
    _, _, tmax = accumulate(source / "sloclim_v2_tmax.nc", "tmax")
    log.info("highest temperatures read")
    _, _, tmin = accumulate(source / "sloclim_v2_tmin.nc", "tmin")
    res = {k: coarser(v) for k, v in averages(pcp, tmax, tmin).items()}
    if lat[0] < lat[-1]:  # north first
        lat, res = lat[::-1], {k: v[::-1] for k, v in res.items()}
    ny, nx = next(iter(res.values())).shape
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp.npz")
    centres = lat[: ny * 2].reshape(ny, 2).mean(1), lon[: nx * 2].reshape(nx, 2).mean(1)
    arrays: dict[str, Any] = {"lat": centres[0], "lon": centres[1], **res}
    np.savez_compressed(tmp, **arrays)
    tmp.replace(out)
    log.info("%s: %d x %d cells", out.name, ny, nx)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sloclim = get_settings().data_dir / "raw" / "published" / "files" / "sloclim_v2"
    ap.add_argument("--source", type=Path, default=sloclim)
    ap.add_argument("--out", type=Path, default=climate_file())
    a = ap.parse_args()
    build(a.source, a.out)
