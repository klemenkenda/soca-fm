"""Collect the dashboard's numbers: data inventory (incremental) and live job status.

Inventory: every tidy table under data/raw/<source>/ (top-level *.parquet / *.csv.gz)
is read once for (rows, first, last, series ids); results are cached by
(path, size, mtime) in data/dashboard/filecache.pkl so a rescan only reads new or
changed files. Each scan appends per-source totals to data/dashboard/history.jsonl
(growth chart) and writes data/dashboard/inventory.json.

Live status (cheap, refreshed on request): running ingest processes, recent logs,
disk space, which credentials are configured (names only, never values).
"""
from __future__ import annotations

import datetime as dt
import importlib
import json
import logging
import os
import pickle
import pkgutil
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pandas as pd

from ..ingest.common import DATA_DIR, PROJECT_ROOT, SECRETS_FILE

RAW = DATA_DIR / "raw"
LOGS = DATA_DIR / "logs"
OUT = DATA_DIR / "dashboard"
log = logging.getLogger(__name__)

# Sources that are live pollers: the archive grows only while they run.
POLLERS = {"nap": "NAP live road feeds", "arso_live": "ARSO live feeds (AQ, meteo, hydro)",
           "traffic": "NAP traffic counters"}
_SECRET_RE = re.compile(r"(?i)(token|key|secret|password|apikey|securityToken)=([^&\s\"']+)")


def _sanitize(s: str) -> str:
    return _SECRET_RE.sub(lambda m: f"{m.group(1)}=***", s)


# --------------------------------------------------------------------------- source metadata
def source_info() -> dict[str, dict]:
    import soca_fm.ingest as pkg
    out = {}
    for m in pkgutil.iter_modules(pkg.__path__):
        if m.name.startswith("_") or m.name in ("cli", "common", "geo", "bulk"):
            continue                     # __main__ would run the ingest CLI on import
        try:
            mod = importlib.import_module(f"soca_fm.ingest.{m.name}")
        except Exception:  # optional dependency missing
            continue
        name = getattr(mod, "NAME", None)
        if name:
            out[name] = {"module": m.name, "description": getattr(mod, "DESCRIPTION", ""),
                         "domain": getattr(mod, "DOMAIN", ""), "auth": getattr(mod, "AUTH", "") or ""}
    return out


