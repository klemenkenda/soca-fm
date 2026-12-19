"""Semantic layer: one flat table (semantics.csv) describing what each variable is.

Columns:  source, variable, long_name, quantity, unit, setting, outdoor, kind,
          valid_min, valid_max, note
  * a row matches series of ``source`` whose variable equals ``variable``; ``*`` in either
    is a wildcard pattern (exact rows win, then patterns in file order; ``*,*`` catches all);
  * ``long_name`` and ``setting`` may use {placeholders} filled from the series metadata
    ({variable}, {description}, {kind}, {table_title}, {dataset_title}, {dims}, …);
  * ``unit`` is the unit the values are STORED in (it overrides a missing or wrong unit in the
    metadata); ``valid_min``/``valid_max`` are the physically plausible range for Slovenia in
    that unit — values outside are treated as errors (missing-value codes, typos, glitches);
  * ``outdoor``: yes / no / empty (not a physical sensor: grid, market, statistics, calendar);
  * ``kind``: measured, model, forecast, satellite, derived, statistic, metadata.

The variable of a series is the first of variable/pollutant/param/band/statistic in its
metadata, else the last part of its series_id — the same rule the sensor explorer uses.

    python -m soca_fm.semantics            coverage + values outside the plausible ranges
    python -m soca_fm.semantics --export   write data/semantic/series_semantics.parquet
                                           (one row per series: series_id + semantic columns)
                                           and thresholds.parquet (see thresholds.py)
"""
from __future__ import annotations

import csv
import fnmatch
import functools
import json
from pathlib import Path

TABLE = Path(__file__).with_name("semantics.csv")
VAR_KEYS = ("variable", "pollutant", "param", "band", "statistic")
FIELDS = ("long_name", "quantity", "unit", "setting", "outdoor", "kind", "valid_min", "valid_max", "note")


def variable_of(meta: dict) -> str:
    return next((str(meta[k]) for k in VAR_KEYS if meta.get(k)), None) or str(meta.get("series_id", "")).rsplit(":", 1)[-1]


@functools.lru_cache(maxsize=1)
def _rows(mtime: float = 0.0):
    exact, patterns = {}, []
    with TABLE.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            r = {k: (v or "").strip() for k, v in r.items()}
            for k in ("valid_min", "valid_max"):
                r[k] = float(r[k]) if r[k] else None
            if "*" in r["source"] or "*" in r["variable"]:
                patterns.append(r)
            else:
                exact[(r["source"], r["variable"])] = r
    return exact, patterns


def rows():
    return _rows(TABLE.stat().st_mtime)   # edits to the CSV apply without a restart


class _Fill(dict):
    def __missing__(self, k):
        return ""


def _fill(text: str, meta: dict, variable: str) -> str:
    if "{" not in text:
        return text
    m = _Fill({k: v for k, v in meta.items() if isinstance(v, (str, int, float))})
    m["variable"] = variable
    dims = meta.get("dims")
    m["dims"] = " · ".join(str(v) for k, v in dims.items() if k not in ("freq", "geo")) if isinstance(dims, dict) else ""
    try:
        out = text.format_map(m)
    except (ValueError, IndexError):
        return text
    return " ".join(out.replace("()", "").replace(": ·", ":").split()).strip(" :·")


def lookup(source: str, meta: dict) -> dict:
    """Semantic fields for one series (from its source and metadata)."""
    var = variable_of(meta)
    exact, patterns = rows()
    r = exact.get((source, var))
    if r is None:
        r = next((p for p in patterns if fnmatch.fnmatchcase(source, p["source"])
                  and fnmatch.fnmatchcase(var, p["variable"])), None)
    out = {"variable": var, "matched": bool(r) and not (r["source"] == "*" and r["variable"] == "*")}
    r = r or {}
    for k in FIELDS:
        v = r.get(k)
        out[k] = _fill(v, meta, var) if isinstance(v, str) else v
    out["long_name"] = out["long_name"] or meta.get("description") or var
    out["unit"] = out["unit"] or str(meta.get("unit") or "")
    return out


