"""Semantic layer: one flat table (semantics.csv) describing what each variable is.

Columns:  source, variable, long_name, quantity, quantity_code, unit, setting, outdoor, kind,
          valid_min, valid_max, note
  * a row matches series of ``source`` whose variable equals ``variable``; ``*`` in either
    is a wildcard pattern (exact rows win, then patterns in file order; ``*,*`` catches all);
  * a pattern with ``:`` is matched against dataset:variable (``outage_line:*``); an exact ``dataset:variable``
    wins over the plain variable, for a dataset with a unit of its own (``wind:windSpeed``);
  * series of one place that still share a name get what tells them apart appended, see distinguish();
  * ``long_name`` and ``setting`` may use {placeholders} filled from the series metadata
    ({variable}, {description}, {kind}, {table_title}, {dataset_title}, {dims}, …);
  * ``quantity_code`` names the row of registry/quantities.csv this variable is (plan 05):
    rows of several sources that measure the same thing share one code;
  * ``unit`` is the unit the values are STORED in (it overrides a missing or wrong unit in the
    metadata); ``valid_min``/``valid_max`` are the physically plausible range for Slovenia in
    that unit — values outside are treated as errors (missing-value codes, typos, glitches);
  * ``outdoor``: yes / no / empty (not a physical sensor: grid, market, statistics, calendar);
  * ``kind``: measured, model, forecast, satellite, derived, statistic, metadata (and ``reading``, set by the registry: D-126).

The variable of a series is the first of variable/pollutant/param/band/statistic in its
metadata, else the last part of its series_id — the same rule the sensor explorer uses.

    python -m soca_fm.semantics            coverage + values outside the plausible ranges
    python -m soca_fm.semantics --export   write data/semantic/series_semantics.parquet
                                           (one row per series: series_id + semantic columns;
                                           the thresholds are the rules': GET /api/v1/series/{id}/rules)
"""

from __future__ import annotations

import csv
import fnmatch
import functools
import json
from pathlib import Path

TABLE = Path(__file__).with_name("semantics.csv")
VAR_KEYS = ("variable", "pollutant", "param", "band", "statistic")
FIELDS = (
    "long_name",
    "quantity",
    "quantity_code",
    "unit",
    "setting",
    "outdoor",
    "kind",
    "valid_min",
    "valid_max",
    "note",
)


def variable_of(meta: dict) -> str:
    return (
        next((str(meta[k]) for k in VAR_KEYS if meta.get(k)), None) or str(meta.get("series_id", "")).rsplit(":", 1)[-1]
    )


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


_matched: dict = {}  # (source, variable, dataset:variable) -> pattern row; [None] holds the table they are for


def rows():
    return _rows(TABLE.stat().st_mtime)  # edits to the CSV apply without a restart


class _Fill(dict):
    def __missing__(self, k):
        return ""


def _fill(text: str, meta: dict, variable: str) -> str:
    if "{" not in text:
        return text
    m = _Fill({k: v for k, v in meta.items() if isinstance(v, (str, int, float))})
    m["variable"] = variable
    dims = meta.get("dims")
    m["dims"] = (
        " · ".join(str(v) for k, v in dims.items() if k not in ("freq", "geo")) if isinstance(dims, dict) else ""
    )
    try:
        out = text.format_map(m)
    except (ValueError, IndexError):
        return text
    return " ".join(out.replace("()", "").replace(": ·", ":").split()).strip(" :·")


def lookup(source: str, meta: dict, table=None) -> dict:
    """Semantic fields for one series (from its source and metadata).

    ``table``: the result of rows(), for callers that look up many series: without it the
    table's file is checked for changes on every call."""
    var = variable_of(meta)
    exact, patterns = table or rows()
    if _matched.get(None) is not patterns:
        _matched.clear()
        _matched[None] = patterns
    full = f"{meta.get('dataset')}:{var}"  # a pattern with ":" is dataset:variable (outage_line:*)
    r = exact.get((source, full)) or exact.get((source, var))
    if r is None:
        key = (source, var, full)
        if key not in _matched:
            _matched[key] = next(
                (
                    p
                    for p in patterns
                    if fnmatch.fnmatchcase(source, p["source"])
                    and fnmatch.fnmatchcase(full if ":" in p["variable"] and ":" not in var else var, p["variable"])
                ),
                None,
            )
            if len(_matched) > 500_000:
                _matched.clear()
        r = _matched[key]
    out = {"variable": var, "matched": bool(r) and not (r["source"] == "*" and r["variable"] == "*")}
    r = r or {}
    for k in FIELDS:
        v = r.get(k)
        out[k] = _fill(v, meta, var) if isinstance(v, str) else v
    out["long_name"] = out["long_name"] or meta.get("description") or var
    out["unit"] = out["unit"] or str(meta.get("unit") or "")
    return out


