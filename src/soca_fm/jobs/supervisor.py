"""Start what is due, restart what died, resume unfinished downloads, report problems. One process per machine.

The state is rebuilt from files after every start: data/jobs/state.json (decisions) and the run
records of the jobs. Jobs outlive the supervisor, so restarting it does not interrupt them.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import common as C
from .alerts import Alerts
from .machine import Machine
from .pull_backup import period
from .services import slug, BROKEN, Service, lanes, services

TICK_S = 15
PLAN_MIN = 30
MEANS_DAYS = 7  # the means of late values may stand still so long
RETRY_MIN = (5, 15, 60)  # an "every" job after 1, 2, 3+ failures (never later than its period)
STALL_WAIT_H = (0.5, 1, 6, 24, 72)  # a download after n attempts that got no further
CRASHES = 4  # restarts within an hour that count as "keeps crashing"
MIN_FREE_GB = 50
SITE = C.setting("SOCA_FM_SITE_URL").rstrip("/")  # the public site; empty: nothing asks it, mails carry no link
CLOCK_URLS = ("https://www.cloudflare.com", "https://www.google.com", "https://www.arnes.si")
CLOCK_EVERY_S = 3600
CLOCK_WARN_S, CLOCK_CRIT_S = 30, 120
LAG_EVERY_S, LAG_MIN = 60, 15  # notices that wait for the loader longer than 15 min are a problem
TAKE_OVER = 1.5  # atena collects a feed sentinel has no values of for this many periods (D-116),
TAKE_OVER_S = 45 * 60  # and for no less than this: one late file of a quick feed must not make both machines ask
BLIND = 4  # asked so often (~8 minutes) without learning what sentinel has: all feeds
COUNT_EVERY_S = 3600
COUNT_WARN, COUNT_CRIT = 0.7, 0.9  # how much of the numbers a column has room for are given out
DB_EVERY_S, DB_FAILS = 60, 3  # the database is asked once a minute; three silent minutes are a problem
log = logging.getLogger("soca_fm.jobs")


# ------------------------------------------------------------------ judging
def clock_offset(urls=CLOCK_URLS, timeout: float = 10) -> float | None:
    """Seconds this machine's clock is ahead of a web server's Date header; None if nobody answers.

    The header has whole seconds and the request takes time, so only offsets of many seconds mean anything."""
    from email.utils import parsedate_to_datetime

    for url in urls:
        try:
            t0 = time.time()
            with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=timeout) as r:
                theirs = parsedate_to_datetime(r.headers["Date"]).timestamp()
            return (t0 + time.time()) / 2 - theirs
        except Exception:
            continue
    return None


def clock_problem(offset: float | None) -> dict[str, dict]:
    if offset is None or abs(offset) < CLOCK_WARN_S:
        return {}
    return {
        "clock": {
            "level": "critical" if abs(offset) >= CLOCK_CRIT_S else "warning",
            "title": f"The clock is {abs(offset):.0f} s {'ahead' if offset > 0 else 'behind'}",
            "text": "Readings stamped with the time of this machine are off by as much. "
            "The clock is not corrected from here.",
        }
    }


def database_problem(url: str, timeout: int = 5) -> str | None:
    """None if the database answers ``SELECT 1``, else why not (without addresses or names)."""
    try:
        import psycopg  # only the machine with a database has it
    except ImportError:
        return "the psycopg package is not installed"
    try:
        with psycopg.connect(url, connect_timeout=timeout) as conn:
            conn.execute("SELECT 1")
        return None
    except (psycopg.Error, OSError) as e:
        text = str(e).lower()
        why = (
            "refused"
            if "refused" in text
            else "timed out"
            if "timeout" in text or "timed out" in text
            else "not allowed in"
            if "authentication" in text or "password" in text
            else ""
        )
        return f"{type(e).__name__}{': ' + why if why else ''}"


# Every counter that belongs to a column, against the largest number the counter and the column's type allow.
_COUNTERS = """
SELECT t.relname || '.' || a.attname,
       CASE WHEN has_sequence_privilege(s.oid, 'SELECT') THEN coalesce(pg_sequence_last_value(s.oid), 0) END,
       least(q.seqmax, CASE a.atttypid WHEN 'smallint'::regtype THEN 32767 WHEN 'integer'::regtype THEN 2147483647
                                       ELSE q.seqmax END)
  FROM pg_class s
  JOIN pg_sequence q ON q.seqrelid = s.oid
  JOIN pg_depend d ON d.objid = s.oid AND d.classid = 'pg_class'::regclass AND d.refclassid = 'pg_class'::regclass
                  AND d.refobjsubid > 0 AND d.deptype IN ('a', 'i')
  JOIN pg_class t ON t.oid = d.refobjid
  JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = d.refobjsubid
 WHERE s.relnamespace = current_schema()::regnamespace
 ORDER BY 1
