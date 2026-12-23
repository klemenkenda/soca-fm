"""Files and process helpers shared by the supervisor, its jobs and the dashboard (standard library only)."""

from __future__ import annotations

import ctypes
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path

from ..ingest.common import DATA_DIR, PROJECT_ROOT, _load_secrets_file  # noqa: F401

JOBS = DATA_DIR / "jobs"
RUNS = JOBS / "runs"  # <job>.json: the job's current or last run, written by child.py
STATE = JOBS / "state.json"  # written by the supervisor, read by the dashboard
CONTROL = JOBS / "control"  # requests from the command line
HISTORY = JOBS / "history.jsonl"
LOGS = DATA_DIR / "logs"
_SECRET = re.compile(r"(?i)(token|key|secret|password|apikey|securityToken)=([^&\s\"']+)")


def setting(name: str, default: str = "") -> str:
    """A setting from the environment or the secrets file (see soca_fm.config)."""
    if name in os.environ:  # also when empty: "SOCA_FM_ATENA_HOST=" means "none", whatever the file says
        return os.environ[name] or default
    return _load_secrets_file().get(name) or default


def low_priority() -> None:
    """For this process: long computations must not compete with the pollers and the site."""
    try:
        if os.name == "nt":
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
        else:
            os.nice(10)
    except (OSError, AttributeError) as e:
        print(f"could not lower the priority: {e}")


def role() -> str:
    return setting("SOCA_FM_ROLE", "sentinel")


def clean(text: str, n: int = 240) -> str:
    """A log line fit for a public page: no URLs, secrets or e-mail addresses."""
    text = re.sub(r"https?://\S+", "<url>", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<address>", text)
    return _SECRET.sub(r"\1=***", text)[:n]


def read_json(path: Path, default=None):
    for _ in range(3):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default
        except (OSError, ValueError):  # being replaced on Windows
            time.sleep(0.05)
    return default


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.part")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    for i in range(20):
        try:
            tmp.replace(path)
            return
        except PermissionError:  # Windows: a reader has it open
            if i == 19:
                raise
            time.sleep(0.1)


# ------------------------------------------------------------------ processes
def born(pid: int | None) -> float | None:
    """Start time of a running process; None if it is gone. Tells a reused pid from the old one."""
    if not pid:
        return None
    if os.name == "nt":
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, int(pid))
        if not h:
            return None
        h = ctypes.c_void_p(h)
        try:
            code, t = ctypes.c_ulong(), [ctypes.c_ulonglong() for _ in range(4)]
            k.GetExitCodeProcess(h, ctypes.byref(code))
            if code.value != 259 or not k.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
                return None
            return t[0].value / 1e7 - 11644473600
        finally:
            k.CloseHandle(h)
    try:
        f = Path(f"/proc/{int(pid)}/stat").read_text().rsplit(")", 1)[1].split()
        if f[0] == "Z":
            return None
        return float(f[19]) / os.sysconf("SC_CLK_TCK")  # seconds after boot: only compared with itself
    except (OSError, IndexError):
        return None


def alive(pid: int | None, since: float | None) -> bool:
    b = born(pid)
    return b is not None and (since is None or abs(b - since) < 2)


def kill(pid: int) -> None:
    """Stop a job and everything it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, timeout=60)
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except OSError:
            pass


def booted() -> float:
    if os.name == "nt":
        ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_ulonglong
        return time.time() - ctypes.windll.kernel32.GetTickCount64() / 1000
    return time.time() - float(Path("/proc/uptime").read_text().split()[0])


def listing() -> list[str]:
    """Command lines of the running Python processes as [(pid, command line)]."""
    if os.name == "nt":
        ps = (
            "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
            "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"
        )
        js = json.loads(
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=60,
                creationflags=0x08000000,
            ).stdout
            or "[]"
        )
        return [
            (p["ProcessId"], " ".join((p.get("CommandLine") or "").split()))
            for p in (js if isinstance(js, list) else [js])
        ]
    txt = subprocess.run(["ps", "-eo", "pid,args"], stdout=subprocess.PIPE, text=True, timeout=60).stdout
    rows = [x.split(None, 1) for x in txt.splitlines()[1:]]
    return [(int(r[0]), r[1]) for r in rows if len(r) == 2 and "python" in r[1]]
