"""Data catalogue backend (/catalogue/): sources with their documentation, metadata and profiles.

  /api/catalogue/sources               every source: inventory numbers, description, category,
                                       profile headline
  /api/catalogue/source?name=X         one source in full: module documentation, download
                                       commands, metadata fields, exploratory profile
  /api/catalogue/series?source=X&q=&variable=&sort=&desc=1&offset=&limit=[&format=csv]
                                       the source's series: metadata joined with per-series
                                       statistics; searchable, sortable, paged, CSV export

Everything is read from files the dashboard already keeps (inventory.json, series.jsonl,
profiles/) and cached by file modification time; nothing here touches the raw tables.
"""
from __future__ import annotations

import importlib
import inspect
import json
import threading
from pathlib import Path

import pandas as pd

from .. import semantics
from ..ingest.common import DATA_DIR
from .profile import PROFILES
from .sensors import CATEGORY, GROUP_KEYS, NAME_KEYS, SITE_KEYS, VAR_KEYS

RAW = DATA_DIR / "raw"
_lock = threading.Lock()
_cache: dict[tuple, tuple[float, object]] = {}
SKIP_FIELDS = {"series_id", "source"}
SEM_COLS = ["long_name", "quantity", "setting", "outdoor", "kind", "valid_min", "valid_max"]
SERIES_COLS = ["series_id", "name", "variable", "long_name", "unit", "quantity", "setting", "outdoor", "kind",
               "valid_min", "valid_max", "group", "freq", "n", "first", "last", "completeness", "max_gap_s",
               "n_missing", "n_out", "min", "max", "mean", "std", "lat", "lon", "site"]


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def _cached(key: tuple, path: Path, fn):
    mt = _mtime(path)
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] == mt:
            return hit[1]
    val = fn()
    with _lock:
        _cache[key] = (mt, val)
    return val


# ---------------------------------------------------------------------------- metadata
def _meta_records(source: str) -> list[dict]:
    p = RAW / source / "series.jsonl"

    def load():
        out = []
        if p.exists():
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if m.get("series_id"):
                    out.append(m)
        return out
    return _cached(("meta", source), p, load)


def meta_fields(source: str, top: int = 6) -> list[dict]:
    """Every metadata field: how many series fill it, distinct values, most common values."""
    p = RAW / source / "series.jsonl"

    def compute():
        recs = _meta_records(source)
        counts: dict[str, dict] = {}
        for m in recs:
            for k, v in m.items():
                if k in SKIP_FIELDS or v in (None, ""):
                    continue
                c = counts.setdefault(k, {})
                key = json.dumps(v, ensure_ascii=False, default=str) if isinstance(v, (dict, list)) else str(v)
                c[key] = c.get(key, 0) + 1
        n = len(recs) or 1
        out = []
        for k, c in counts.items():
            filled = sum(c.values())
            common = sorted(c.items(), key=lambda kv: -kv[1])[:top]
            out.append({"field": k, "filled": filled, "fill": filled / n, "distinct": len(c),
                        "top": [[v[:120], cnt] for v, cnt in common]})
        return sorted(out, key=lambda f: (-f["fill"], f["field"]))
    return _cached(("fields", source), p, compute)


