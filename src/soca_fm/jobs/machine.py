"""What the machine is and how it is doing, for the operators' pages: data/jobs/machine.json.

The supervisor calls ``Machine.update`` every tick; at most every SAMPLE_S it writes:

  facts      what hardly changes: host, system, processor, cores, memory, boot time, Python
  sample     now: processor and memory in use (and how much of it the virtual machine of Docker
             holds), the graphics cards, every fixed disk, the processes of the jobs
             (with what they started), Python processes of this project the supervisor did not
             start, and the processes that hold the most memory (names only)
  history    one point every HISTORY_S for the last day: [time, cpu %, memory %, free GB of the
             data disk, load, GPU %, GPU memory %, GPU temperature] (load: null on Windows; of
             several graphics cards the highest; a point from before they were measured is shorter)

With ``psutil`` (a dependency) all of it; without, only the disks, the cores and the boot time,
so that a machine on which it is not installed yet keeps working. Command lines are cleaned like
log lines (``common.clean``): no addresses, tokens or passwords.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import socket
import subprocess
import sys
import threading
import time
from typing import Any

from . import common as C

log = logging.getLogger("soca_fm.jobs")

FILE = "machine.json"  # in C.JOBS
SAMPLE_S = 30
HISTORY_S = 300
HISTORY_N = 288  # a day of points
TOP_N = 8
GPU_TIMEOUT_S = 10
GPU_RETRY_S = 600  # after nvidia-smi failed or hung
GPU_FIELDS = {  # nvidia-smi's name: ours, and what makes our unit of it
    "temperature.gpu": ("temp_c", 1),
    "utilization.gpu": ("gpu_pct", 1),
    "memory.used": ("memory_used", 2**20),
    "memory.total": ("memory_total", 2**20),
    "power.draw": ("power_w", 1),
    "power.limit": ("power_limit_w", 1),
}
CPU_SENSORS = ("coretemp", "k10temp", "zenpower", "cpu_thermal")  # Linux; Windows tells no temperature
# started by the supervisor, or the supervisor itself (on Windows a venv's python.exe starts the real
# one as its child, so a job can show up twice), or this module asked over ssh
MANAGED = ("soca_fm.jobs.child", "soca_fm.jobs run", "soca_fm.jobs.machine")
FILESYSTEMS = {"ntfs", "refs", "ext4", "ext3", "xfs", "btrfs", "zfs", "apfs", "f2fs"}

try:
    import psutil
except ImportError:  # pragma: no cover - the machine has not installed it yet
    psutil = None


def _processor() -> str:
    name = platform.processor() or platform.machine()
    if sys.platform.startswith("linux"):
        try:
            for line in open("/proc/cpuinfo", encoding="utf-8"):
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
        except OSError:
            pass
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
        except OSError:
            pass
    return name


def facts() -> dict[str, Any]:
    out: dict[str, Any] = {
        "host": socket.gethostname(),
        "system": platform.platform(terse=False),
        "processor": _processor(),
        "cores": os.cpu_count(),
        "cores_physical": None,
        "memory_bytes": None,
        "boot": C.booted(),
        "python": sys.version.split()[0],
    }
    if psutil:
        out["cores_physical"] = psutil.cpu_count(logical=False)
        out["memory_bytes"] = psutil.virtual_memory().total
    return out


def disks() -> list[dict[str, Any]]:
    """Every fixed disk once (by device), the data disk first."""
    data = str(C.DATA_DIR.resolve())
    found: list[dict[str, Any]] = []
    mounts: list[tuple[str, str]] = []
    if psutil:
        for p in psutil.disk_partitions(all=False):
            if (
                p.fstype.lower() in FILESYSTEMS
                and "cdrom" not in p.opts
                and not p.mountpoint.startswith(("/snap", "/boot"))
            ):
                mounts.append((p.device, p.mountpoint))
    else:
        mounts = [(data, data)]
    seen: set[str] = set()
    for device, mount in mounts:
        if device in seen:
            continue
        try:
            u = shutil.disk_usage(mount)
        except OSError:  # a card reader without a card, a disk gone to sleep
            continue
        seen.add(device)
        found.append({"mount": mount, "total": u.total, "used": u.used, "free": u.free, "data": False})
    best = max(
        (d for d in found if data.lower().startswith(d["mount"].lower())), key=lambda d: len(d["mount"]), default=None
    )
    if best is None:  # the data directory is on a disk not listed: add it
        u = shutil.disk_usage(data)
        best = {"mount": data, "total": u.total, "used": u.used, "free": u.free, "data": False}
        found.append(best)
    best["data"] = True
    return sorted(found, key=lambda d: (not d["data"], d["mount"]))


def parse_gpus(text: str) -> list[dict[str, Any]]:
    """The lines of nvidia-smi: the name last, as it may hold a comma; "[N/A]" where a card does not tell."""
    out = []
    for line in text.splitlines():
        parts = [x.strip() for x in line.split(",", len(GPU_FIELDS))]
        if len(parts) <= len(GPU_FIELDS):
            continue
        gpu: dict[str, Any] = {"name": parts[-1]}
        for (key, factor), value in zip(GPU_FIELDS.values(), parts, strict=False):
            try:
                gpu[key] = float(value) * factor
            except ValueError:
                gpu[key] = None
        out.append(gpu)
    return out


def gpus() -> list[dict[str, Any]] | None:
    """The NVIDIA cards now; an empty list without any, None when the driver failed or did not answer."""
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return []
    query = [exe, f"--query-gpu={','.join(GPU_FIELDS)},name", "--format=csv,noheader,nounits"]
    try:
        p = subprocess.Popen(
            query,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return None
    try:
        out, _ = p.communicate(timeout=GPU_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        p.kill()  # not waited for: with a hung driver it may never end
        return None
    return parse_gpus(out.decode("utf-8", "replace")) if p.returncode == 0 else None


def cpu_temperature() -> float | None:
    """The hottest sensor of the processor; None where the system does not tell (Windows)."""
    try:
        found = psutil.sensors_temperatures()
    except (AttributeError, OSError):
        return None
    return max((t.current for name in CPU_SENSORS for t in found.get(name, []) if t.current), default=None)


def _proc(p: Any, with_children: bool = True) -> dict[str, Any] | None:
    """Memory and processor of a process, and of what it started."""
    try:
        tree = [p] + (p.children(recursive=True) if with_children else [])
        rss = cpu = 0.0
        threads = 0
        for q in tree:
            try:
                with q.oneshot():
                    rss += q.memory_info().rss
                    cpu += q.cpu_percent(None)
                    threads += q.num_threads()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return {
            "pid": p.pid,
            "rss": int(rss),
            "cpu_pct": round(cpu, 1),
            "threads": threads,
            "children": len(tree) - 1,
            "started": p.create_time(),
        }
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None


class Machine:
    """Keeps the processes it measured (``cpu_percent`` counts from the previous call), the history,
    and the last ranking by memory.

    Asking a process for its memory takes milliseconds on Windows (more where a virus scanner looks
    on), so a pass over every process takes seconds: the ranking is made every HISTORY_S, and the
    supervisor measures in a thread of its own (``background=True``) so that its tick never waits."""

    def __init__(self) -> None:
        self.facts = facts()
        old = C.read_json(C.JOBS / FILE, {}) or {}
        self.history: list[list[Any]] = [h for h in old.get("history") or [] if isinstance(h, list)][-HISTORY_N:]
        self.top: list[dict[str, Any]] = (old.get("sample") or {}).get("top") or []
        self.at = float("-inf")
        self.top_at = float("-inf")
        self.procs: dict[int, Any] = {}
        self.gpu_from = float("-inf")  # not asked before this
        self.thread: threading.Thread | None = None
        if psutil:
            psutil.cpu_percent(None)  # the first call only starts the count

    def _process(self, pid: int) -> Any:
        p = self.procs.get(pid)
        if p is None or not p.is_running():
            p = self.procs[pid] = psutil.Process(pid)
        return p

    def update(
        self, now: float, jobs: dict[str, dict], force: bool = False, background: bool = False
    ) -> dict[str, Any] | None:
        if not force and now - self.at < SAMPLE_S:
            return None
        if self.thread is not None and self.thread.is_alive():
            return None  # the last measurement is still going
        self.at = now
        pids = {name: {"pid": j.get("pid")} for name, j in jobs.items()}
        if background:
            self.thread = threading.Thread(target=self._safe, args=(now, pids), daemon=True, name="machine")
            self.thread.start()
            return None
        return self._sample(now, pids)

    def _safe(self, now: float, jobs: dict[str, dict]) -> None:
        try:
            self._sample(now, jobs)
        except Exception:
            log.exception("machine record not written")

    def _sample(self, now: float, jobs: dict[str, dict]) -> dict[str, Any]:
        sample: dict[str, Any] = {
            "at": now,
            "disks": disks(),
            "cpu_pct": None,
            "cpu_temp_c": None,
            "load": None,
            "memory_used": None,
            "memory_pct": None,
            "memory_vm": None,
            "gpus": self._gpus(now),
            "swap_pct": None,
            "processes": [],
            "others": [],
            "top": [],
        }
        try:
            sample["load"] = [round(x, 2) for x in os.getloadavg()]
        except (AttributeError, OSError):  # Windows
            pass
        if psutil:
            self._measure(sample, jobs, now)
        data = next(d for d in sample["disks"] if d["data"])
        cards = sample["gpus"]
        filled = [
            {**g, "memory_pct": round(100 * g["memory_used"] / g["memory_total"], 1)}
            if g["memory_total"] and g["memory_used"] is not None
            else {**g, "memory_pct": None}
            for g in cards
        ]
        if not self.history or now - self.history[-1][0] >= HISTORY_S:
            self.history.append(
                [
                    round(now),
                    sample["cpu_pct"],
                    sample["memory_pct"],
                    round(data["free"] / 1e9, 1),
                    sample["load"][0] if sample["load"] else None,
                    *(
                        max((g[key] for g in filled if g[key] is not None), default=None)
                        for key in ("gpu_pct", "memory_pct", "temp_c")
                    ),
                ]
            )
            self.history = self.history[-HISTORY_N:]
        out = {"facts": self.facts, "sample": sample, "history": self.history}
        C.write_json(C.JOBS / FILE, out)
        return out

    def _gpus(self, now: float) -> list[dict[str, Any]]:
        if now < self.gpu_from:
            return []
        found = gpus()
        if found is None:
            self.gpu_from = now + GPU_RETRY_S
            log.warning("nvidia-smi did not answer; asked again in %d min", GPU_RETRY_S // 60)
        return found or []

    def _measure(self, sample: dict[str, Any], jobs: dict[str, dict], now: float) -> None:
        sample["cpu_pct"] = psutil.cpu_percent(None)
        sample["cpu_temp_c"] = cpu_temperature()
        vm = psutil.virtual_memory()
        sample["memory_used"], sample["memory_pct"] = vm.total - vm.available, vm.percent
        sample["swap_pct"] = psutil.swap_memory().percent
        ours: set[int] = set()
        me = psutil.Process(os.getpid())
        for job, j in [("supervisor", {"pid": os.getpid()}), *sorted(jobs.items())]:
            pid = j.get("pid")
            if not pid:
                continue
            try:
                p = self._process(int(pid))
                ours.add(p.pid)
                if job != "supervisor":  # its children are the jobs, each counted on its own
                    ours.update(c.pid for c in p.children(recursive=True))
            except (psutil.NoSuchProcess, psutil.AccessDenied, ValueError):
                continue
            m = _proc(p, with_children=job != "supervisor")
            if m:
                sample["processes"].append({"job": job, **m})
        ours.update(a.pid for a in me.parents())
        alive: set[int] = set()
        for p in psutil.process_iter(["pid", "name", "cmdline"]):  # both are quick to ask
            info = p.info
            alive.add(info["pid"])
            if (info.get("name") or "").lower().startswith("vmmem"):  # WSL's machine: Docker, so the database
                try:
                    sample["memory_vm"] = (sample["memory_vm"] or 0) + p.memory_info().rss
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            line = " ".join(info.get("cmdline") or [])
            if (
                info["pid"] in ours
                or "soca_fm" not in line
                or "python" not in (info.get("name") or "").lower()
                or any(x in line for x in MANAGED)
            ):
                continue
            rss = cpu = started = None
            try:
                q = self._process(info["pid"])
                with q.oneshot():
                    rss, cpu, started = q.memory_info().rss, q.cpu_percent(None), q.create_time()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            cmd = line.split(" -m ", 1)[-1] if " -m " in line else line
            sample["others"].append(
                {"pid": info["pid"], "command": C.clean(cmd, 160), "rss": rss, "cpu_pct": cpu, "started": started}
            )
        if now - self.top_at >= HISTORY_S:
            self.top_at = now
            everyone = []
            for p in psutil.process_iter(["pid", "name", "memory_info"]):
                mem = p.info.get("memory_info")
                everyone.append({"name": p.info.get("name"), "pid": p.info["pid"], "rss": mem.rss if mem else 0})
            self.top = sorted(everyone, key=lambda x: -x["rss"])[:TOP_N]
        sample["top"] = self.top
        self.procs = {pid: p for pid, p in self.procs.items() if pid in alive}


def export() -> dict[str, Any]:
    """This machine as the operators' page shows it: its record and the supervisor's (for the other
    machine, which reads it over ssh: ``python -m soca_fm.jobs.machine``)."""
    from . import report

    return {"machine": C.read_json(C.JOBS / FILE, None), "snapshot": report.snapshot(), "exported": time.time()}


if __name__ == "__main__":
    import json

    print(json.dumps(export(), ensure_ascii=False, default=str))
