"""Last and next run of the live services, read from what they already leave behind.

* Refresh loops log ``<source>: next run in N min`` when a round ends (``--repeat-minutes``, ``--loop-minutes``).
* Pollers without that line (nap, traffic) log once per round, so the next one is a period later.
* ``arso_live --loop`` polls each feed at its own period (``EVERY_MIN``).
* Windows scheduled tasks named ``SOCA-FM *`` carry both times themselves.

Log lines have no date: they are dated backwards from the file's modification time, using the
logged pause to see gaps longer than a day. All times are Unix seconds.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import subprocess
import sys
import time
from pathlib import Path

log = logging.getLogger("soca_fm.dashboard.schedule")
_HMS = re.compile(r"^(\d\d:\d\d:\d\d) +(\w+) ")
_NEXT = re.compile(r"(\w+): next run in (\d+) min")
_PERIOD = re.compile(r"--(?:repeat|loop)-minutes[ =](\d+(?:\.\d+)?)")
_FEED = re.compile(r"\[arso_live\] (\w+)(?:: \d+ values| failed)")
LATE = 180  # s; a round this much overdue without a log line is taken as running


def period(command: str) -> float | None:
    m = _PERIOD.search(command)
    return float(m.group(1)) if m else None


def dated(lines: list[str], mtime: float) -> list[tuple[float, str, str]]:
    """[(time, level, line)] oldest first."""
    out, bound = [], mtime + 300
    for line in reversed(lines):
        m = _HMS.match(line)
        if not m:
            continue
        n = _NEXT.search(line)
        if n and out:  # the pause it announces lies before the line after it
            bound = min(bound, out[-1][0] - float(n.group(2)) * 60 + 60)
        b = dt.datetime.fromtimestamp(bound)
        t = dt.datetime.combine(b.date(), dt.time.fromisoformat(m.group(1)))
        if t > b:
            t -= dt.timedelta(days=1)
        out.append((t.timestamp(), m.group(2), line))
        bound = t.timestamp() + 60
    return out[::-1]


def from_log(
    lines: list[str], mtime: float, source: str, every: float, started: float | None = None, now: float | None = None
) -> dict | None:
    """Schedule of a loop with a fixed period (minutes)."""
    now = now or time.time()
    ev = dated(lines, mtime)
    marks = [k for k, (_, _, line) in enumerate(ev) if (m := _NEXT.search(line)) and m.group(1) == source]
    out = {"every_min": every, "last": None, "next": None, "running_since": None, "errors": False}
    if marks:
        k = marks[-1]
        out["last"] = ev[k][0]
        begin = marks[-2] + 1 if len(marks) > 1 else 0
        out["errors"] = any(level == "ERROR" for _, level, _ in ev[begin:k])
        due = ev[k][0] + every * 60
        if started and started > ev[k][0] + 60:
            out["running_since"] = started  # restarted since: in its first round
        elif k < len(ev) - 1 or now > due + LATE:
            out["running_since"] = due
        else:
            out["next"] = due
        return out
    if any("next run in" in line for line in lines):
        return None
    mine = [e for e in ev if source in e[2]]
    if every <= 60 and mine:  # poller that logs once per round
        out.update(last=mine[-1][0], next=mine[-1][0] + every * 60, errors=mine[-1][1] == "ERROR")
        if now > out["next"] + LATE:
            out.update(next=None, running_since=mine[-1][0] + every * 60)
        return out
    out["running_since"] = started  # first round not finished yet
    return out


def from_feeds(lines: list[str], mtime: float, every: dict[str, float]) -> dict | None:
    """Schedule of arso_live --loop: one period per feed."""
    feeds = {}
    for t, level, line in dated(lines, mtime):
        m = _FEED.search(line)
        if m and m.group(1) in every:
            feeds[m.group(1)] = {
                "last": t,
                "next": t + every[m.group(1)] * 60,
                "errors": level == "ERROR",
                "every_min": every[m.group(1)],
            }
    if not feeds:
        return None
    return {
        "every_min": None,
        "last": max(f["last"] for f in feeds.values()),
        "running_since": None,
        "next": min(f["next"] for f in feeds.values()),
        "errors": any(f["errors"] for f in feeds.values()),
        "feeds": feeds,
    }


def of_command(command: str, source: str, logs: list[Path], known_log: str | None, started: str | None) -> dict | None:
    """Schedule of a running live command; ``logs`` newest first."""
    from .collect import _tail

    every = period(command)
    begun = None
    try:
        begun = dt.datetime.fromisoformat(str(started)[:19]).timestamp()
    except ValueError:
        pass
    if every is None:
        if source != "arso_live":
            return None
        from ..ingest.arso_live import EVERY_MIN

        f = next((f for f in logs if f.name == known_log), None)
        return from_feeds(_tail(f), f.stat().st_mtime, EVERY_MIN) if f else None
    mark = f"{source}: next run in {every:.0f} min"
    best = None
    for f in logs:
        lines = _tail(f)
        if any(mark in line for line in lines):
            best = (f, lines)
            break
        if f.name == known_log:
            best = best or (f, lines)
    if best is None:
        return {"every_min": every, "last": None, "next": None, "running_since": begun, "errors": False}
    return from_log(best[1], best[0].stat().st_mtime, source, every, begun)


_tasks: dict = {"at": 0.0, "items": []}


def windows_tasks(max_age: float = 240) -> list[dict]:
    """Scheduled tasks named "SOCA-FM *": ingest command and schedule."""
    if sys.platform != "win32":
        return []
    if time.time() - _tasks["at"] < max_age:
        return _tasks["items"]
    ps = (
        "$e={param($d) if($d -and $d.Year -gt 2000){[DateTimeOffset]::new($d).ToUnixTimeSeconds()}};"
        "@(Get-ScheduledTask -TaskName 'SOCA-FM *' -ErrorAction SilentlyContinue | ForEach-Object {"
        "$i=$_ | Get-ScheduledTaskInfo; [pscustomobject]@{name=$_.TaskName; state=[string]$_.State;"
        "args=($_.Actions | ForEach-Object {$_.Arguments}) -join ' '; days=($_.Triggers | ForEach-Object {$_.DaysInterval} | Select-Object -First 1);"
        "last=(& $e $i.LastRunTime); next=(& $e $i.NextRunTime); result=$i.LastTaskResult}}) | ConvertTo-Json -Compress"
    )
    try:
        raw = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60
        ).stdout
        js = json.loads(raw or "[]")
        _tasks["items"] = [t for t in map(_task, js if isinstance(js, list) else [js]) if t]
    except Exception as e:  # keep the previous answer
        log.warning("scheduled tasks not read: %s", e)
    _tasks["at"] = time.time()
    return _tasks["items"]


def _task(t: dict) -> dict | None:
    m = re.search(r"-m soca_fm\.ingest (.+?)\s*(?:\d?>|&|$)", t.get("args") or "")
    if not m:
        return None
    running = t.get("state") == "Running"
    return {
        "command": " ".join(m.group(1).split()),
        "task": t["name"],
        "enabled": t.get("state") != "Disabled",
        "schedule": {
            "every_min": t["days"] * 1440 if t.get("days") else None,
            "last": t.get("last"),
            "next": t.get("next"),
            "running_since": t.get("last") if running else None,
            # 0x41301 running, 0x41303 not yet run
            "errors": not running and t.get("result") not in (0, 267009, 267011, None),
        },
    }