def _series_frame(source: str) -> pd.DataFrame:
    """Metadata of every series joined with its profile statistics (if built)."""
    meta_p, prof_p = RAW / source / "series.jsonl", PROFILES / source / "series.parquet"

    def build():
        rows = []
        for m in _meta_records(source):
            sid = m["series_id"]
            key = next((str(m[k]) for k in SITE_KEYS if m.get(k) not in (None, "")), None) or "SI"
            sem = semantics.lookup(source, m)
            rows.append({
                **{k: sem[k] for k in SEM_COLS},
                "series_id": sid,
                "name": next((str(m[k]) for k in NAME_KEYS if m.get(k)), None),
                "variable": next((str(m[k]) for k in VAR_KEYS if m.get(k) not in (None, "")), None),
                "unit": sem["unit"] or None, "freq_meta": m.get("freq"),
                "group": next((str(m[k]) for k in GROUP_KEYS if m.get(k)), None),
                "lat": pd.to_numeric(m.get("lat"), errors="coerce"),
                "lon": pd.to_numeric(m.get("lon"), errors="coerce"),
                "site": f"{source}:{key}",
            })
        meta = pd.DataFrame(rows, columns=["series_id", "name", "variable", "unit", "freq_meta", "group",
                                           "lat", "lon", "site", *SEM_COLS])
        if prof_p.exists():
            prof = pd.read_parquet(prof_p)
            prof = prof.rename(columns={"variable": "variable_p", "unit": "unit_p"})
            df = meta.merge(prof, on="series_id", how="outer")
            df["variable"] = df["variable"].fillna(df["variable_p"])
            df["unit"] = df["unit"].fillna(df["unit_p"])
            df["first"] = pd.to_datetime(df["tmin"], unit="us", utc=True)
            df["last"] = pd.to_datetime(df["tmax"], unit="us", utc=True)
            df = df.drop(columns=["variable_p", "unit_p", "tmin", "tmax"])
        else:
            df = meta
            for c in ("freq", "n", "first", "last", "completeness", "max_gap_s", "n_missing", "n_out", "min", "max",
                      "mean", "std"):
                df[c] = None
        df["freq"] = df["freq"].fillna(df["freq_meta"]) if "freq_meta" in df else df["freq"]
        df["site"] = df["site"].fillna(source + ":SI")
        df["search"] = (df["series_id"].astype(str) + " " + df["name"].fillna("").astype(str) + " "
                        + df["variable"].fillna("").astype(str) + " " + df["long_name"].fillna("").astype(str) + " "
                        + df["quantity"].fillna("").astype(str) + " " + df["setting"].fillna("").astype(str)).str.lower()
        return df.sort_values("series_id").reset_index(drop=True)
    # keyed on the profile's mtime and validated against series.jsonl's: either change rebuilds
    return _cached(("series", source, _mtime(prof_p)), meta_p if meta_p.exists() else prof_p, build)


def series(source: str, q: str = "", variable: str = "", sort: str = "series_id", desc: bool = False,
           offset: int = 0, limit: int = 50) -> dict:
    df = _series_frame(source)
    if q:
        for word in q.lower().split():
            df = df[df["search"].str.contains(word, regex=False)]
    if variable:
        df = df[df["variable"] == variable]
    if sort in df.columns:
        df = df.sort_values(sort, ascending=not desc, na_position="last", kind="stable")
    total = len(df)
    page = df.iloc[offset:offset + limit]
    return {"total": total, "offset": offset, "limit": limit, "rows": _records(page)}


def series_csv(source: str, q: str = "", variable: str = "") -> bytes:
    df = series(source, q, variable, limit=10**9)["rows"]
    return pd.DataFrame(df, columns=SERIES_COLS).to_csv(index=False).encode("utf-8")


def _records(df: pd.DataFrame) -> list[dict]:
    cols = [c for c in SERIES_COLS if c in df.columns]
    out = df[cols].copy()
    for c in ("first", "last"):
        if c in out and len(out):
            out[c] = pd.to_datetime(out[c], utc=True).dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return json.loads(out.to_json(orient="records", double_precision=6))


# ---------------------------------------------------------------------------- sources
def _module_doc(module: str) -> str:
    try:
        mod = importlib.import_module(f"soca_fm.ingest.{module}")
        return inspect.cleandoc(mod.__doc__ or "")
    except Exception:
        return ""


def _commands(name: str) -> list[dict]:
    try:
        from ..ingest.bulk import PROFILES as BULK
    except Exception:
        return []
    out = []
    for prof, lanes in BULK.items():
        for lane, cmds in lanes.items():
            for c in cmds:
                if c.split()[0] == name:
                    out.append({"profile": prof, "lane": lane, "command": f"python -m soca_fm.ingest {c}"})
    return out


