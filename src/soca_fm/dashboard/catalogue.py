"""Data catalogue backend (/catalogue/): sources with their documentation, metadata and profiles.

  /api/catalogue/sources               every source: inventory numbers, description, category,
                                       profile headline
  /api/catalogue/source?name=X         one source in full: provenance (D-021), module documentation,
                                       download commands, metadata fields, exploratory profile
  /api/catalogue/series?source=X&q=&variable=&sort=&desc=1&offset=&limit=[&format=csv]
                                       the source's series: metadata joined with per-series
                                       statistics; searchable, sortable, paged, CSV export
  /api/catalogue/browse?q=&theme=&quantity=&source=&item=&offset=&limit=
                                       all sources together: the groups (theme, quantity, source,
                                       item) matching the text, for the browse graph, and the
                                       matching series, best match first

Everything is read from files the dashboard already keeps (inventory.json, series.jsonl,
profiles/) and cached by file modification time; nothing here touches the raw tables.
"""
from __future__ import annotations

import importlib
import inspect
import json
import logging
import threading
import time
from pathlib import Path

import pandas as pd

from .. import semantics
from ..ingest import provenance as prov
from ..ingest.common import DATA_DIR
from .profile import PROFILES
from .sensors import CATEGORY, GROUP_KEYS, NAME_KEYS, VAR_KEYS, site_key

RAW = DATA_DIR / "raw"
log = logging.getLogger("soca_fm.dashboard.catalogue")
_lock = threading.Lock()
_cache: dict[tuple, tuple[tuple, object]] = {}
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


def _cached(key: tuple, path: Path, fn, extra: tuple = ()):
    mt = (_mtime(path), *extra)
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
        rows, metas, table = [], [], semantics.rows()
        for m in _meta_records(source):
            sid = m["series_id"]
            sem = semantics.lookup(source, m, table)
            metas.append(m)
            rows.append({
                **{k: sem[k] for k in SEM_COLS},
                "series_id": sid,
                "name": next((str(m[k]) for k in NAME_KEYS if m.get(k)), None),
                "variable": next((str(m[k]) for k in VAR_KEYS if m.get(k) not in (None, "")), None),
                "unit": sem["unit"] or None, "freq_meta": m.get("freq"),
                "group": next((str(m[k]) for k in GROUP_KEYS if m.get(k)), None),
                "lat": pd.to_numeric(m.get("lat"), errors="coerce"),
                "lon": pd.to_numeric(m.get("lon"), errors="coerce"),
                "site": f"{source}:{site_key(source, m)}", "base_name": sem["long_name"], "title": m.get("table_title") or m.get("dataset_title"),
            })
        meta = pd.DataFrame(rows, columns=["series_id", "name", "variable", "unit", "freq_meta", "group",
                                           "lat", "lon", "site", "title", "base_name", *SEM_COLS])
        # the table shows the series' own name (or its id) beside the meaning: keep each pair unique
        names = semantics.distinguish((r["name"] or r["site"], r["long_name"], source, m) for r, m in zip(rows, metas))
        if names:
            meta["long_name"] = [names.get(s, n) for s, n in zip(meta["series_id"], meta["long_name"])]
        if prof_p.exists():
            prof = pd.read_parquet(prof_p)
            prof = prof.rename(columns={"variable": "variable_p", "unit": "unit_p"})
            df = meta.merge(prof, on="series_id", how="outer")
            df["variable"] = df["variable"].fillna(df["variable_p"])
            df["unit"] = df["unit"].fillna(df["unit_p"])
            df["first"] = pd.to_datetime(df["tmin"], unit="us", utc=True)
            df["last"] = pd.to_datetime(df["tmax"], unit="us", utc=True)
            df = df.drop(columns=["variable_p", "unit_p", "tmin", "tmax"])
            # series in the data but not in series.jsonl: describe them from their variable
            bare = df["long_name"].isna() & df["variable"].notna()
            for var in df.loc[bare, "variable"].unique():
                sem, at = semantics.lookup(source, {"variable": var}), bare & (df["variable"] == var)
                for k in (*SEM_COLS, "unit"):
                    if sem[k] not in (None, ""):
                        df.loc[at, k] = sem[k]
        else:
            df = meta
            for c in ("freq", "n", "first", "last", "completeness", "max_gap_s", "n_missing", "n_out", "min", "max",
                      "mean", "std"):
                df[c] = None
        df["freq"] = df["freq"].fillna(df["freq_meta"]) if "freq_meta" in df else df["freq"]
        df["site"] = df["site"].fillna(source + ":SI")
        df["search"] = _fold(df["series_id"].astype(str) + " " + df["name"].fillna("").astype(str) + " "
                        + df["variable"].fillna("").astype(str) + " " + df["long_name"].fillna("").astype(str) + " "
                        + df["quantity"].fillna("").astype(str) + " " + df["setting"].fillna("").astype(str))
        return df.sort_values("series_id").reset_index(drop=True)
    # a change of series.jsonl, the profile or the semantic table rebuilds
    return _cached(("series", source), meta_p, build, (_mtime(prof_p), _mtime(semantics.TABLE)))