def check(value, sem: dict) -> bool:
    """True if value is inside the plausible range (or no range is defined)."""
    if value is None or value != value:
        return True
    lo, hi = sem.get("valid_min"), sem.get("valid_max")
    return not ((lo is not None and value < lo) or (hi is not None and value > hi))


# ---------------------------------------------------------------------------- CLI
def _all_series(raw: Path):
    for f in sorted(raw.glob("*/series.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                yield f.parent.name, json.loads(line)


def main(argv=None):
    import argparse
    import collections
    from .ingest.common import DATA_DIR
    ap = argparse.ArgumentParser(description="Semantic layer: coverage, plausibility check, export")
    ap.add_argument("--export", action="store_true", help="write data/semantic/series_semantics.parquet")
    ap.add_argument("--no-values", action="store_true", help="skip the value check (metadata only)")
    a = ap.parse_args(argv)
    raw = DATA_DIR / "raw"
    sem_of, cover = {}, collections.Counter()
    for src, m in _all_series(raw):
        s = lookup(src, m)
        sem_of[m["series_id"]] = (src, s)
        cover[(src, s["matched"])] += 1
    print(f"{len(sem_of):,} series")
    for src in sorted({k[0] for k in cover}):
        y, n = cover[(src, True)], cover[(src, False)]
        print(f"  {src:18s} {y:7,d} described" + (f", {n:,} without a semantic row" if n else ""))
    if a.export:
        import pandas as pd
        out = DATA_DIR / "semantic" / "series_semantics.parquet"
        out.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame([{"series_id": sid, "source": src, **s} for sid, (src, s) in sem_of.items()]).to_parquet(out, index=False)
        print("wrote", out)
        from . import thresholds
        out = out.with_name("thresholds.parquet")   # one row per series and threshold
        pd.DataFrame([{"series_id": m["series_id"], "source": src, **t} for src, m in _all_series(raw)
                      for t in thresholds.lookup(src, variable_of(m), m)]).to_parquet(out, index=False)
        print("wrote", out)
    if a.no_values:
        return
    # values outside the plausible range, per (source, variable), over the series store
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    ranged = {sid: v for sid, v in sem_of.items() if v[1]["valid_min"] is not None or v[1]["valid_max"] is not None}
    rng = {}
    for src, s in ranged.values():
        rng[(src, s["variable"])] = (s["valid_min"], s["valid_max"], s["unit"])
    sid_list = list(ranged)
    lo_arr = pa.array([ranged[s][1]["valid_min"] for s in sid_list], pa.float64())
    hi_arr = pa.array([ranged[s][1]["valid_max"] for s in sid_list], pa.float64())
    bad, total = collections.Counter(), collections.Counter()
    for cur in sorted((DATA_DIR / "dashboard" / "series_store").glob("*/current.json")):
        ver = cur.parent / json.loads(cur.read_text())["version"]
        for part in sorted(ver.glob("part-*.parquet")):
            t = pq.read_table(part, columns=["series_id", "value"])
            idx = pc.index_in(t.column("series_id"), value_set=pa.array(sid_list))
            v = pc.cast(t.column("value"), pa.float64())
            out = pc.or_(pc.fill_null(pc.less(v, lo_arr.take(idx)), False),
                         pc.fill_null(pc.greater(v, hi_arr.take(idx)), False))
            g = pa.table({"s": t.column("series_id"), "o": pc.cast(out, pa.int64()), "r": pc.cast(pc.is_valid(idx), pa.int64())}) \
                .group_by("s").aggregate([("o", "sum"), ("r", "sum")])
            for sid, o, r in zip(*(g.column(c).to_pylist() for c in ("s", "o_sum", "r_sum"))):
                if r:
                    k = (ranged[sid][0], ranged[sid][1]["variable"])
                    total[k] += r
                    bad[k] += o
        print("checked", cur.parent.name, flush=True)
    bad = +bad
    print("\nvalues outside the plausible range (series store):")
    for (src, var), n in bad.most_common():
        lo, hi, unit = rng[(src, var)]
        print(f"  {src:16s} {var:38s} {n:>10,d} of {total[(src, var)]:>13,d}   range {lo} … {hi} {unit}")
    if not bad:
        print("  none")

if __name__ == "__main__":
    main()
