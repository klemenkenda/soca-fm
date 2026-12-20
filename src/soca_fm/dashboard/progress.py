"""What is still to download: done/planned chunks per download command, state, rate and ETA.

Every command of the bulk profiles (plus any other running download) is planned with its
module's ``progress(args)`` (chunks done vs planned, read from the local archive). Running
commands come from the process list; queued ones from lane logs whose lane manager is alive.
Progress samples persist in data/dashboard/progress_samples.json so rates survive restarts.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import time

from ..ingest.common import DATA_DIR

SAMPLES = DATA_DIR / "dashboard" / "progress_samples.json"
PROFILES_SHOWN = ("noauth", "credentials")
log = logging.getLogger("soca_fm.dashboard.progress")


def _norm(cmd: str) -> str:
    return " ".join(cmd.split())


def _has_data(source: str) -> bool:
    """The source's raw folder holds saved series (it ran at some point, maybe by hand)."""
    d = DATA_DIR / "raw" / source
    return d.is_dir() and any(f.suffix in (".parquet", ".gz", ".csv") for f in d.iterdir())


_MODS: dict = {}


def _modules() -> dict:
    """Ingest modules by their CLI name (NAME), as the ingest CLI discovers them."""
    if not _MODS:
        from ..ingest.cli import discover
        _MODS.update(discover())
    return _MODS


def plan(cmd: str) -> tuple[int, int] | None:
    """(done, total) for one ingest command, None if its module has no progress()."""
    parts = cmd.split()
    mod = _modules().get(parts[0])
    if mod is None:
        return None
    if hasattr(mod, "SPEC"):          # a connector on the contract (plan 09): its plan() says what is planned
        from ..ingest.cli import progress_of
        return progress_of(cmd)
    if not hasattr(mod, "progress"):
        return None
    p = argparse.ArgumentParser(add_help=False)
    mod.add_arguments(p)
    args, _ = p.parse_known_args(parts[1:])
    return mod.progress(args)


