"""Inventory of downloaded data → docs/INVENTORY.md (+ data/inventory.json).

Per source: files, disk size, number of series, rows, time span; plus a
per-series table (series_id, n, first, last, median step) in
data/inventory_series.parquet for the data card (PROPOSAL Phase 1).
"""
from __future__ import annotations

import json
import logging

import pandas as pd

from .common import DATA_DIR, HAS_PARQUET, PROJECT_ROOT, RAW_DIR

NAME = "inventory"
DOMAIN = "meta"
DESCRIPTION = "Summarise downloaded data (series, rows, time span, size) into docs/INVENTORY.md"
AUTH = None
log = logging.getLogger(__name__)


def _read(path):
    cols = ["series_id", "timestamp"]
    return pd.read_parquet(path, columns=cols) if path.suffix == ".parquet" else pd.read_csv(path, usecols=cols)


def _human(n: float) -> str:
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.0f} {u}"
        n /= 1024
    return f"{n:.0f} PB"


def add_arguments(p):
    p.add_argument("--no-series", action="store_true", help="skip per-series statistics")


def run(args):
    rows, per_series = [], []
    for sdir in sorted(p for p in RAW_DIR.glob("*") if p.is_dir()):
        tables = list(sdir.glob("*.parquet")) + list(sdir.glob("*.csv.gz"))
        all_files = [f for f in sdir.rglob("*") if f.is_file()]
        size = sum(f.stat().st_size for f in all_files)
        n_rows, tmin, tmax, sids = 0, None, None, {}
        for t in tables:
            try:
                d = _read(t)
            except Exception as e:  # corrupt / partial
                log.warning("%s: %s", t, e)
                continue
            n_rows += len(d)
            ts = pd.to_datetime(d["timestamp"], utc=True)
            if len(ts):
                tmin = min(tmin, ts.min()) if tmin is not None else ts.min()
                tmax = max(tmax, ts.max()) if tmax is not None else ts.max()
            if not args.no_series:
                g = d.assign(timestamp=ts).groupby("series_id")["timestamp"].agg(["count", "min", "max"])
                for sid, r in g.iterrows():
                    a = sids.get(sid)
                    sids[sid] = (r["count"] + (a[0] if a else 0), min(r["min"], a[1]) if a else r["min"],
                                 max(r["max"], a[2]) if a else r["max"])
            else:
                for sid in d["series_id"].unique():
                    sids[sid] = None
        rows.append({"source": sdir.name, "tables": len(tables), "raw_files": len(all_files) - len(tables),
                     "size": size, "series": len(sids), "rows": n_rows,
                     "first": str(tmin)[:10] if tmin is not None else "", "last": str(tmax)[:10] if tmax is not None else ""})
        per_series += [{"source": sdir.name, "series_id": k, "n": v[0], "first": v[1], "last": v[2]}
                       for k, v in sids.items() if v]
    inv = pd.DataFrame(rows)
    (DATA_DIR / "inventory.json").write_text(json.dumps(rows, indent=1, default=str), encoding="utf-8")
    if per_series and HAS_PARQUET:
        pd.DataFrame(per_series).to_parquet(DATA_DIR / "inventory_series.parquet", index=False)
    lines = ["# SOČA-FM data inventory", "",
             f"*Generated {pd.Timestamp.now():%Y-%m-%d %H:%M} by `python -m soca_fm.ingest inventory` "
             f"from `{DATA_DIR}`.*", "",
             "| source | series | rows | first | last | tables | raw files | size |",
             "|---|---:|---:|---|---|---:|---:|---:|"]
    for r in rows:
        lines.append(f"| {r['source']} | {r['series']:,} | {r['rows']:,} | {r['first']} | {r['last']} | "
                     f"{r['tables']:,} | {r['raw_files']:,} | {_human(r['size'])} |")
    if rows:
        lines.append(f"| **total** | **{inv['series'].sum():,}** | **{inv['rows'].sum():,}** | | | "
                     f"{inv['tables'].sum():,} | {inv['raw_files'].sum():,} | **{_human(inv['size'].sum())}** |")
    out = PROJECT_ROOT / "docs" / "INVENTORY.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
