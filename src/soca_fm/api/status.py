"""How the parts of the system are, for the first page: each with a state a person can read at a glance.

Nothing is judged here that is judged elsewhere. The scheduler decides whether a job is late, stuck
or crashing (``jobs/supervisor.py``) and the database keeps the record of its own work (averages,
compression); this module puts them under names, and leaves out what the caller may not see.

A visitor gets states and times. The scheduler's own words (its texts can hold commands and answers
of providers) are for operators only.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable, Iterable
from typing import Any

import psycopg
import psycopg_pool

from soca_fm import admins_only
from soca_fm.jobs import report
from soca_fm.store.queries import registry, system
from soca_fm.store.queries.access import Access

log = logging.getLogger(__name__)
Row = dict[str, Any]

# The parts of the system in the order data goes through them: name -> (stage, the scheduler's jobs of it).
COMPONENTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "loader": ("store", ("loader",)),
    "files": ("store", ("loader_reconcile",)),
    "registry": ("store", ("registry",)),
    "places": ("store", ("register_health", "register_stations", "register_plants")),
    "database": ("store", ()),
    "averages": ("store", ("stale_means",)),
    "compression": ("store", ()),
    "downloads": ("store", ()),
    "lake": ("store", ("lake",)),
    "rules": ("compute", ("rules",)),
    "messages": ("compute", ("notify",)),
    "forecast": ("compute", ("forecast",)),
    "events": ("compute", ("event_counts",)),
    "cerknica": ("compute", ("cerknica",)),
    "river_travel": ("compute", ("river_travel",)),
    "battery": ("compute", ("battery", "battery_solar")),
    "scenarios": ("compute", ("scenarios", "road_breaks")),
    "missing": ("compute", ("completeness", "completeness_night")),
    "assist": ("compute", ("assist",)),
    "chat": ("compute", ("chat",)),
    "training": ("compute", ("training_data",)),
    "site": ("serve", ("dashboard",)),
    "api": ("serve", ("api",)),
    "scheduler": ("serve", ()),
    "server": ("serve", ()),
    "backup": ("serve", ("backup", "pull_backup")),
    "peer": ("serve", ("peer_status",)),
    "other": ("serve", ()),  # a new service of the system, until somebody gives it a place
}
# Problems the scheduler finds that belong to no single job: component and the name of the part.
SURROUNDINGS = {
    "database": ("database", "answers"),
    "counters": ("database", "counters"),
    "loader_lag": ("loader", "lag"),
    "stale_means": ("averages", "late_values"),
    "web": ("site", "web"),
    "peer": ("peer", "peer"),
    "disk": ("server", "disk"),
    "clock": ("server", "clock"),
}
# Jobs that only the operators' page of jobs names: what they do is on trial and no visitor is told of it (D-173).
ON_TRIAL = ("forecast_trial",)
ORDER = ("ok", "off", "unknown", "warning", "critical")
SUPERVISOR_SILENT_S = 180  # it writes every 15 s


def worst(states: Iterable[str]) -> str:
    """The state that matters: a part nothing is known of does not hide a broken one."""
    return max(states, key=ORDER.index, default="unknown")


def _time(seconds: Any) -> dt.datetime | None:
    return dt.datetime.fromtimestamp(seconds, dt.UTC) if isinstance(seconds, int | float) and seconds > 0 else None


def _part(id: str, state: str, **more: Any) -> Row:
    return {
        "id": id,
        "state": state,
        "reason": None,
        "since": None,
        "last": None,
        "every_s": None,
        "detail": None,
        **more,
    }


def _problem(p: Row, ops: bool) -> Row:
    """What is wrong, as fields of a part: its kind for everybody, its text for operators."""
    return {
        "reason": str(p.get("key", "")).partition(":")[0],
        "since": _time(p.get("since")),
        "detail": ": ".join(str(x) for x in (p.get("title"), p.get("text")) if x) if ops else None,
    }


class Scheduler:
    """The scheduler's record, asked by job."""

    def __init__(self, snapshot: Row, ops: bool) -> None:
        self.ops = ops
        self.age = snapshot.get("age_s")
        self.alive = self.age is not None and self.age < SUPERVISOR_SILENT_S
        self.services: dict[str, Row] = snapshot.get("services") or {}
        self.jobs: dict[str, Row] = snapshot.get("jobs") or {}
        self.downloads: dict[str, Row] = snapshot.get("downloads") or {}
        self.open: list[Row] = (snapshot.get("alerts") or {}).get("open") or []

    def job(self, name: str) -> Row:
        service, job = self.services.get(name) or {}, self.jobs.get(name)
        every = service.get("every")
        times = [job.get("last_ok"), job.get("last_write"), *(job.get("feeds") or {}).values()] if job else []
        part = _part(
            name,
            "unknown",
            last=_time(max((t for t in times if t), default=None)),
            every_s=every * 60 if every and service.get("kind") == "every" else None,
        )
        if job is None or not self.alive:
            return part
        if job.get("paused"):
            return {**part, "state": "off", "reason": "paused"}
        part["state"] = {"critical": "critical", "warning": "warning"}.get(str(job.get("health")), "ok")
        found = [p for p in self.open if p.get("job") == name and p.get("key") not in SURROUNDINGS]
        if part["state"] != "ok" and found:
            part.update(_problem(max(found, key=lambda p: p.get("level") == "critical"), self.ops))
        return part

    def around(self, key: str) -> Row:
        """A part that has no job: good while the scheduler does not complain of it."""
        part = _part(SURROUNDINGS[key][1], "ok" if self.alive else "unknown")
        for p in self.open if self.alive else ():
            if p.get("key") == key:
                part.update(_problem(p, self.ops), state="critical" if p.get("level") == "critical" else "warning")
        return part

    def source_of(self, command: str) -> str:
        return command.split(maxsplit=1)[0] if command.strip() else ""

    def stalled(self) -> list[tuple[str, Row]]:
        """(source, problem) of the downloads that make no progress."""
        if not self.alive:
            return []
        keys = ((str(p.get("key", "")), p) for p in self.open)
        return [(self.source_of(k.removeprefix("download:")), p) for k, p in keys if k.startswith("download:")]