def _fold(s: pd.Series) -> pd.Series:
    """Lower case without diacritics, so that "bezigrad" finds "Bežigrad"."""
    return s.str.normalize("NFKD").str.encode("ascii", "ignore").str.decode("ascii").str.lower()


def _words(q: str) -> list[str]:
    return _fold(pd.Series([q], dtype=object)).iloc[0].split()


# ---------------------------------------------------------------------------- browse (all sources)
THEME_OF_SETTING = {
    "surface water": "Rivers & groundwater", "ground water": "Rivers & groundwater", "sea": "Sea",
    "soil": "Land, soil & snow", "land surface": "Land, soil & snow", "snow": "Land, soil & snow",
    "road surface": "Traffic & mobility", "traffic": "Traffic & mobility", "public safety": "Public safety",
    "power grid": "Energy", "gas grid": "Energy", "building": "Energy", "market": "Prices & markets",
    "socio-economic": "Economy & society", "calendar": "Calendar", "seismic": "Earthquakes",
}
AIR_QUALITY = {"mass concentration", "column density", "pollen concentration", "aerosol index"}
DIMS = ("theme", "quantity", "source", "item")
_all: dict = {"sig": None, "df": None, "groups": None, "busy": False}
_all_lock = threading.Lock()


def _theme(setting, quantity) -> str:
    if quantity in AIR_QUALITY:
        return "Air quality"
    return THEME_OF_SETTING.get(setting) or ("Weather" if setting in ("air", "atmosphere column") else "Other")


def _browse_frame(source: str) -> pd.DataFrame:
    df = _series_frame(source)
    stat = (df["kind"] == "statistic") & df["title"].notna()   # one item per table, not per table cell
    item = df["title"].where(stat, df["variable"]).fillna("—").astype(str)
    label = df["title"].where(stat, df["base_name"].fillna(df["long_name"])).fillna(item).astype(str)
    quantity = df["quantity"].where(df["quantity"].fillna("") != "", None)
    quantity = quantity.fillna(df["kind"].map({"statistic": "official statistics"})).fillna("not described")
    theme = [_theme(s, q) for s, q in zip(df["setting"], quantity)]
    out = df.assign(source=source, theme=theme, quantity=quantity, item=source + ":" + item, item_label=label)
    out["head"] = _fold(df["name"].fillna("").astype(str) + " " + label + " " + quantity)
    out["search"] = df["search"] + " " + source + " " + _fold(pd.Series(theme, index=df.index, dtype=object)) + " " + out["head"]
    return out


def _groups(df: pd.DataFrame) -> list[dict]:
    g = df.groupby(list(DIMS), sort=False).agg(n=("series_id", "size"), label=("item_label", "first")).reset_index()
    return json.loads(g.to_json(orient="records"))