# --------------------------------------------------------------------------- inventory
class Inventory:
    def __init__(self):
        OUT.mkdir(parents=True, exist_ok=True)
        self.cache_path = OUT / "filecache.pkl"
        self.cache: dict[str, tuple] = {}
        if self.cache_path.exists():
            try:
                self.cache = pickle.loads(self.cache_path.read_bytes())
            except Exception:
                self.cache = {}
        self.snapshot: dict | None = None
        p = OUT / "inventory.json"
        if p.exists():
            try:
                self.snapshot = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                pass
        self.scanning = False
        self.progress = ""
        self.lock = threading.Lock()

    @staticmethod
    def _read(path: Path):
        if path.suffix == ".parquet":
            import pyarrow as pa
            import pyarrow.compute as pc
            import pyarrow.parquet as pq
            pf = pq.ParquetFile(path)
            md, schema = pf.metadata, pf.schema_arrow
            span = None
            if pa.types.is_timestamp(schema.field("timestamp").type):
                # rows and time span from the footer; only the ids are read
                col = schema.get_field_index("timestamp")
                stats = [md.row_group(i).column(col).statistics for i in range(md.num_row_groups)]
                if stats and all(s is not None and s.has_min_max for s in stats):
                    span = (pd.Timestamp(min(s.min for s in stats)), pd.Timestamp(max(s.max for s in stats)))
                    span = tuple(t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC") for t in span)
            if span is not None:
                ids = pc.unique(pf.read(columns=["series_id"]).column("series_id")).to_pylist()
                return md.num_rows, span[0], span[1], frozenset(str(s) for s in ids if s is not None)
            df = pf.read(columns=["series_id", "timestamp"]).to_pandas()
        else:
            df = pd.read_csv(path, usecols=["series_id", "timestamp"])
        ts = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
        return (len(df), ts.min() if len(ts) else None, ts.max() if len(ts) else None,
                frozenset(df["series_id"].astype(str).unique()))

    def scan(self) -> dict:
        with self.lock:
            if self.scanning:
                return self.snapshot or {}
            self.scanning = True
        try:
            t0 = time.time()
            info = source_info()
            sources, seen = [], set()
            dirs = sorted(p for p in RAW.glob("*") if p.is_dir() and not p.name.startswith("_"))
            for i, sdir in enumerate(dirs):
                self.progress = f"{sdir.name} ({i + 1}/{len(dirs)})"
                tables = list(sdir.glob("*.parquet")) + list(sdir.glob("*.csv.gz"))
                # pollers (nap, arso_live) stage snapshots in _polls/<day>/ until the daily merge
                staged = set(sdir.glob("_polls/*/*.parquet"))
                tables += sorted(staged)
                n_rows, tmin, tmax, sids, newest = 0, None, None, set(), 0.0
                staged_rows, staged_files = 0, 0
                for t in tables:
                    try:
                        st = t.stat()
                    except FileNotFoundError:
                        continue
                    key = str(t)
                    seen.add(key)
                    c = self.cache.get(key)
                    if c is None or c[0] != st.st_size or c[1] != st.st_mtime:
                        try:
                            rows, a, b, s = self._read(t)
                        except Exception as e:  # partial / corrupt file
                            log.debug("skip %s: %s", t, e)
                            continue
                        c = (st.st_size, st.st_mtime, rows, a, b, s)
                        self.cache[key] = c
                    newest = max(newest, c[1])
                    n_rows += c[2]
                    if t in staged:
                        staged_rows += c[2]
                        staged_files += 1
                    if c[3] is not None and not pd.isna(c[3]):
                        tmin = c[3] if tmin is None else min(tmin, c[3])
                        tmax = c[4] if tmax is None else max(tmax, c[4])
                    sids |= c[5]
                size, n_files = 0, 0
                for f in sdir.rglob("*"):
                    if f.is_file():
                        try:
                            size += f.stat().st_size
                            n_files += 1
                            newest = max(newest, f.stat().st_mtime)
                        except FileNotFoundError:
                            pass
                meta = info.get(sdir.name, {})
                sources.append({
                    "source": sdir.name, "domain": meta.get("domain", ""),
                    "description": meta.get("description", ""), "auth": meta.get("auth", ""),
                    "tables": len(tables), "files": n_files, "size_bytes": size,
                    "series": len(sids), "rows": n_rows, "staged_rows": staged_rows, "staged_files": staged_files,
                    "first": tmin.isoformat()[:10] if tmin is not None else None,
                    "last": tmax.isoformat()[:10] if tmax is not None else None,
                    "last_write": dt.datetime.fromtimestamp(newest).isoformat(timespec="seconds") if newest else None,
                })
            self.cache = {k: v for k, v in self.cache.items() if k in seen}
            tmp = self.cache_path.with_suffix(".tmp")
            tmp.write_bytes(pickle.dumps(self.cache))
            tmp.replace(self.cache_path)
            snap = {"generated": dt.datetime.now().isoformat(timespec="seconds"),
                    "scan_seconds": round(time.time() - t0, 1), "sources": sources,
                    "totals": {"rows": sum(s["rows"] for s in sources), "series": sum(s["series"] for s in sources),
                               "size_bytes": sum(s["size_bytes"] for s in sources),
                               "files": sum(s["files"] for s in sources), "sources": len(sources)}}
            (OUT / "inventory.json").write_text(json.dumps(snap), encoding="utf-8")
            with (OUT / "history.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({"t": snap["generated"], **snap["totals"],
                                    "by_source": {s["source"]: [s["rows"], s["series"], s["size_bytes"]]
                                                  for s in sources}}) + "\n")
            self.snapshot = snap
            log.info("inventory scan done in %.0f s", time.time() - t0)
            return snap
        finally:
            self.scanning = False
            self.progress = ""


