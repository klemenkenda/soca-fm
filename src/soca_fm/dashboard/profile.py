"""Profiles: exploratory statistics of every source, for the data catalogue (/catalogue/).

Reads the series store build of a source (sorted by series_id, timestamp; see
series_store.py), one part file at a time, and writes

    data/dashboard/profiles/<source>/summary.json    source-level analysis (small)
    data/dashboard/profiles/<source>/series.parquet  one row of statistics per series

Per series: n, missing values, first/last time, typical step (median spacing) and
the frequency it implies, completeness (= distinct timestamps / expected at that
step), longest gap, duplicate timestamps, zeros, min/max/mean/std.

Per source: rows per month, active series per month, frequency mix, distributions of
completeness / series length / start year, per-variable value distribution
(quantiles and histogram from a sample of up to ~200k values) and lists of the
series that most need a look (lowest completeness, longest gaps, constant).

A profile is rebuilt when its source's store version changes. The dashboard starts
``python -m soca_fm.dashboard.profile`` in the background (low priority); it can also
be run by hand: ``--sources a,b`` / ``--force``.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from ..ingest.common import DATA_DIR
from . import series_store

PROFILES = DATA_DIR / "dashboard" / "profiles"
LOCK = PROFILES / ".building"
RAW = DATA_DIR / "raw"
VAR_KEYS = ("variable", "pollutant", "param", "band", "statistic")
SAMPLE_PER_VAR = 200_000
MAX_VARS = 60
log = logging.getLogger(__name__)

# typical step (s) -> label; a series' median spacing is matched within 10 %
FREQS = [(60, "1 min"), (300, "5 min"), (600, "10 min"), (900, "15 min"), (1800, "30 min"),
         (3600, "hourly"), (3 * 3600, "3-hourly"), (6 * 3600, "6-hourly"), (12 * 3600, "12-hourly"),
         (86400, "daily"), (5 * 86400, "5-daily"), (7 * 86400, "weekly"), (8 * 86400, "8-daily"),
         (16 * 86400, "16-daily"), (30.44 * 86400, "monthly"), (91.3 * 86400, "quarterly"),
         (365.25 * 86400, "yearly")]


def freq_label(step_s: float) -> str:
    if not step_s or step_s != step_s:
        return "single"
    for s, name in FREQS:
        tol = 0.12 if s >= 28 * 86400 else 0.1
        if abs(step_s - s) <= tol * s:
            return name
    return "irregular"


def _var_meta(source: str, ranges: dict | None = None) -> dict[str, tuple[str, str]]:
    """series_id -> (variable, unit) from raw/<source>/series.jsonl; fills ranges with
    series_id -> (valid_min, valid_max) from the semantic layer."""
    from .. import semantics
    out = {}
    p = RAW / source / "series.jsonl"
    if not p.exists():
        return out
    table = semantics.rows()
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        sid = m.get("series_id")
        if not sid:
            continue
        var = next((str(m[k]) for k in VAR_KEYS if m.get(k) not in (None, "")), None) or sid.rsplit(":", 1)[-1]
        sem = semantics.lookup(source, m, table)
        out[sid] = (var, sem["unit"])   # the unit the values are stored in (semantic layer)
        if ranges is not None and (sem["valid_min"] is not None or sem["valid_max"] is not None):
            ranges[sid] = (sem["valid_min"], sem["valid_max"])
    return out


def _segment_stats(idx, names, ts, val):
    """Per-series statistics of one sorted part. ts: int64 µs, val: float64 (NaN = missing)."""
    n_all = len(idx)
    starts = np.concatenate([[0], np.flatnonzero(np.diff(idx)) + 1])
    ends = np.concatenate([starts[1:], [n_all]])
    n = ends - starts
    valid = ~np.isnan(val)
    v0 = np.where(valid, val, 0.0)
    n_valid = np.add.reduceat(valid.astype(np.int64), starts)
    s1 = np.add.reduceat(v0, starts)
    s2 = np.add.reduceat(v0 * v0, starts)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = s1 / n_valid
        std = np.sqrt(np.maximum(s2 / n_valid - mean * mean, 0.0))
        vmin = np.fmin.reduceat(val, starts)
        vmax = np.fmax.reduceat(val, starts)
    zeros = np.add.reduceat((val == 0).astype(np.int64), starts)
    # spacing inside each series (the last row of a series has no successor)
    dd = np.zeros(n_all, dtype=np.int64)
    if n_all > 1:
        dd[:-1] = np.diff(ts)
    dd[ends - 1] = 0
    dup = dd == 0
    dup[ends - 1] = False
    dups = np.add.reduceat(dup.astype(np.int64), starts)
    max_gap = np.maximum.reduceat(dd, starts)
    step = np.full(len(starts), np.nan)
    for i, (s, e) in enumerate(zip(starts.tolist(), ends.tolist())):
        if e - s > 1:
            d = dd[s:e - 1]
            d = d[d > 0]
            if len(d):
                step[i] = float(np.median(d))
    tmin, tmax = ts[starts], ts[ends - 1]
    with np.errstate(invalid="ignore", divide="ignore"):
        expected = np.floor((tmax - tmin) / step) + 1
        completeness = np.where(np.isnan(step), 1.0, np.minimum(1.0, (n - dups) / expected))
    return {
        "series_id": [names[idx[s]] for s in starts.tolist()],
        "n": n, "n_missing": n - n_valid, "tmin": tmin, "tmax": tmax, "step_s": step / 1e6,
        "completeness": completeness, "max_gap_s": max_gap / 1e6, "dups": dups, "zeros": zeros,
        "min": vmin, "max": vmax, "mean": mean, "std": std,
    }, starts, ends


def _hist(values: np.ndarray, bins: int = 40) -> dict:
    lo, hi = np.percentile(values, [1, 99])
    if hi <= lo:
        lo, hi = float(values.min()), float(values.max())
    if hi <= lo:
        return {"edges": [float(lo), float(lo)], "counts": [int(len(values))], "under": 0, "over": 0}
    counts, edges = np.histogram(values, bins=bins, range=(lo, hi))
    return {"edges": [float(e) for e in edges], "counts": counts.tolist(),
            "under": int((values < lo).sum()), "over": int((values > hi).sum())}


def build(source: str, store: series_store.Store | None = None) -> dict | None:
    import pandas as pd
    import pyarrow.parquet as pq
    store = store or series_store.Store()
    man = store.manifest(source)
    if not man:
        log.info("%s: no series store build yet, skipped", source)
        return None
    t0 = time.time()
    vdir = series_store.STORE / source / man["version"]
    vranges: dict[str, tuple] = {}
    vmeta = _var_meta(source, vranges)
    rng = np.random.default_rng(0)
    frames, months = [], Counter()
    samples: dict[tuple, list] = defaultdict(list)
    var_rows: Counter = Counter()
    nan_rows = 0
    for part in sorted(vdir.glob("part-*.parquet")):
        t = pq.read_table(part, columns=["series_id", "timestamp", "value"])
        if not t.num_rows:
            continue
        enc = t.column("series_id").combine_chunks().dictionary_encode()
        idx = enc.indices.to_numpy(zero_copy_only=False)
        names = enc.dictionary.to_pylist()
        ts = t.column("timestamp").combine_chunks().cast("int64").to_numpy(zero_copy_only=False)
        val = t.column("value").combine_chunks().to_numpy(zero_copy_only=False).astype(np.float64)
        del t
        stats, starts, ends = _segment_stats(idx, names, ts, val)
        # semantic layer: readings outside the physically plausible range, per series
        lo = np.array([(vranges.get(s, (None, None))[0]) for s in names], dtype=np.float64)
        hi = np.array([(vranges.get(s, (None, None))[1]) for s in names], dtype=np.float64)
        lo, hi = np.nan_to_num(lo, nan=-np.inf), np.nan_to_num(hi, nan=np.inf)
        out = (val < lo[idx]) | (val > hi[idx])   # NaN compares False
        stats["n_out"] = np.add.reduceat(out.astype(np.int64), starts)
        del out
        frames.append(pd.DataFrame(stats))
        nan_rows += int(np.isnan(val).sum())
        mo = ts.astype("datetime64[us]").astype("datetime64[M]").astype(np.int64)
        u, c = np.unique(mo, return_counts=True)
        months.update(dict(zip(u.tolist(), c.tolist())))
        # value sample per (variable, unit): proportional, capped per part
        by_var: dict[tuple, list] = defaultdict(list)
        for k, sid in enumerate(stats["series_id"]):
            by_var[vmeta.get(sid, (sid.rsplit(":", 1)[-1], ""))].append(k)
        for key, ks in by_var.items():
            ks = np.asarray(ks)
            lens = ends[ks] - starts[ks]
            total = int(lens.sum())
            var_rows[key] += total
            take = min(total, SAMPLE_PER_VAR // 4)
            if take < total:   # uniform sample of the variable's rows without listing them all
                cum = np.cumsum(lens)
                r = rng.integers(0, total, take)
                j = np.searchsorted(cum, r, side="right")
                pos = starts[ks][j] + (r - (cum[j] - lens[j]))
            else:
                pos = np.concatenate([np.arange(starts[k], ends[k]) for k in ks])
            v = val[pos]
            samples[key].append(v[~np.isnan(v)])
        del idx, ts, val, mo
    if not frames:
        return None
    df = pd.concat(frames, ignore_index=True)
    df["freq"] = [freq_label(s) for s in df["step_s"].to_numpy()]
    df["variable"] = [vmeta.get(s, (s.rsplit(":", 1)[-1], ""))[0] for s in df["series_id"]]
    df["unit"] = [vmeta.get(s, ("", ""))[1] for s in df["series_id"]]

    # ---- source-level summary
    def month_str(m: int) -> str:
        return str(np.datetime64(m, "M"))

    rows_per_month = sorted(months.items())
    # active series per month: +1 at the first month, -1 after the last
    first_m = df["tmin"].to_numpy().astype("datetime64[us]").astype("datetime64[M]").astype(np.int64)
    last_m = df["tmax"].to_numpy().astype("datetime64[us]").astype("datetime64[M]").astype(np.int64)
    m0, m1 = int(first_m.min()), int(last_m.max())
    delta = np.zeros(m1 - m0 + 2, dtype=np.int64)
    np.add.at(delta, first_m - m0, 1)
    np.add.at(delta, last_m - m0 + 1, -1)
    active = np.cumsum(delta)[:-1]

    comp = df["completeness"].to_numpy()
    comp_counts, comp_edges = np.histogram(np.clip(comp, 0, 1), bins=10, range=(0, 1))
    n_arr = df["n"].to_numpy()
    len_edges = [1, 10, 100, 1_000, 10_000, 100_000, 1_000_000, 10_000_000, 1e12]
    len_counts, _ = np.histogram(n_arr, bins=len_edges)
    start_years = Counter(df["tmin"].to_numpy().astype("datetime64[us]").astype("datetime64[Y]").astype(int) + 1970)

    variables = []
    for key, rows in var_rows.most_common(MAX_VARS):
        v = np.concatenate(samples[key]) if samples[key] else np.array([])
        sub = df[(df["variable"] == key[0]) & (df["unit"] == key[1])]
        ent = {"variable": key[0], "unit": key[1], "series": int(len(sub)), "rows": int(rows),
               "min": float(np.nanmin(sub["min"])) if sub["min"].notna().any() else None,
               "max": float(np.nanmax(sub["max"])) if sub["max"].notna().any() else None,
               "missing": int(sub["n_missing"].sum()), "n_out": int(sub["n_out"].sum()), "sample": int(len(v))}
        if len(v):
            q = np.percentile(v, [1, 5, 25, 50, 75, 95, 99])
            ent.update({"mean": float(v.mean()), "q": dict(zip(["p1", "p5", "p25", "p50", "p75", "p95", "p99"],
                                                                [float(x) for x in q])),
                        "hist": _hist(v)})
        variables.append(ent)

    def pick(frame, cols=("series_id", "n", "completeness", "max_gap_s", "step_s", "freq", "variable")):
        out = frame[list(cols)].copy()
        return json.loads(out.to_json(orient="records"))

    long_enough = df[df["n"] >= 10]
    gap_ratio = (long_enough["max_gap_s"] / long_enough["step_s"]).replace([np.inf], np.nan)
    summary = {
        "source": source, "store_version": man["version"], "built": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "seconds": None, "rows": int(n_arr.sum()), "series": int(len(df)),
        "first": str(np.datetime64(int(df["tmin"].min()), "us"))[:19],
        "last": str(np.datetime64(int(df["tmax"].max()), "us"))[:19],
        "missing_rows": nan_rows, "duplicate_timestamps": int(df["dups"].sum()),
        "out_of_range_rows": int(df["n_out"].sum()), "out_of_range_series": int((df["n_out"] > 0).sum()),
        "constant_series": int(((df["std"] == 0) & (df["n"] > 1)).sum()),
        "median_completeness": float(np.median(comp)),
        "freq_counts": Counter(df["freq"]).most_common(),
        "rows_per_month": [[month_str(m), int(c)] for m, c in rows_per_month],
        "active_per_month": [[month_str(m0 + i), int(a)] for i, a in enumerate(active.tolist())],
        "completeness_hist": {"edges": [float(e) for e in comp_edges], "counts": comp_counts.tolist()},
        "length_hist": {"edges": len_edges[:-1] + [None], "counts": len_counts.tolist()},
        "start_years": sorted((int(y), int(c)) for y, c in start_years.items()),
        "variables": variables, "n_variables": len(var_rows),
        "lowest_completeness": pick(long_enough.nsmallest(15, "completeness")),
        "longest_gaps": pick(long_enough.assign(gap_ratio=gap_ratio).nlargest(15, "max_gap_s")),
        "constant": pick(df[(df["std"] == 0) & (df["n"] > 1)].head(15)),
        "most_out_of_range": pick(df[df["n_out"] > 0].nlargest(15, "n_out"),
                                  ("series_id", "n", "n_out", "min", "max", "variable", "unit")),
    }
    out = PROFILES / source
    out.mkdir(parents=True, exist_ok=True)
    tmp = out / "series.parquet.tmp"
    df.to_parquet(tmp, index=False)
    os.replace(tmp, out / "series.parquet")
    summary["seconds"] = round(time.time() - t0, 1)
    tmp = out / "summary.json.tmp"
    tmp.write_text(json.dumps(summary, default=str), encoding="utf-8")
    os.replace(tmp, out / "summary.json")
    log.info("%s: profile of %d series, %s rows in %.0f s", source, len(df), f"{summary['rows']:,}", summary["seconds"])
    return summary


def profile_version(source: str) -> str | None:
    try:
        return json.loads((PROFILES / source / "summary.json").read_text(encoding="utf-8"))["store_version"]
    except Exception:
        return None


def needs_build(source: str, store: series_store.Store | None = None) -> bool:
    store = store or series_store.Store()
    man = store.manifest(source)
    return bool(man) and profile_version(source) != man["version"]


def building(max_age_s: float = 2700) -> bool:
    try:
        return time.time() - LOCK.stat().st_mtime < max_age_s
    except OSError:
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sources", default="all")
    ap.add_argument("--force", action="store_true", help="rebuild even if the store version is unchanged")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    srcs = series_store.sources() if a.sources == "all" else a.sources.split(",")
    store = series_store.Store()
    PROFILES.mkdir(parents=True, exist_ok=True)
    try:
        for s in srcs:
            LOCK.write_text(f"{os.getpid()} {s}")
            if not a.force and not needs_build(s, store):
                continue
            try:
                build(s, store)
            except Exception:
                log.exception("%s: profile failed", s)
    finally:
        LOCK.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