def _all_series() -> dict:
    """Every source's series in one frame. Pollers touch series.jsonl often and a rebuild takes
    seconds, so an outdated frame is served while a thread builds the next one."""
    names = sorted({p.parent.name for p in RAW.glob("*/series.jsonl")} | {p.parent.name for p in PROFILES.glob("*/series.parquet")})
    sig = (_mtime(semantics.TABLE), *((n, _mtime(RAW / n / "series.jsonl"), _mtime(PROFILES / n / "series.parquet")) for n in names))

    def build():
        t0, frames = time.time(), []
        for n in names:
            try:
                frames.append(_browse_frame(n))
            except Exception:
                log.exception("browse: %s left out", n)
        frames = [f for f in frames if len(f)]
        df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=[*SERIES_COLS, *DIMS, "item_label", "head", "search"])
        _all.update(df=df, groups=_groups(df), sig=sig)
        log.info("browse: %d series of %d sources (%.1f s)", len(df), len(frames), time.time() - t0)

    def background():
        try:
            build()
        except Exception:
            log.exception("browse rebuild failed")
        finally:
            _all["busy"] = False

    with _all_lock:
        if _all["df"] is None:
            build()
        elif _all["sig"] != sig and not _all["busy"]:
            _all["busy"] = True
            threading.Thread(target=background, daemon=True).start()
        return {"df": _all["df"], "groups": _all["groups"]}


def browse(q: str = "", sel: dict | None = None, offset: int = 0, limit: int = 25) -> dict:
    a = _all_series()
    df, groups, words = a["df"], a["groups"], _words(q)
    if words:
        for w in words:
            df = df[df["search"].str.contains(w, regex=False)]
        groups = _groups(df)
    for k, v in (sel or {}).items():
        if k in DIMS and v:
            df = df[df[k] == v]
    score = pd.Series(0, index=df.index)
    for w in words:   # words found in the name / meaning count before words found in ids
        score += df["head"].str.contains(w, regex=False).astype(int)
    df = df.assign(_score=score, _n=pd.to_numeric(df["n"], errors="coerce")) \
        .sort_values(["_score", "_n"], ascending=False, na_position="last", kind="stable")
    page = df.iloc[offset:offset + limit]
    rows = _records(page)
    for r, s in zip(rows, page["source"]):
        r["source"] = s
    return {"total": len(df), "offset": offset, "groups": groups, "rows": rows}


def coverage(source: str, top: int = 40) -> dict:
    """First to last timestamp per variable (per table for statistics), largest first."""
    df = _browse_frame(source).dropna(subset=["first", "last"])
    if df.empty:
        return {"items": [], "total": 0}
    g = df.groupby("item", sort=False).agg(label=("item_label", "first"), variable=("variable", "first"), kind=("kind", "first"),
                                           first=("first", "min"), last=("last", "max"), n=("series_id", "size"))
    g = g.sort_values("n", ascending=False, kind="stable")
    items = [{"label": r.label, "variable": None if r.kind == "statistic" else r.variable, "n": int(r.n),
              "first": str(r.first)[:10], "last": str(r.last)[:10]} for r in g.head(top).itertuples()]
    return {"items": items, "total": len(g)}


def series(source: str, q: str = "", variable: str = "", sort: str = "series_id", desc: bool = False,
           offset: int = 0, limit: int = 50) -> dict:
    df = _series_frame(source)
    if q:
        for word in _words(q):
            df = df[df["search"].str.contains(word, regex=False)]
    if variable:
        df = df[df["variable"] == variable]
    if sort in df.columns:
        df = df.sort_values(sort, ascending=not desc, na_position="last", kind="stable")
    total = len(df)
    page = df.iloc[offset:offset + limit]
    return {"total": total, "offset": offset, "limit": limit, "rows": _records(page)}


CSV_MAX_ROWS = 200_000