"""


def counters(url: str, timeout: int = 5) -> list[tuple[str, int | None, int]] | None:
    """(table.column, the last number given or None if we may not read it, the largest there is).
    None when the database does not answer: that is another check's to say."""
    try:
        import psycopg

        with psycopg.connect(url, connect_timeout=timeout) as conn:
            return conn.execute(_COUNTERS).fetchall()
    except (ImportError, psycopg.Error, OSError) as e:
        log.warning("the counters of the database could not be read: %s", type(e).__name__)
        return None


def counter_problem(found: list[tuple[str, int | None, int]]) -> dict[str, dict]:
    """A counter at its end stops every insert into its table, so it is said in time."""
    if hidden := [name for name, last, _ in found if last is None]:
        return {
            "counters": {
                "level": "warning",
                "title": "The counters of the database cannot be read",
                "text": f"No right to read {len(hidden)} of {len(found)}: the migration that gives it has not run.",
            }
        }
    full = sorted(((last or 0) / top, name, last, top) for name, last, top in found)[::-1]
    full = [x for x in full if x[0] >= COUNT_WARN]
    if not full:
        return {}
    return {
        "counters": {
            "level": "critical" if full[0][0] >= COUNT_CRIT else "warning",
            "title": f"The numbers of {full[0][1]} are running out",
            "text": "; ".join(f"{name}: {last:,} of {top:,} ({share:.0%})" for share, name, last, top in full)
            + ". When they are used up, nothing new can be written to the table.",
        }
    }


WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def next_slot(at: str, after: float) -> float:
    """The first local time ``at`` later than ``after``: "01:30" of any day, "Thu 03:10", or "3 13:00" (the 3rd)."""
    day, _, clock = at.rpartition(" ")
    h, m = map(int, clock.split(":"))
    t = dt.datetime.fromtimestamp(after).replace(hour=h, minute=m, second=0, microsecond=0)
    for i in range(64):
        d = t + dt.timedelta(days=i)
        if day in ("", WEEKDAYS[d.weekday()], str(d.day)) and d.timestamp() > after:
            return d.timestamp()
    raise ValueError(f"no such time: {at!r}")


def next_due(s: Service, j: dict, now: float) -> float:
    """When an "every" job runs next."""
    if s.at and "last_start" not in j:  # never run: it waits for its hour, others start at once
        return next_slot(s.at, j.get("known", now))
    if not j.get("last_start"):
        return now
    if j.get("fails"):
        wait = min(s.every, RETRY_MIN[min(j["fails"], len(RETRY_MIN)) - 1])
        return (j.get("last_end") or j["last_start"]) + wait * 60
    if s.at:  # half a period on: a run that came late, or by hand, does not bring the next one the same night;
        # of a period of several months all but 15 days, as its day comes every month
        return next_slot(s.at, j["last_start"] + max(s.every * 30, s.every * 60 - 15 * 86400))
    return j["last_start"] + s.every * 60


def run_ok(r: dict) -> bool:
    """A run is good if it ended well, and did not log errors without writing anything."""
    return r.get("exit") == 0 and not (r.get("errors") and not r.get("writes"))


def left(d: dict) -> int | None:
    """Chunks a download still has to get; 0 = nothing to do, None = unknown, run it."""
    p = d.get("plan")
    if p and "total" in p:
        return max(0, p["total"] - p["done"] - p["open"])
    return 0 if d.get("finished") else None


def problems(s: Service, j: dict, now: float, since: float) -> dict[str, dict]:
    """Problems of one service; the time before ``since`` (start of supervision) does not count."""
    if j.get("paused"):
        return {}
    out, stale = {}, {}
    for feed, limit in s.feeds.items():
        last = max(j.get("feeds", {}).get(feed, 0), since)
        if now - last > limit * 60:
            stale[feed] = now - last
    err = f" Last error: {j['last_error']}" if j.get("last_error") else ""
    if stale:
        names = ", ".join(sorted(stale)[:6]) + (" …" if len(stale) > 6 else "")
        out[f"stale:{s.name}"] = {
            "level": "critical" if s.critical else "warning",
            "job": s.name,
            "title": f"{s.name}: no new data in {len(stale)} of {len(s.feeds)} feeds",
            "text": f"{names}: nothing for {max(stale.values()) / 60:.0f} min.{err}",
        }
    if s.kind == "every" and not stale:
        quiet = now - max(j.get("last_ok") or 0, j.get("known") or 0, since)
        if quiet > s.max_late * 60:
            out[f"late:{s.name}"] = {
                "level": "critical" if s.critical or quiet > 3 * s.max_late * 60 else "warning",
                "job": s.name,
                "title": f"{s.name}: no successful run for {quiet / 3600:.0f} h",
                "text": f"Planned every {s.every / 60:g} h, {j.get('fails', 0)} failed runs in a row.{err}",
            }
    recent = [t for t in j.get("restarts", []) if now - t < 3600]
    if len(recent) >= CRASHES:
        out[f"crash:{s.name}"] = {
            "level": "critical",
            "job": s.name,
            "title": f"{s.name}: keeps crashing",
            "text": f"{len(recent)} restarts in the last hour.{err}",
        }
    return out


