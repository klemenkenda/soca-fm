"""Job monitor: what the supervisor (soca_fm.jobs) wrote down, for the web pages. Read only."""
from __future__ import annotations

import json
import time

from ..jobs import common as C
from ..jobs.services import SERVICES, service_of

_hist: dict = {"stamp": None, "runs": {}}


def _tail_json(path, n: int) -> list[dict]:
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - n * 400))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    out = []
    for x in lines:
        try:
            out.append(json.loads(x))
        except ValueError:       # first line cut
            pass
    return out[-n:]


def runs() -> dict[str, list]:
    """{job: its last finished runs, oldest first}."""
    try:
        stamp = C.HISTORY.stat().st_mtime
    except OSError:
        return {}
    if stamp != _hist["stamp"]:
        by: dict[str, list] = {}
        for r in _tail_json(C.HISTORY, 3000):
            by.setdefault(r["job"], []).append([round(r["started"]), round(r["finished"]), r["exit"], r["errors"], r["writes"], r["rows"]])
        _hist.update(stamp=stamp, runs={k: v[-30:] for k, v in by.items()})
    return _hist["runs"]


def _alerts(state: dict) -> dict:
    a = state.get("alerts") or {}
    show = ("level", "title", "text", "since", "job", "mailed")
    return {"open": [{"key": k, **{x: p.get(x) for x in show}} for k, p in (a.get("open") or {}).items()],
            "mail_error": a.get("mail_error")}


def _silent(age: float | None) -> dict | None:
    if age is not None and age < 180:
        return None
    return {"key": "supervisor", "level": "critical", "title": "The job supervisor is not running",
            "text": "Nothing new is started until it is back; Windows starts it again within 5 minutes.",
            "since": time.time() - age if age else None}


def alerts() -> dict:
    """Small answer for the notification bar on every page."""
    s = C.read_json(C.STATE) or {}
    out = _alerts(s)
    gone = _silent(time.time() - s["at"] if s else None)
    if gone:
        out["open"].insert(0, gone)
    return out


def snapshot() -> dict:
    s = C.read_json(C.STATE) or {}
    age = time.time() - s["at"] if s else None
    closed = [x for x in _tail_json(C.JOBS / "alerts.jsonl", 400) if x.get("what") == "closed"][-30:]
    return {"age_s": age, "now": time.time(), **{k: s.get(k) for k in (
                "host", "role", "started", "boot", "free_gb", "services", "jobs", "downloads", "peer")},
            "alerts": alerts(), "runs": runs(),
            "solved": [{k: x.get(k) for k in ("title", "text", "level", "since", "until")} for x in closed[::-1]]}


def log_tail(job: str, n: int = 60) -> dict:
    s = C.read_json(C.STATE) or {}
    names = set(s.get("jobs") or {}) | {d.get("job") for d in (s.get("downloads") or {}).values()}
    if job not in names:
        return {"job": job, "lines": []}
    try:
        with (C.LOGS / f"{job}.log").open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 24000))
            lines = f.read().decode("utf-8", "replace").splitlines()[1:]
    except OSError:
        lines = []
    return {"job": job, "lines": [C.clean(x) for x in lines if x.strip()][-n:]}


# ------------------------------------------------------------------ the "Still to download" table
def schedule_of(name: str, state: dict) -> dict | None:
    """Last and next run of a service in the form schedule.py uses."""
    j, s = (state.get("jobs") or {}).get(name), (state.get("services") or {}).get(name)
    if not j or not s:
        return None
    loop = s["kind"] == "loop"
    out = {"every_min": s["every"], "last": j.get("last_write") if loop else (j.get("last_end") or j.get("last_ok")),
           "next": j.get("next"), "errors": bool(j.get("last_error")),
           "running_since": j.get("last_start") if j.get("state") == "running" and not loop else None}
    if name == "arso_live":
        from ..ingest.arso_live import EVERY_MIN
        f = j.get("feeds") or {}
        out["every_min"] = None
        out["feeds"] = {k: {"last": f[k], "next": f[k] + m * 60, "errors": False, "every_min": m}
                        for k, m in EVERY_MIN.items() if k in f}
        if out["feeds"]:
            out["next"] = min(x["next"] for x in out["feeds"].values())
    return out


def apply(items: list[dict]) -> list[dict]:
    """Live services and waiting downloads as the supervisor knows them."""
    state = C.read_json(C.STATE) or {}
    if not state or time.time() - state["at"] > 600:
        return items
    out, seen = [], set()
    for it in items:
        s = service_of(it["command"])
        if s is None:
            d = (state.get("downloads") or {}).get(it["command"])
            if d:
                it["job"] = d.get("job")
                if d["state"] == "queued" and it["state"] in ("incomplete", "failed", "not run"):
                    it["state"] = "queued"
                elif d["state"] == "waiting" and it["state"] in ("incomplete", "failed", "not run", "waiting"):
                    it["state"] = "waiting"
                    it["wait"] = {"state": "waiting", "why": "next attempt by the job scheduler", "since": d.get("last_end"),
                                  "until": d.get("next")}
            out.append(it)
        elif s.name not in seen:
            seen.add(s.name)
            out.append(_live(it, s, state))
    for s in SERVICES:
        if s.group == "live" and s.name not in seen:
            out.append(_live({"command": s.command, "source": s.command.split()[0], "profile": None, "lane": None, "exit": None}, s, state))
    return out


def _live(it: dict, s, state: dict) -> dict:
    for k in ("eta_hours", "wait", "limit", "task"):
        it.pop(k, None)
    it.update(state="live", job=s.name, command=s.command, schedule=schedule_of(s.name, state), log=f"{s.name}.log",
              recent=log_tail(s.name, 6)["lines"])
    return it