def lane_logs() -> dict[tuple[str, str], dict]:
    """Latest bulk log per (profile, lane): commands finished (with exit codes)."""
    from ..ingest.bulk import PROFILES
    out = {}
    logs = sorted((DATA_DIR / "logs").glob("bulk_*_*.log"), key=lambda f: f.stat().st_mtime)
    for prof, lanes in PROFILES.items():
        for lane in lanes:
            pat = re.compile(rf"bulk_{re.escape(prof)}_{re.escape(lane)}_\d{{8}}T\d{{4}}\.log$")
            mine = [f for f in logs if pat.match(f.name)]
            if not mine:
                continue
            exits = {}
            with open(mine[-1], encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    m = re.match(r"### exit (-?\d+) (.*)$", line.strip())
                    if m:
                        exits[_norm(m.group(2))] = int(m.group(1))
            out[(prof, lane)] = {"log": mine[-1].name, "exits": exits, "mtime": mine[-1].stat().st_mtime}
    return out


# ------------------------------------------------------------------ quota / limit detection
LIMITS = [  # (pattern, kind, human reason)
    (re.compile(r"Daily API request limit|daily (?:request )?(?:quota|limit)", re.I), "quota", "daily request quota used up"),
    (re.compile(r"ACCESS_INSUFFICIENT_PROCESSING_UNITS|processing units", re.I), "quota", "processing units used up"),
    (re.compile(r"quota", re.I), "quota", "quota reached"),
    (re.compile(r"\b429\b|Too Many Requests|rate.?limit", re.I), "rate", "rate limited (HTTP 429)"),
    (re.compile(r"\b401\b|Unauthori[sz]ed|token (?:signature )?expired|authentication failed", re.I), "auth",
     "not authorised (token expired or invalid)"),
    (re.compile(r"\b50[234]\b|Bad Gateway|Service Unavailable|Gateway Time-?out", re.I), "server", "server errors (HTTP 5xx)"),
]
_LINE = re.compile(r"^(\d\d:\d\d:\d\d) +(\w+) +(?:soca_fm\.ingest\.(\w+)|soca_fm\.ingest: \[(\w+)\])")
_WAIT = re.compile(r"waiting (\d+) ?s", re.I)


def _when(hms: str, mtime: float) -> float:
    """Log lines carry only HH:MM:SS: date them from the file's modification time."""
    import datetime as dt
    m = dt.datetime.fromtimestamp(mtime)
    t = dt.datetime.combine(m.date(), dt.time.fromisoformat(hms))
    if t > m + dt.timedelta(minutes=5):
        t -= dt.timedelta(days=1)
    return t.timestamp()


def log_limits(max_age_h: float = 24) -> dict[str, dict[str, dict]]:
    """{log file name: {source: limit}} where the source's newest line in that log is a limit message."""
    from .collect import _sanitize, _tail
    out: dict[str, dict[str, dict]] = {}
    now = time.time()
    for f in (DATA_DIR / "logs").glob("*.log"):
        try:
            mt = f.stat().st_mtime
        except OSError:
            continue
        if now - mt > max_age_h * 3600:
            continue
        last: dict[str, dict | None] = {}
        for line in _tail(f):
            m = _LINE.match(line)
            if not m:
                continue
            src = m.group(3) or m.group(4)
            hit = None
            if m.group(2) in ("WARNING", "ERROR"):
                for rx, kind, reason in LIMITS:
                    if rx.search(line):
                        at = _when(m.group(1), mt)
                        w = _WAIT.search(line)
                        msg = re.sub(r"https?://\S+", "<url>", _sanitize(line[len(m.group(0)):].strip(" :")))
                        hit = {"kind": kind, "reason": reason, "message": msg[:200], "at": at,
                               "resume_at": at + int(w.group(1)) if w else None, "log": f.name}
                        break
            last[src] = hit
        hits = {s: h for s, h in last.items() if h}
        if hits:
            out[f.name] = hits
    return out


class Planner:
    def __init__(self):
        self.snapshot: dict | None = None
        self._scheduled = 0.0
        try:
            self.samples: dict[str, list] = json.loads(SAMPLES.read_text())
        except Exception:
            self.samples = {}

    def _rate(self, cmd: str, done: int, now: float) -> float | None:
        """Chunks per hour over the last ≤6 h of samples."""
        s = [x for x in self.samples.get(cmd, []) if now - x[0] < 24 * 3600]
        if not s or s[-1][1] != done or now - s[-1][0] > 600:
            s.append([now, done])
        self.samples[cmd] = s[-400:]
        recent = [x for x in s if now - x[0] <= 6 * 3600]
        if len(recent) < 2 or recent[-1][0] - recent[0][0] < 600:
            return None
        return (recent[-1][1] - recent[0][1]) / ((recent[-1][0] - recent[0][0]) / 3600)

    def refresh_schedules(self, max_age: float = 20) -> dict | None:
        """The snapshot with fresh last / next runs: a full plan can take minutes, the logs are quick to read."""
        snap = self.snapshot
        if not snap or time.time() - self._scheduled < max_age:
            return snap
        self._scheduled = time.time()
        from . import jobs, schedule
        state = jobs.C.read_json(jobs.C.STATE, {}) or {}
        logs = sorted((DATA_DIR / "logs").glob("*.log"), key=lambda f: f.stat().st_mtime, reverse=True)
        tasks = {t["task"]: t["schedule"] for t in schedule.windows_tasks()}
        for it in snap["items"]:
            if it["state"] != "live":
                continue
            try:
                if it.get("job"):
                    it["schedule"] = jobs.schedule_of(it["job"], state) or it.get("schedule")
                    continue
                it["schedule"] = (tasks.get(it["task"], it.get("schedule")) if it.get("task") else
                                  schedule.of_command(it.get("running_command") or it["command"], it["source"], logs,
                                                      it.get("log"), it.get("started")))
            except Exception as e:
                log.warning("schedule of %s: %s", it["command"], e)
        return snap

    def run(self, processes: list[dict]):
        from ..ingest.bulk import PROFILES
        now = time.time()
        running = {_norm(p["command"]): p for p in processes if p["kind"] == "download"}
        managers = [_norm(p["command"]) for p in processes if p["kind"] == "lane manager"]
        # commands that a live lane will still run; None = lane lists unknown (older collector)
        lane_cmds = None
        if any("lane_commands" in p for p in processes):
            lane_cmds = {c for p in processes for c in p.get("lane_commands", [])}
        lanes = lane_logs()
        limits = log_limits()
        by_source: dict[str, dict] = {}
        for hits in limits.values():
            for src, h in hits.items():
                if src not in by_source or h["at"] > by_source[src]["at"]:
                    by_source[src] = h
        items, seen = [], set()

        def manager_alive(prof, lane):
            for m in managers:
                mm = re.search(r"--profile\s+(\S+)", m)
                ml = re.search(r"--lanes\s+(\S+)", m)
                if mm and mm.group(1) == prof and (not ml or lane in ml.group(1).split(",")):
                    return True
            return False

        def running_as(cmd):
            """The running command for ``cmd``: exact, or the same command with extra flags
            (e.g. a standalone ``eles --loop-minutes 360`` serving the lane entry ``eles``)."""
            if cmd in running:
                return cmd
            return next((k for k in running if k.startswith(cmd + " ")), None)

        def add(cmd, prof=None, lane=None, state=None, exit_code=None):
            cmd = _norm(cmd)
            seen.add(cmd)
            live = running_as(cmd)
            if live:
                seen.add(live)
            it = {"command": cmd, "source": cmd.split()[0], "profile": prof, "lane": lane, "exit": exit_code}
            try:
                r = plan(cmd)
            except Exception as e:  # network hiccup, missing table, …
                r, it["error"] = None, f"{type(e).__name__}: {e}"[:200]
            if r:
                it["done"], it["total"] = r[0], r[1]
                it["open"] = r[2] if len(r) > 2 else 0
                rate = self._rate(cmd, r[0], now)
                it["rate_per_h"] = rate
                left = r[1] - r[0] - it["open"]
                it["eta_hours"] = (left / rate) if rate and rate > 0 and left > 0 else None
            if live:
                it["state"], it["pid"], it["started"] = "running", running[live]["pid"], running[live]["started"]
                it["running_command"] = live
                if running[live].get("wait"):    # alive, but queued behind another job or asleep
                    it["wait"] = running[live]["wait"]
                    it["state"] = it["wait"]["state"]
            elif state:
                it["state"] = state
            elif r and r[1] and r[0] + it["open"] >= r[1]:
                it["state"] = "complete"     # only still-open periods (current year, last days) remain
            elif r:
                it["state"] = "incomplete"
            elif exit_code is None and _has_data(it["source"]):
                it["state"], it["note"] = "finished", "ran outside its lane (data on disk)"
            else:
                it["state"] = "finished" if exit_code == 0 else ("failed" if exit_code else "not run")
            items.append(it)

        for prof in PROFILES_SHOWN:
            for lane, cmds in PROFILES[prof].items():
                info = lanes.get((prof, lane))
                alive = manager_alive(prof, lane)
                for c in cmds:
                    n = _norm(c)
                    ex = info["exits"].get(n) if info else None
                    queued = (alive and ex is None and running_as(n) is None
                              and (lane_cmds is None or n in lane_cmds))
                    add(c, prof, lane, "queued" if queued else None, ex)
        for cmd, p in running.items():   # downloads started outside the profiles (gee, pollers, …)
            if cmd not in seen:
                add(cmd, state=None)
        from . import schedule
        for t in schedule.windows_tasks():   # start, download and exit on a timetable: no process in between
            if t["command"] not in seen:
                add(t["command"], state="live" if t["enabled"] else "not run")
                items[-1].update(task=t["task"], schedule=t["schedule"])
                if t["enabled"]:
                    items[-1]["state"] = "live"

        def lane_info(it):
            """The lane log, unless the command now runs on its own (process newer than that log)."""
            info = lanes.get((it["profile"], it["lane"])) if it["lane"] else None
            if info and it.get("started"):
                try:
                    import datetime as dt
                    if dt.datetime.fromisoformat(str(it["started"])[:19]).timestamp() > info["mtime"]:
                        return None
                except ValueError:
                    pass
            return info

        for it in items:   # attach limits: the lane's own log, else the source's newest log line
            if it["state"] not in ("running", "live", "incomplete"):
                continue
            info = lane_info(it)
            h = limits.get(info["log"], {}).get(it["source"]) if info else None
            if it["state"] == "incomplete" or not info:   # stopped (or re-run elsewhere): newest message wins
                other = by_source.get(it["source"])
                if other and (not h or other["at"] > h["at"]):
                    h = other
            if h:
                it["limit"] = h
                it["state"] = "limited"
        # details: the log each unfinished command writes to, and its last lines
        from .collect import _sanitize, _tail
        src_log = {}
        for name, hits in limits.items():
            for s in hits:
                src_log.setdefault(s, name)
        all_logs = sorted((DATA_DIR / "logs").glob("*.log"), key=lambda f: f.stat().st_mtime, reverse=True)
        recent_logs = all_logs[:40]
        for it in items:
            if it["state"] in ("complete", "finished", "not run"):
                continue
            info = lane_info(it)
            logname = (it.get("limit") or {}).get("log") or (info["log"] if info else
                       (src_log.get(it["source"]) if it["state"] != "running" else None))
            if not logname:   # downloads started outside a lane: newest log that mentions it
                tag = (f"soca_fm.ingest.{it['source']}", f"[{it['source']}]")
                vals = [w for w in it["command"].split()[1:] if not w.startswith("-") and "," not in w]
                fallback = None
                for f in recent_logs:
                    tail = _tail(f, 16384)
                    if not any(any(x in l for x in tag) for l in tail):
                        continue
                    if not vals or any(v in l for v in vals for l in tail):
                        logname = f.name
                        break
                    fallback = fallback or f.name
                logname = logname or fallback
            if not logname:
                continue
            lines = [l for l in _tail(DATA_DIR / "logs" / logname, 32768) if l.strip()]
            mine = [l for l in lines if it["source"] in l or "### exit" in l] or lines
            it["log"] = logname
            it["recent"] = [re.sub(r"https?://\S+", "<url>", _sanitize(l))[:220] for l in mine[-6:]]
        for it in items:   # pollers loop forever: no 'remaining'
            cmd_live = it.get("running_command") or it["command"]
            if "--loop" in cmd_live or "--repeat-minutes" in cmd_live:
                it["state"] = "live" if cmd_live in running else it["state"]
                it.pop("eta_hours", None)
                if it["state"] == "live":
                    try:
                        it["schedule"] = schedule.of_command(cmd_live, it["source"], all_logs, it.get("log"), it.get("started"))
                    except Exception as e:
                        log.warning("schedule of %s: %s", it["command"], e)
        from . import jobs
        items = jobs.apply(items)        # the supervisor knows best what is live, queued or waiting
        try:
            SAMPLES.parent.mkdir(parents=True, exist_ok=True)
            SAMPLES.write_text(json.dumps(self.samples))
        except OSError:
            pass
        done = sum(i.get("done", 0) + i.get("open", 0) for i in items if i["state"] != "live")
        total = sum(i.get("total", 0) for i in items if i["state"] != "live")
        self.snapshot = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S"), "items": items,
                         "limits": {s: h for s, h in by_source.items()
                                    if any(i["source"] == s and i["state"] == "limited" for i in items)},
                         "done": done, "total": total, "seconds": round(time.time() - now, 1)}
        return self.snapshot