def series_csv(source: str, q: str = "", variable: str = "") -> bytes:
    df = series(source, q, variable, limit=CSV_MAX_ROWS)["rows"]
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
    """What the scheduler runs for a source: its services and the commands of its download queue."""
    try:
        from ..jobs.services import SERVICES, lanes
    except Exception:
        return []
    out = [{"profile": "service", "lane": s.name, "command": f"python -m {s.args}"}
           for s in SERVICES if s.command.split()[0] == name and s.group == "live"]
    for key, cmds in lanes().items():
        prof, _, lane = key.partition(":")
        out += [{"profile": prof, "lane": lane, "command": f"python -m soca_fm.ingest {c}"} for c in cmds if c.split()[0] == name]
    return out


# ---------------------------------------------------------------------------- provenance (D-021)
def _registry(name: str) -> dict:
    mod = prov.sources().get(name)
    return getattr(mod, "PROVENANCE", None) or {}


def provenance_short(name: str) -> dict | None:
    """Publisher and licence for the table of sources."""
    reg = _registry(name)
    if not reg:
        return None
    return {"publisher": reg.get("publisher", "").split(";")[0].split(" (")[0],
            "licence": reg.get("licence_short") or reg.get("licence", "").split(";")[0].split(" (")[0],
            "watch": len(reg.get("watch") or [])}


def _datasets() -> list[dict]:
    """Published datasets: citation, licence, version and whether our copy has the repository's checksums."""
    out = []
    for r in prov._published_rows():
        files = r.get("files", [])
        got = [f for f in files if f.get("present")]
        out.append({"key": r.get("dataset"), "citation": r.get("citation_text") or r.get("title"),
                    "url": f"https://doi.org/{r['doi']}" if r.get("doi") else r.get("record_url"),
                    "licence": r.get("repository_licence") or r.get("licence_registry"),
                    "version": r.get("version"), "published": r.get("publication_date"),
                    "files": len(files), "present": len(got),
                    "md5_ok": sum(f.get("md5_verified") is True for f in got),
                    "md5_bad": sum(f.get("md5_verified") is False for f in got),
                    "retrieved": min((f["retrieved_at"] for f in got if f.get("retrieved_at")), default=None),
                    "newer": r.get("newer_version_record")})
    return out


def provenance_full(name: str) -> dict | None:
    """Everything recorded about where a source comes from: registry, retrieval records, link check."""
    reg = _registry(name)
    if not reg:
        return None
    d = prov.PROVENANCE_DIR / name
    # records are appended to, which does not change the folder's time: compare file sizes
    sig = tuple(sorted((f.name, f.stat().st_size) for f in d.glob("*.jsonl")))
    ret = _cached(("retrieval", name), d, lambda: prov.retrieval_summary(name), sig)
    products = [{"name": k, **(v if isinstance(v, dict) else {"citation": v})}
                for k, v in (reg.get("products") or {}).items()]
    out = {**{k: reg.get(k) for k in ("publisher", "landing", "docs", "endpoints", "licence", "licence_url",
                                      "attribution", "citations", "notes", "watch", "checked")},
           "products": [{"name": p["name"], "citation": p.get("citation"), "licence": p.get("licence")} for p in products],
           "retrieval": {k: ret[k] for k in ("first", "last", "files", "commits", "basis")}}
    checks = sorted((prov.PROVENANCE_DIR / "_links").glob("check-*.json"))
    if checks:
        c = _cached(("links",), checks[-1], lambda: json.loads(checks[-1].read_text(encoding="utf-8")), (checks[-1].name,))
        mine = {u: v for u, v in c["links"].items() if name in v.get("sources", [])}
        out["links"] = {"checked_at": c["checked_at"], "n": len(mine),
                        "failed": sorted(u for u, v in mine.items() if not v.get("status") or v["status"] >= 400)}
    if name == "published":
        out["datasets"] = _datasets()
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
            "provenance": provenance_short(name),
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
    return {**base, "provenance": provenance_full(name), "doc": _module_doc(base["module"]) if base.get("module") else "",
            "commands": _commands(name), "path": f"data/raw/{name}/",
            "fields": meta_fields(name), "profile": _variables_with_semantics(name, _summary(name)),
            "n_meta": len(_meta_records(name))}