def loader_lag(now: float) -> tuple[int, float]:
    """(notices that wait in the outbox, age of the oldest in seconds). The name of a notice begins with its time."""
    n, oldest = 0, now
    try:
        with os.scandir(C.DATA_DIR / "outbox") as it:
            for e in it:
                if not e.name.endswith(".json"):
                    continue
                try:
                    t = dt.datetime.strptime(e.name[:15], "%Y%m%dT%H%M%S").replace(tzinfo=dt.timezone.utc).timestamp()
                except ValueError:
                    continue
                n, oldest = n + 1, min(oldest, t)
    except OSError:
        return 0, 0.0
    return n, max(0.0, now - oldest)


def silent_feeds(ages: dict, paused: list) -> dict[str, list[str]] | None:
    """{service: feeds} atena has to collect, judged by how long ago sentinel last stored values of each.
    None: sentinel does not say it of every service atena stands by for."""
    out = {}
    for s in services("atena"):
        if "standby" not in s.on.split(",") or s.name in paused:
            continue
        have = ages.get(s.name)
        if not isinstance(have, dict):
            return None
        limit = {f: max(TAKE_OVER_S, TAKE_OVER * period(f"{s.name}/_polls/{f}")) for f in s.feeds}
        silent = [f for f in s.feeds if have.get(f) is None or have[f] > limit[f]]
        if silent:
            out[s.name] = silent
    return out


def sentinel_says(site: str) -> tuple[float | None, dict[str, list[str]] | None]:
    """(seconds since sentinel's supervisor gave a sign of life, the feeds it is not getting), from its web site.

    Asked of the API first (``/api/v1/ready``, which says it also with status 503, when only the
    database is down), then of the old site's ``/api/jobs``, which knows nothing of the feeds
    (None). Raises when the site does not answer at all."""
    try:
        try:
            with urllib.request.urlopen(site + "/api/v1/ready", timeout=30) as r:
                body = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code != 503:
                raise
            body = json.loads(e.read().decode("utf-8"))
        if "supervisor_age_s" in body:
            return body["supervisor_age_s"], silent_feeds(body.get("feeds_age_s") or {}, body.get("feeds_paused") or [])
    except (urllib.error.HTTPError, ValueError, AttributeError, TypeError):
        pass  # no API there, or an older one: the old address
    with urllib.request.urlopen(site + "/api/jobs", timeout=30) as r:
        return json.loads(r.read().decode("utf-8")).get("age_s"), None