# ------------------------------------------------------------------ telling same-named series apart
# Metadata that tells series of one place and one long name apart, the most readable first.
TELL_APART = (
    "unit_name",
    "street",
    "transformer",
    "fuel",
    "direction",
    "nib_column",
    "relative_orbit",
    "statistic",
    "source",
    "product",
    "dataset",
    "freq",
    "variable",
    "sampling_point",
    "lane_id",
    "segment",
    "unit_eic",
)
WORDS = {
    "1D": "daily",
    "1h": "hourly",
    "1W": "weekly",
    "1M": "monthly",
    "var": "irregular intervals",
    "asc": "ascending orbit",
    "des": "descending orbit",
    "up": "upward",
    "down": "downward",
    "s1": "Sentinel-1",
    "s2": "Sentinel-2",
    "landsat": "Landsat",
    "era5land_ts": "ERA5-Land",
    "era5_ts": "ERA5",
    "95": "petrol 95",
    "dizel": "diesel",
    "KOEL": "heating oil",
    "avtoplin-lpg": "LPG",
    "rcp26": "RCP 2.6",
    "rcp45": "RCP 4.5",
    "rcp85": "RCP 8.5",
    "arso_live": "ARSO live",
    "arso_hydro": "ARSO archive",
    "arso_meteo": "ARSO archive",
    "eea_aq": "EEA",
    "Airbase": "AirBase",
    "E1a": "validated",
    "E2a": "up-to-date",
    "1d_mean": "daily mean",
    "1d_max1h": "highest hour of the day",
    "1d_max8h": "highest 8-hour mean of the day",
}


def _word(field: str, value) -> str:
    v = str(value)
    if field == "nib_column" and "(" in v:  # "CurrentE (12 m)" -> "12 m"
        return v.split("(", 1)[1].rstrip(") ")
    if field == "relative_orbit":
        return "orbit " + v.lstrip("r0")
    return WORDS.get(v) or (
        v if field in ("unit_name", "street", "direction", "sampling_point") else v.replace("_", " ")
    )


def distinguish(items) -> dict[str, str]:
    """{series_id: full name} for the series that would otherwise share a name.

    ``items``: (place, long_name, source, metadata). Series with the same place and name get
    what tells them apart appended: "River discharge · daily" / "River discharge · hourly".
    Metadata first, then the parts of the series_id that differ, so names are always unique."""
    groups: dict[tuple, list] = {}
    for place, name, source, meta in items:
        groups.setdefault((place, name), []).append((source, meta))
    out: dict[str, str] = {}
    for (_, name), members in groups.items():
        if len(members) < 2:
            continue
        labels = [() for _ in members]

        def split(values) -> bool:
            """Take these values in if they tell more series apart; True when all are distinct."""
            nonlocal labels
            new = [lab + ((v,) if v and v not in lab else ()) for lab, v in zip(labels, values)]
            if len(set(new)) > len(set(labels)):
                labels = new
            return len(set(labels)) == len(labels)

        done = any(
            split(
                [
                    _word(f, s if f == "source" else m[f]) if f == "source" or m.get(f) not in (None, "") else ""
                    for s, m in members
                ]
            )
            for f in TELL_APART
        )
        if not done:
            parts = [str(m["series_id"]).split(":") for _, m in members]
            width = max(map(len, parts))
            done = any(split([_word("", p[i]) if i < len(p) else "" for p in parts]) for i in range(width))
        if not done:
            labels = [(str(m["series_id"]),) for _, m in members]
        for (_, m), lab in zip(members, labels):
            out[m["series_id"]] = " · ".join((name, *lab))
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
        pd.DataFrame([{"series_id": sid, "source": src, **s} for sid, (src, s) in sem_of.items()]).to_parquet(
            out, index=False
        )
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
            out = pc.or_(
                pc.fill_null(pc.less(v, lo_arr.take(idx)), False), pc.fill_null(pc.greater(v, hi_arr.take(idx)), False)
            )
            g = (
                pa.table(
                    {
                        "s": t.column("series_id"),
                        "o": pc.cast(out, pa.int64()),
                        "r": pc.cast(pc.is_valid(idx), pa.int64()),
                    }
                )
                .group_by("s")
                .aggregate([("o", "sum"), ("r", "sum")])
            )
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