def _kept(rows: list[Row], now: dt.datetime) -> list[Row]:
    """The database's own work: late after four of its periods, broken after twelve."""
    parts = []
    for r in rows:
        every, last = r["every_s"], r["last_ok"]
        quiet = (now - last).total_seconds() if last is not None else None
        part = _part(r["name"], "ok", last=last, every_s=every)
        if quiet is None:
            part["state"] = "critical" if r["status"] == "Failed" else "unknown"
        elif quiet > 12 * every:
            part["state"] = "critical"
        elif quiet > 4 * every or r["status"] == "Failed":
            part["state"] = "warning"
        if part["state"] in ("warning", "critical"):
            part["reason"] = "failed" if r["status"] == "Failed" else "late"
        parts.append(part)
    return parts


def _forecasts(conn: psycopg.Connection[Any], access: Access, now: dt.datetime) -> list[Row]:
    try:
        from soca_fm.forecast import serve
    except ImportError:  # the extra "forecast" is not installed on this machine
        return []
    keys = ("reason", "last", "every_s")
    return [_part(g["id"], g["state"], **{k: g[k] for k in keys}) for g in serve.groups(conn, access, now)]


def build(conn_of: Callable[[], psycopg.Connection[Any]], access: Access) -> Row:
    """The whole answer. A database that does not answer is a part that is down, not an error."""
    ops, now = access.has_scope("ops"), dt.datetime.now(dt.UTC)
    try:
        s = Scheduler(report.snapshot(), ops)
    except (OSError, ValueError, TypeError, KeyError) as error:
        log.warning("the scheduler's record cannot be read: %s", type(error).__name__)
        s = Scheduler({}, ops)
    upkeep: list[Row] = []
    sources: list[Row] = []
    forecasts: list[Row] = []
    loaded: dt.datetime | None = None
    n_rules: int | None = None
    answers = True
    try:
        conn = conn_of()
        upkeep = _kept(system.upkeep(conn), now)
        loaded = system.loader_state(conn)["last_loaded"]
        sources = registry.sources(conn, access)
        n_rules = system.rules_enabled(conn)
        forecasts = _forecasts(conn, access, now)
    except Exception as error:  # what the pool, the driver or the API's own wrapper says: it does not answer
        if not isinstance(error, psycopg.Error | psycopg_pool.PoolTimeout | RuntimeError) and not hasattr(
            error, "status"
        ):
            raise
        log.warning("the database does not answer: %s", type(error).__name__)
        answers = False

    parts: dict[str, list[Row]] = {name: [s.job(j) for j in jobs] for name, (_, jobs) in COMPONENTS.items()}
    known = {j for _, jobs in COMPONENTS.values() for j in jobs} | set(ON_TRIAL)
    parts["other"] = [s.job(n) for n, d in s.services.items() if d.get("group") == "system" and n not in known]
    parts["scheduler"] = [
        _part(
            "supervisor",
            "ok" if s.alive else "critical",
            reason=None if s.alive else "silent",
            last=now - dt.timedelta(seconds=s.age) if s.age is not None else None,
        )
    ]
    for key, (component, _) in SURROUNDINGS.items():
        parts[component].append(s.around(key))
    reach = parts["database"][0]
    if not answers:
        reach.update(state="critical", reason="database")
    elif reach["state"] == "unknown":
        reach["state"] = "ok"  # it has just answered, whatever the scheduler knows
    own = [p for p in upkeep if p["id"] != "compression"] or [_part("averages", "unknown")]
    parts["averages"] = own + (parts["averages"] if answers else [])
    parts["compression"] = [p for p in upkeep if p["id"] == "compression"] or [_part("compression", "unknown")]
    if loaded is not None:
        parts["loader"][0]["last"] = loaded

    visible = {r["name"] for r in sources}
    stalled = [(name, p) for name, p in s.stalled() if name in visible]
    busy = [d for c, d in s.downloads.items() if d.get("state") == "running" and s.source_of(c) in visible]
    parts["downloads"] = [_part(name, "warning", **_problem(p, ops)) for name, p in stalled]
    counts = {"downloads": len(busy), "rules": n_rules}
    components = [
        {
            "id": name,
            "stage": stage,
            "state": worst(p["state"] for p in parts[name]) if parts[name] else ("ok" if s.alive else "unknown"),
            "count": counts.get(name),
            "parts": parts[name],
        }
        for name, (stage, _) in COMPONENTS.items()
        if name != "other" or parts[name]
    ]

    feeds, hidden = [], 0
    by_source: dict[str, list[Row]] = {}
    for name, d in s.services.items():
        if d.get("group") == "system":
            continue
        source = s.source_of(str(d.get("command", "")))
        if source not in visible:
            hidden += not admins_only.named(source)  # of such a source not even the number
            continue
        feed = {**s.job(name), "title": d.get("title") or name, "source": source, "only_now": bool(d.get("critical"))}
        feeds.append(feed)
        by_source.setdefault(source, []).append(feed)
    trouble = {name for name, _ in stalled}
    listed = [
        {
            **{k: r[k] for k in ("name", "title", "domain", "n_series", "n_obs", "first_ts", "last_ts")},
            "live": r["name"] in by_source,
            "state": worst(
                [f["state"] for f in by_source.get(r["name"], [])]
                + (["warning"] if r["name"] in trouble else [])
                + ([] if r["name"] in by_source or r["name"] in trouble else ["off"])
            ),
        }
        for r in sources
    ]
    return {
        "time": now,
        "components": components,
        "forecasts": forecasts,
        "feeds": feeds,
        "feeds_hidden": hidden,
        "sources": listed,
    }