def history(max_points: int = 500) -> list[dict]:
    p = OUT / "history.jsonl"
    if not p.exists():
        return []
    lines = p.read_text(encoding="utf-8").splitlines()
    step = max(1, len(lines) // max_points)
    return [json.loads(x) for x in lines[::step] + lines[-1:] if x.strip()]


# --------------------------------------------------------------------------- live status
def processes() -> list[dict]:
    """Running `soca_fm.ingest` processes (Windows: CIM; elsewhere: ps)."""
    out = []
    try:
        if os.name == "nt":
            cmd = ["powershell", "-NoProfile", "-Command",
                   "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
                   "Select-Object ProcessId,ParentProcessId,CommandLine,"
                   "@{n='Start';e={$_.CreationDate.ToString('s')}} | ConvertTo-Json -Compress"]
            js = json.loads(subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout or "[]")
            js = [js] if isinstance(js, dict) else js
            rows = [(p["ProcessId"], p["ParentProcessId"], p.get("CommandLine") or "", p.get("Start")) for p in js]
        else:
            txt = subprocess.run(["ps", "-eo", "pid,ppid,lstart,args"], capture_output=True, text=True).stdout
            rows = []
            for line in txt.splitlines()[1:]:
                parts = line.split(None, 7)
                rows.append((int(parts[0]), int(parts[1]), parts[7] if len(parts) > 7 else "", " ".join(parts[2:7])))
    except Exception as e:
        log.warning("process listing failed: %s", e)
        return []
    # The venv launcher (Scripts\python.exe) starts the real interpreter as a child with the
    # same command line: skip a process whose parent runs exactly the same command.
    by_pid = {r[0]: r[2] for r in rows}
    for pid, ppid, cl, start in rows:
        m = re.search(r"soca_fm\.ingest\s+(.*)$", cl)
        if not m or _cmd_tail(by_pid.get(ppid, "")) == _cmd_tail(cl):
            continue
        args = _sanitize(m.group(1).split(" >")[0].strip())
        out.append({"pid": pid, "started": start, "command": args, "source": args.split()[0] if args else "",
                    "kind": "lane manager" if args.startswith("bulk") else "download"})
    # bulk lane children (python -c "...subprocess.run(...);print('### exit', ..., '<cmd>')...") hold the
    # command list a lane manager actually runs: attach it to the manager (a lane started before
    # a command was added to bulk.py never runs that command)
    managers = {p["pid"]: p for p in out if p["kind"] == "lane manager"}
    for pid, ppid, cl, start in rows:
        if "### exit" not in cl:
            continue
        cmds = re.findall(r"print\('### exit', r\.returncode, '([^']*)'", cl)
        mgr = managers.get(ppid) or managers.get(next((r[1] for r in rows if r[0] == ppid), None))
        if mgr is not None:
            mgr.setdefault("lane_commands", []).extend(" ".join(c.split()) for c in cmds)
    waits = _waiting()
    for p in out:
        w = waits.get(p["pid"])
        if w and w["since"] >= _epoch(p["started"]):   # else: left by a dead process with the same pid
            p["wait"] = {k: w.get(k) for k in ("state", "why", "since", "until")}
    return sorted(out, key=lambda p: p["started"] or "")


def _epoch(started: str | None) -> float:
    try:
        return dt.datetime.fromisoformat(started).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _waiting() -> dict[int, dict]:
    """{pid: status} of jobs that reported they are only waiting (common.report_waiting)."""
    out = {}
    for f in (DATA_DIR / "_cache" / "job_status").glob("*.json"):
        try:
            w = json.loads(f.read_text(encoding="utf-8"))
            out.update({pid: w for pid in w["pids"]})
        except (OSError, ValueError, KeyError):   # being written or removed
            continue
    return out


def _cmd_tail(cl: str) -> str:
    m = re.search(r"soca_fm\.ingest\s+(.*)$", cl or "")
    return m.group(1).strip() if m else ""


def _tail(path: Path, n_bytes: int = 65536) -> list[str]:
    with path.open("rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - n_bytes))
        return f.read().decode("utf-8", "replace").splitlines()


def recent_logs(hours: float = 48) -> list[dict]:
    out = []
    if not LOGS.exists():
        return out
    now = time.time()
    for f in LOGS.glob("*.log"):
        st = f.stat()
        age = (now - st.st_mtime) / 60
        if age > hours * 60:
            continue
        lines = [l for l in _tail(f) if l.strip()]
        out.append({"log": f.name, "minutes_idle": round(age, 1), "size_bytes": st.st_size,
                    "errors_recent": sum(" ERROR " in l for l in lines),
                    "saved_recent": sum("] saved " in l for l in lines),
                    "last": _sanitize(lines[-1][:240]) if lines else ""})
    return sorted(out, key=lambda r: r["minutes_idle"])


def credentials() -> list[dict]:
    names = {}
    if SECRETS_FILE.exists():
        for line in SECRETS_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"^\s*([A-Z][A-Z0-9_]+)\s*=\s*(.*)$", line)
            if m:
                names[m.group(1)] = bool(m.group(2).strip())
    wanted = ["CDSAPI_KEY", "CDSE_CLIENT_ID", "CDSE_CLIENT_SECRET", "NAP_USERNAME", "NAP_PASSWORD",
              "ENTSOE_TOKEN", "EE_PROJECT", "EARTHDATA_USERNAME", "EARTHDATA_TOKEN",
              "COPERNICUSMARINE_SERVICE_USERNAME", "COPERNICUSMARINE_SERVICE_PASSWORD", "OPEN_METEO_API_KEY"]
    return [{"name": k, "configured": names.get(k, False)} for k in wanted]


def disk() -> dict:
    u = shutil.disk_usage(DATA_DIR)
    return {"total_bytes": u.total, "used_bytes": u.used, "free_bytes": u.free, "path": str(DATA_DIR)}


def git_version() -> str:
    try:
        return subprocess.run(["git", "-C", str(PROJECT_ROOT), "log", "-1", "--format=%h %cd", "--date=short"],
                              capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return ""
