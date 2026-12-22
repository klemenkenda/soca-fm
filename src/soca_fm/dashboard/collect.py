"""What the download plan (progress.py, schedule.py) reads of the machine: running ingest
processes, the ends of logs, disk space, which credentials are configured (names only, never values).

The inventory scan of the old pages (filecache.pkl, inventory.json, history.jsonl) was removed on
2026-12-20 (D-050): the registry in the database says what data there is.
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
POLLERS = {
    "nap": "NAP live road feeds",
    "arso_live": "ARSO live feeds (AQ, meteo, hydro)",
    "traffic": "NAP traffic counters",
}
_SECRET_RE = re.compile(r"(?i)(token|key|secret|password|apikey|securityToken)=([^&\s\"']+)")


def _sanitize(s: str) -> str:
    return _SECRET_RE.sub(lambda m: f"{m.group(1)}=***", s)


# --------------------------------------------------------------------------- source metadata
def processes() -> list[dict]:
    """Running `soca_fm.ingest` processes (Windows: CIM; elsewhere: ps)."""
    out = []
    try:
        if os.name == "nt":
            cmd = [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
                "Select-Object ProcessId,ParentProcessId,CommandLine,"
                "@{n='Start';e={$_.CreationDate.ToString('s')}} | ConvertTo-Json -Compress",
            ]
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
        out.append(
            {
                "pid": pid,
                "started": start,
                "command": args,
                "source": args.split()[0] if args else "",
                "kind": "download",
            }
        )
    waits = _waiting()
    for p in out:
        w = waits.get(p["pid"])
        if w and w["since"] >= _epoch(p["started"]):  # else: left by a dead process with the same pid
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
        except (OSError, ValueError, KeyError):  # being written or removed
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
        out.append(
            {
                "log": f.name,
                "minutes_idle": round(age, 1),
                "size_bytes": st.st_size,
                "errors_recent": sum(" ERROR " in l for l in lines),
                "saved_recent": sum("] saved " in l for l in lines),
                "last": _sanitize(lines[-1][:240]) if lines else "",
            }
        )
    return sorted(out, key=lambda r: r["minutes_idle"])


def credentials() -> list[dict]:
    names = {}
    if SECRETS_FILE.exists():
        for line in SECRETS_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"^\s*([A-Z][A-Z0-9_]+)\s*=\s*(.*)$", line)
            if m:
                names[m.group(1)] = bool(m.group(2).strip())
    wanted = [
        "CDSAPI_KEY",
        "CDSE_CLIENT_ID",
        "CDSE_CLIENT_SECRET",
        "NAP_USERNAME",
        "NAP_PASSWORD",
        "ENTSOE_TOKEN",
        "EE_PROJECT",
        "EARTHDATA_USERNAME",
        "EARTHDATA_TOKEN",
        "COPERNICUSMARINE_SERVICE_USERNAME",
        "COPERNICUSMARINE_SERVICE_PASSWORD",
        "OPEN_METEO_API_KEY",
    ]
    return [{"name": k, "configured": names.get(k, False)} for k in wanted]


def disk() -> dict:
    u = shutil.disk_usage(DATA_DIR)
    return {"total_bytes": u.total, "used_bytes": u.used, "free_bytes": u.free, "path": str(DATA_DIR)}


def git_version() -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(PROJECT_ROOT), "log", "-1", "--format=%h %cd", "--date=short"],
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()
    except Exception:
        return ""