class Supervisor:
    def __init__(self, role: str | None = None):
        self.role = role or C.role()
        for d in (C.RUNS, C.CONTROL, C.LOGS):
            d.mkdir(parents=True, exist_ok=True)
        old = C.read_json(C.STATE, {}) or {}
        self.jobs: dict[str, dict] = old.get("jobs", {})
        self.down: dict[str, dict] = old.get("downloads", {})
        self.alerts = Alerts(old.get("alerts"))
        self.started = time.time()
        self.since = old.get("since") or self.started
        self.procs: dict[str, subprocess.Popen] = {}
        self.plan: dict = C.read_json(C.JOBS / "plan.json", {}) or {}
        self.plan_proc, self.plan_at = None, 0.0
        self.rows, self.rows_at = [], 0.0
        self.peer: dict = old.get("peer") or {}
        self.peer_at = self.web_at = 0.0
        self.web_fails, self.free_gb = 0, None
        self.db_at, self.db_fails, self.db_why = 0.0, 0, None
        self.lag_at, self.lag = 0.0, (0, 0.0)
        self.count_at, self.counts = 0.0, {}
        self.clock_at, self.clock = 0.0, None
        self.boot = C.booted()
        self.machine = Machine()
        if old.get("boot") and self.boot - old["boot"] > 300:
            gap = (self.started - (old.get("at") or self.started)) / 60
            self.alerts.note(
                f"{socket.gethostname()} was restarted at {dt.datetime.fromtimestamp(self.boot):%d %b %H:%M}; "
                f"the jobs stood still for about {gap:.0f} min and are running again."
            )
            self.since = self.started  # feeds get their normal time to come back

    # -------------------------------------------------------------- processes
    def look(self, max_age: float = 60) -> None:
        if time.time() - self.rows_at > max_age:
            self.rows, self.rows_at = (
                [r for r in C.listing() if "soca_fm" in r[1] and "soca_fm.jobs.child" not in r[1]],
                time.time(),
            )

    def by_hand(self, args: str) -> int | None:
        """pid of a process running the same command outside the supervisor."""
        self.look()
        base = args.split(" --loop")[0]
        for pid, cl in self.rows:
            if cl.endswith((" " + args, " " + base)) or f" {base} --loop" in cl or f" {base} --repeat-minutes" in cl:
                return pid
        return None

    def lane_by_hand(self, cmds: list[str]) -> bool:
        """A lane of the former ``bulk`` command, started by hand before plan 09 and still working: its
        process carries the list of commands. Nothing starts such a process any more."""
        return any("### exit" in cl and f"'{c}'" in cl for _, cl in self.rows for c in cmds)

    def start(self, job: str, args: str) -> None:
        """Start a job in its own process group, writing to data/logs/<job>.log."""
        path = C.LOGS / f"{job}.log"
        if path.exists() and path.stat().st_size > 50e6:
            try:
                path.replace(path.with_suffix(".old"))
            except OSError:
                pass
        # Windows: no window, own group, outside the scheduled task's job object (else they would end together)
        flags = [0x09000200, 0x08000200] if os.name == "nt" else [0]
        cmd = [sys.executable, "-X", "utf8", "-m", "soca_fm.jobs.child", "--job", job, *args.split()]
        with path.open("ab") as f:
            for n, flag in enumerate(flags):
                try:
                    p = subprocess.Popen(
                        cmd,
                        stdout=f,
                        stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL,
                        cwd=str(C.PROJECT_ROOT),
                        env={**os.environ, "PYTHONUNBUFFERED": "1"},
                        creationflags=flag,
                        start_new_session=os.name != "nt",
                    )
                    break
                except PermissionError:
                    if n == len(flags) - 1:
                        raise
        self.procs[job] = p  # kept so that finished children are reaped
        log.info("started %s (pid %d)", job, p.pid)

    def stop(self, name: str, j: dict) -> None:
        log.info("stopping %s (pid %s)", name, j.get("pid"))
        if j.get("pid"):
            C.kill(j["pid"])
        j.update(state="idle", pid=None, last_end=time.time(), last_start=None)

    def follow(self, name: str, j: dict, now: float) -> bool:
        """Read the job's run record into ``j``; True while it runs."""
        p = self.procs.get(name)
        if p is not None and p.poll() is not None:
            self.procs.pop(name)
        r = C.read_json(C.RUNS / f"{name}.json") or {}
        begun, running = j.get("last_start"), j.get("state") == "running"
        if not r or (begun and r["started"] < begun - 5):  # no record of the current run yet
            if running and now - begun > 180:
                self.ended(name, j, {"exit": 1, "errors": 1, "last_error": "did not start"}, now)
            return j.get("state") == "running"
        j["feeds"] = {**j.get("feeds", {}), **r.get("feeds", {})}
        j.update(errors=r["errors"], writes=r["writes"], rows=r["rows"])
        j["last_write"] = r.get("last_write") or j.get("last_write")
        # an error is history once data was written after it
        j["last_error"] = r["last_error"] if r["errors"] and r["last_error_at"] > (r["last_write"] or 0) - 60 else None
        if r["finished"]:
            if j.get("ended") != r["finished"]:
                self.ended(name, j, r, r["finished"])
            return False
        if C.alive(r["pid"], r["born"]):
            j.update(state="running", pid=r["pid"], last_start=begun or r["started"])
            return True
        if running:  # gone without a word: machine restarted or killed
            self.ended(name, j, {**r, "exit": None}, now)
        return False

    @staticmethod
    def ended(name: str, j: dict, r: dict, at: float) -> None:
        ok = run_ok(r)
        j.update(state="idle", last_end=at, ended=r.get("finished"), last_exit=r.get("exit"), pid=None)
        if not ok:
            j["last_error"] = r.get("last_error") or (
                "the process disappeared" if r.get("exit") is None else f"exit code {r['exit']}"
            )
        if ok:
            j["last_ok"], j["fails"] = at, 0
        elif r.get("exit") is None:
            j["last_start"] = None  # run it again at once
        else:
            j["fails"] = j.get("fails", 0) + 1
        log.log(
            logging.INFO if ok else logging.WARNING,
            "%s ended (exit %s, %s errors)",
            name,
            r.get("exit"),
            r.get("errors"),
        )

    # -------------------------------------------------------------- live services
    def waits_for_peer(self, s: Service) -> bool:
        return self.duty(s) is None

    def duty(self, s: Service) -> Service | None:
        """The service as this machine has to run it now. None: sentinel does it. On atena a standby
        service runs with the feeds sentinel gets no values of, and whole while that cannot be told."""
        if self.role == "sentinel" or "standby" not in s.on.split(",") or self.peer.get("blind", 0) >= BLIND:
            return s
        silent = (self.peer.get("silent") or {}).get(s.name) or []
        feeds = {f: limit for f, limit in s.feeds.items() if f in silent}
        if not feeds:
            return None
        return (
            s
            if len(feeds) == len(s.feeds)
            else dataclasses.replace(s, args=f"{s.args} --feeds {','.join(feeds)}", feeds=feeds)
        )

    def live(self, now: float) -> None:
        for s in services(self.role):
            j = self.jobs.setdefault(s.name, {"state": "idle", "fails": 0})
            if s.at:
                j.setdefault("known", now)
            running = self.follow(s.name, j, now)
            again = C.CONTROL / f"restart-{s.name}"
            if again.exists():
                again.unlink()
                if running:
                    self.stop(s.name, j)
                    running = False
                j["last_start"] = None
                j["asked"] = now  # not a crash
            j["paused"] = (C.CONTROL / f"pause-{s.name}").exists()
            duty = self.duty(s)
            j["standby"] = duty is None
            if duty is not None and self.role != "sentinel" and "standby" in s.on.split(","):
                if running and j.get("duty", s.args) != duty.args:  # other feeds than before
                    self.stop(s.name, j)
                    running, j["asked"] = False, now
                if j.get("duty") != duty.args:
                    log.info("%s: taking over from sentinel: %s", s.name, ", ".join(duty.feeds))
                    j["watched_from"] = j["asked"] = now
                j["duty"], s = duty.args, duty
                j["covers"] = list(duty.feeds)  # for the operators' page: judged by these alone
            elif duty is None:
                j.pop("covers", None)
                if j.pop("duty", None):
                    log.info("%s: sentinel has its feeds again", s.name)
            if j["paused"] or j["standby"]:
                if running:
                    self.stop(s.name, j)
                j["next"] = None
                continue
            if running:
                if s.kind == "every" and j.get("pid") and now - j["last_start"] > s.timeout * 60:
                    log.error("%s: stuck for %.0f min, stopping it", s.name, (now - j["last_start"]) / 60)
                    C.kill(j["pid"])
                    j.update(
                        state="idle",
                        last_start=now,
                        last_end=now,
                        pid=None,
                        fails=j.get("fails", 0) + 1,
                        last_error=f"stopped after {s.timeout:.0f} min",
                    )
                j["next"] = (j.get("last_write") or j["last_start"]) + s.every * 60 if s.kind == "loop" else None
                continue
            recent = [t for t in j.get("restarts", []) if now - t < 3600]
            if s.kind == "loop":  # at once, but slower when it keeps crashing
                due = recent[-1] + 600 if len(recent) >= CRASHES else now
            else:
                due = next_due(s, j, now)
            j["next"] = due
            if now < due:
                j["state"] = "idle"
                continue
            pid = self.by_hand(s.args)
            if pid:  # started by hand: let it work, do not double it
                j.update(state="by hand", pid=pid)
                continue
            if s.kind == "loop" and j.get("watched_from") and now - j.get("asked", 0) > 60:
                j["restarts"] = recent + [now]
            j.setdefault("watched_from", now)
            j.update(last_start=now, state="running", pid=None, next=None)
            self.start(s.name, s.args)

    # -------------------------------------------------------------- one-off downloads
    def replan(self, now: float) -> None:
        if self.plan_proc and self.plan_proc.poll() is not None:
            self.plan_proc = None
            self.plan = C.read_json(C.JOBS / "plan.json", {}) or {}
        if self.plan_proc is None and now - max(self.plan.get("at", 0), self.plan_at) > PLAN_MIN * 60:
            self.plan_at = now
            with (C.LOGS / "jobs_plan.log").open("wb") as f:
                self.plan_proc = subprocess.Popen(
                    [sys.executable, "-X", "utf8", "-m", "soca_fm.jobs.plan"],
                    stdout=f,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    cwd=str(C.PROJECT_ROOT),
                    creationflags=0x08000000 if os.name == "nt" else 0,
                )

    def downloads(self, now: float) -> None:
        """Each lane works through its commands one at a time, again and again until done. One that is paused by
        its own name (``pause-dl_...``) is passed over, also when all others go on; its queue does not wait for it."""
        self.replan(now)
        if not self.plan.get("commands"):
            return
        everything, known = (C.CONTROL / "pause-downloads").exists(), set()
        for key, cmds in lanes().items():
            self.look()
            busy = self.lane_by_hand(cmds)
            todo = []
            for c in cmds:
                known.add(c)
                d = self.down.setdefault(c, {"state": "idle"})
                d.update(lane=key, job=slug(c), plan=self.plan["commands"].get(c), next=None)
                d["paused_alone"] = (C.CONTROL / f"pause-{d['job']}").exists()
                paused = everything or d["paused_alone"]
                if d.get("last_start") and self.follow(d["job"], d, now):
                    if paused:
                        self.stop(d["job"], d)
                    busy = True
                elif self.by_hand("soca_fm.ingest " + c):
                    d["state"], busy = "by hand", True
                else:
                    todo.append((c, d, paused))
            for c, d, paused in todo:
                if d.get("last_end") and d.get("judged") != d["last_end"]:
                    self.judge(d)
                if left(d) == 0:
                    d.update(state="complete", stalls=0)
                elif paused:
                    d["state"] = "paused"
                elif (d.get("not_before") or 0) > now:
                    d.update(state="waiting", next=d["not_before"])
                elif busy:
                    d["state"] = "queued"
                else:
                    d.update(last_start=now, state="running", pid=None)
                    self.start(d["job"], "soca_fm.ingest " + c)
                    busy = True
        for c in set(self.down) - known:  # taken out of the code: its process ends too, also one that waits
            d = self.down.pop(c)
            if d.get("last_start") and self.follow(slug(c), d, now):
                self.stop(slug(c), d)

    @staticmethod
    def judge(d: dict) -> None:
        """After a run: wait longer each time it got no further (quota used up, provider down)."""
        d["judged"] = d["last_end"]
        if d.get("last_start") is None:  # interrupted: go on at once
            d["not_before"] = 0
            return
        planned = d.get("plan") and "total" in d["plan"]
        if not planned and d.get("last_exit") == 0 and not d.get("last_error"):
            d["finished"] = True
            return
        d["stalls"] = 0 if d.get("writes") else d.get("stalls", 0) + 1
        d["not_before"] = d["last_end"] + STALL_WAIT_H[min(d["stalls"], len(STALL_WAIT_H) - 1)] * 3600

    # -------------------------------------------------------------- surroundings
    def surroundings(self, now: float) -> dict[str, dict]:
        out = {}
        self.free_gb = round(shutil.disk_usage(str(C.DATA_DIR)).free / 1e9, 1)
        if self.free_gb < MIN_FREE_GB:
            out["disk"] = {
                "level": "critical",
                "title": f"Disk almost full: {self.free_gb:.0f} GB left",
                "text": f"Downloads need at least {MIN_FREE_GB} GB.",
            }
        if now - self.clock_at > CLOCK_EVERY_S:
            self.clock_at, self.clock = now, clock_offset()
        out.update(clock_problem(self.clock))
        if self.role == "sentinel":
            out.update(self.check_web(now))
            out.update(self.check_database(now))
            if "database" not in out:
                out.update(self.check_loader(now))
                out.update(self.check_counters(now))
                out.update(means_problem(now))
            out.update(self.check_atena(now))
            out.update(arso_route(now))
        else:
            if now - self.peer_at > 120:
                self.peer_at = now
                self.ask_sentinel(now)
            if not self.peer.get("ok", True):
                out["peer"] = {
                    "level": "critical",
                    "title": "sentinel is down",
                    "text": f"{self.peer.get('why')}. atena collects the current-data feeds meanwhile.",
                }
        return out

    def check_web(self, now: float) -> dict:
        if now - self.web_at > 60:
            self.web_at = now
            try:
                with urllib.request.urlopen("http://127.0.0.1/api/alerts", timeout=20) as r:
                    self.web_fails = 0 if r.status == 200 else self.web_fails + 1
            except Exception:
                self.web_fails += 1
            if self.web_fails and self.web_fails % 10 == 0:  # alive but not answering
                (C.CONTROL / "restart-dashboard").touch()
        if self.web_fails < 5:
            return {}
        return {
            "web": {
                "level": "critical",
                "title": "The web site does not answer",
                "text": f"{self.web_fails} failed checks in a row; it is restarted after every 10.",
            }
        }

    def check_database(self, now: float) -> dict:
        url = C.setting("SOCA_FM_DATABASE_URL")
        if not url:  # this installation has no database
            return {}
        if now - self.db_at > DB_EVERY_S:
            self.db_at, self.db_why = now, database_problem(url)
            self.db_fails = self.db_fails + 1 if self.db_why else 0
        if self.db_fails < DB_FAILS:
            return {}
        return {
            "database": {
                "level": "critical",
                "title": "The database does not answer",
                "text": f"{self.db_fails} failed checks in a row ({self.db_why}). Collection goes on; "
                "nothing is loaded into the store meanwhile.",
            }
        }

    def check_counters(self, now: float) -> dict:
        """Once an hour; when it cannot ask, what it found last stands."""
        url = C.setting("SOCA_FM_DATABASE_URL")
        if url and now - self.count_at > COUNT_EVERY_S:
            self.count_at, found = now, counters(url)
            if found is not None:
                self.counts = counter_problem(found)
        return self.counts if url else {}

    def check_loader(self, now: float) -> dict:
        """Notices that wait for the loader too long (plan 11, step 4): files are collected, the store falls behind."""
        if now - self.lag_at > LAG_EVERY_S:
            self.lag_at, self.lag = now, loader_lag(time.time())
        n, oldest = self.lag
        if oldest < LAG_MIN * 60:
            return {}
        return {
            "loader_lag": {
                "level": "critical" if oldest > 4 * LAG_MIN * 60 else "warning",
                "job": "loader",
                "title": f"The loader is {oldest / 60:.0f} min behind",
                "text": f"{n} notices of new files wait; the oldest for {oldest / 60:.0f} min. "
                "The files are safe; the database and the pages lag.",
            }
        }

    def check_atena(self, now: float) -> dict:
        b = C.read_json(C.JOBS / "backup.json")
        if not b:  # no backup set up yet
            self.peer = {}
            return {}
        seen = b.get("peer_at") or 0
        self.peer = {
            "name": "atena",
            "ok": now - seen < 5400,
            "seen": seen or None,
            "jobs": b.get("peer_jobs"),
            "pulled": b.get("pulled"),
            "pulled_at": b.get("pulled_at"),
        }
        if self.peer["ok"]:
            return {}
        when = f"Last sign of life {dt.datetime.fromtimestamp(seen):%d %b %H:%M}." if seen else "It never answered."
        return {
            "peer": {
                "level": "critical",
                "title": "The backup on atena is silent",
                "text": f"{when} sentinel itself keeps collecting.",
            }
        }

    def ask_sentinel(self, now: float) -> None:
        if not SITE:  # not told where the site is: it cannot be watched
            self.peer = {
                "name": "sentinel",
                "fails": 0,
                "why": "SOCA_FM_SITE_URL is not set",
                "ok": True,
                "seen": self.peer.get("seen"),
            }
            return
        why, silent = None, None
        try:
            age, silent = sentinel_says(SITE)  # its own clock: ours differs
            if age is None or age > 600:
                why = "The web site answers, but the job supervisor has stopped"
        except Exception as e:
            why = f"{SITE} does not answer ({type(e).__name__})"
        fails = 0 if why is None else self.peer.get("fails", 0) + 1
        self.peer = {
            "name": "sentinel",
            "fails": fails,
            "why": why,
            "ok": fails < 4,  # ~8 minutes
            # what to collect goes by the data alone; not told: as it was, and all feeds after a while
            "blind": 0 if silent is not None else self.peer.get("blind", 0) + 1,
            "silent": (self.peer.get("silent") or {}) if silent is None else silent,
            "seen": now if why is None else self.peer.get("seen"),
        }

    # -------------------------------------------------------------- main loop
    def tick(self) -> None:
        now = time.time()
        self.live(now)
        if self.role == "sentinel":
            self.downloads(now)
        found = self.surroundings(now)
        for module, why in BROKEN.items():  # its services are not in the list: nothing else would notice
            found[f"import:{module}"] = {
                "level": "critical",
                "job": module,
                "title": f"{module}: the connector cannot be loaded",
                "text": f"Whatever it runs is not scheduled. {C.clean(why)}",
            }
        for s in services(self.role):
            j = self.jobs[s.name]
            if j["standby"]:
                j["health"] = "ok"
                j["watched_from"] = now  # its limits count from the moment it takes over
                continue
            p = problems(self.duty(s) or s, j, now, max(self.since, j.get("watched_from") or 0))
            j["health"] = "critical" if any(x["level"] == "critical" for x in p.values()) else "warning" if p else "ok"
            found.update(p)
        for c, d in self.down.items():
            if d["state"] == "waiting" and d.get("stalls", 0) >= 3:
                found[f"download:{c}"] = {
                    "level": "warning",
                    "job": d["job"],
                    "title": f"{c[:70]}: no progress in {d['stalls']} attempts",
                    "text": f"Next attempt {dt.datetime.fromtimestamp(d['not_before']):%d %b %H:%M}."
                    + (f" Last error: {d['last_error']}" if d.get("last_error") else ""),
                }
        self.alerts.update(found)
        self.save(now)
        try:  # for the operators' page; never a reason to stop
            self.machine.update(now, self.jobs, background=True)
        except Exception:
            log.exception("machine record not written")
        self.alerts.mail(SITE + "/jobs/" if SITE else "")

    def save(self, now: float) -> None:
        info = {
            s.name: {
                "kind": s.kind,
                "every": s.every,
                "title": s.title,
                "critical": s.critical,
                "group": s.group,
                "command": s.command,
                "limits": s.feeds,
                "on": s.on,
            }
            for s in services(self.role)
        }
        C.write_json(
            C.STATE,
            {
                "at": now,
                "host": socket.gethostname(),
                "role": self.role,
                "pid": os.getpid(),
                "started": self.started,
                "since": self.since,
                "boot": self.boot,
                "free_gb": self.free_gb,
                "clock_offset_s": self.clock,
                "services": info,
                "jobs": {k: self.jobs[k] for k in info},
                "downloads": self.down,
                "alerts": self.alerts.dump(),
                "peer": self.peer,
            },
        )