def _summary(source: str) -> dict | None:
    p = PROFILES / source / "summary.json"
    return _cached(("summary", source), p,
                   lambda: json.loads(p.read_text(encoding="utf-8")) if p.exists() else None)


def _semantic_summary(source: str) -> dict:
    """What kind of data a source is, from its rows in the semantic table (cheap: no series scan)."""
    exact, patterns = semantics.rows()
    rs = [r for (s, _), r in exact.items() if s == source] + [r for r in patterns if r["source"] == source]
    return {"kinds": sorted({r["kind"] for r in rs if r["kind"]}),
            "settings": sorted({r["setting"] for r in rs if r["setting"] and "{" not in r["setting"]}),
            "outdoor": sorted({r["outdoor"] for r in rs if r["outdoor"]}),
            "described": bool(rs)}


def _variables_with_semantics(source: str, prof: dict | None) -> dict | None:
    """The profile's per-variable entries joined with the semantic layer (on a copy)."""
    if not prof:
        return prof
    first_meta = {}
    for m in _meta_records(source):
        var = next((str(m[k]) for k in VAR_KEYS if m.get(k) not in (None, "")), None) or m["series_id"].rsplit(":", 1)[-1]
        first_meta.setdefault(var, m)
    out = []
    for v in prof.get("variables", []):
        sem = semantics.lookup(source, first_meta.get(v["variable"], {"series_id": f"{source}:{v['variable']}",
                                                                     "variable": v["variable"]}))
        lo, hi = sem["valid_min"], sem["valid_max"]
        out.append({**v, **{k: sem[k] for k in SEM_COLS}, "note": sem["note"],
                    "min_bad": v.get("min") is not None and lo is not None and v["min"] < lo,
                    "max_bad": v.get("max") is not None and hi is not None and v["max"] > hi})
    return {**prof, "variables": out}


def sources(inventory_snapshot: dict | None) -> dict:
    from .collect import source_info
    info = _cached(("info",), RAW, source_info)   # module list changes only with a restart anyway
    inv = {s["source"]: s for s in (inventory_snapshot or {}).get("sources", [])}
    out = []
    for name in sorted(set(inv) | {n for n in info if (RAW / n).is_dir()}):
        i, s = info.get(name, {}), inv.get(name, {})
        prof = _summary(name)
        out.append({
            "source": name, "description": i.get("description", ""), "domain": i.get("domain") or s.get("domain", ""),
            "auth": i.get("auth", ""), "module": i.get("module"),
            "category": CATEGORY.get(name, "National & statistics"),
            "rows": s.get("rows"), "series": s.get("series"), "size_bytes": s.get("size_bytes"),
            "files": s.get("files"), "first": s.get("first"), "last": s.get("last"),
            "last_write": s.get("last_write"), "semantic": _semantic_summary(name),
            "profile": None if not prof else {
                "built": prof["built"], "median_completeness": prof["median_completeness"],
                "freq": prof["freq_counts"][0][0] if prof["freq_counts"] else None,
                "n_variables": prof["n_variables"], "missing_rows": prof["missing_rows"], "rows": prof["rows"],
                "out_of_range_rows": prof.get("out_of_range_rows")},
        })
    totals = (inventory_snapshot or {}).get("totals", {})
    return {"sources": out, "totals": totals, "scanned": (inventory_snapshot or {}).get("generated")}


def source(name: str, inventory_snapshot: dict | None) -> dict | None:
    allsrc = sources(inventory_snapshot)["sources"]
    base = next((s for s in allsrc if s["source"] == name), None)
    if base is None:
        return None
    return {**base, "doc": _module_doc(base["module"]) if base.get("module") else "",
            "commands": _commands(name), "path": f"data/raw/{name}/",
            "fields": meta_fields(name), "profile": _variables_with_semantics(name, _summary(name)),
            "n_meta": len(_meta_records(name))}