def means_problem(now: float) -> dict[str, dict]:
    """The means of late values stand still (``store/stale.py``). Work that is left for the next nights is none."""
    r = C.read_json(C.JOBS / "means.json") or {}
    if not r.get("changed") and not (r.get("left") and now - r["moved"] > MEANS_DAYS * 86400):
        return {}
    text = r["why"] if r.get("changed") else f"{r['left']} months wait: {r['why']}."
    return {
        "stale_means": {
            "level": "warning",
            "job": "stale_means",
            "title": "The means of values that came late are not made",
            "text": f"{text} The values themselves are stored; charts by hour and day lack them.",
        }
    }


def arso_route(now: float) -> dict[str, dict]:
    """How sentinel reaches ARSO (ingest/_arso_net.py): directly, or through the ssh tunnel to atena."""
    from ..ingest import _arso_net as net
    from ..ingest._arso_calm import Calm

    try:
        st = net.load_state()
    except Exception:
        return {}
    out, host = {}, (net.HOST or "atena").split("@")[-1]
    ok, failed = st.get("tunnel_ok") or 0, st.get("tunnel_failed") or 0
    if failed > ok and now - failed < 6 * 3600:
        out["arso_tunnel"] = {
            "level": "critical",
            "job": "arso_live",
            "title": f"The ssh tunnel to {host} is down",
            "text": f"ARSO does not answer sentinel directly, so nothing from ARSO comes in. "
            f"Last try {dt.datetime.fromtimestamp(failed):%d %b %H:%M}: {st.get('tunnel_error') or ''}",
        }
    via = [h for h, until in (st.get("via") or {}).items() if until > now]
    if via:
        out["arso_direct"] = {
            "level": "warning",
            "job": "arso_live",
            "title": "ARSO does not answer sentinel directly",
            "text": f"Requests to {', '.join(sorted(via))} go through the ssh tunnel to {host}"
            + (
                f", last direct try {dt.datetime.fromtimestamp(st['direct_failed']):%d %b %H:%M}"
                if st.get("direct_failed")
                else ""
            )
            + ". A firewall between sentinel and ARSO?",
        }
    if (st.get("paused_until") or 0) > now:
        out["arso_paused"] = {
            "level": "warning",
            "job": "arso_live",
            "title": "Requests to ARSO are paused",
            "text": f"Until {dt.datetime.fromtimestamp(st['paused_until']):%d %b %H:%M}: {st.get('reason') or ''}",
        }
    if stopped := Calm("").load()["stopped"]:
        out["arso_archive"] = {
            "level": "warning",
            "job": "arso_meteo_main",
            "title": "ARSO's weather archive is stopped",
            "text": f"ARSO refused a request on {dt.datetime.fromtimestamp(stopped['at']):%d %b %H:%M}: {stopped['why']}. "
            "Nothing is asked until a person lets it go on: python -m soca_fm.ingest._arso_calm resume",
        }
    return out


def lock():
    """Held while the supervisor lives; None if another one holds it."""
    C.JOBS.mkdir(parents=True, exist_ok=True)
    f = open(C.JOBS / "supervisor.lock", "a+b")
    try:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


def code_version() -> float:
    """Changes when the scheduler's own code or a connector does (git pull): the connectors declare
    what runs. Starting again does not touch the jobs; they outlive the supervisor."""
    here = Path(__file__).parent
    return max(f.stat().st_mtime for f in [*here.glob("*.py"), *(here.parent / "ingest").glob("*.py")])


def run() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    held = lock()
    if held is None:
        return 0
    sup, version = Supervisor(), code_version()
    log.info("supervisor started on %s as %s (pid %d)", socket.gethostname(), sup.role, os.getpid())
    while True:
        try:
            sup.tick()
        except Exception:
            log.exception("tick failed")
        time.sleep(TICK_S)
        reload = C.CONTROL / "reload"
        if reload.exists() or code_version() != version:
            if reload.exists():
                reload.unlink()
            log.info("starting again with the current code")
            return 3
