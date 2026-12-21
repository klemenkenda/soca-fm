"""What the supervisor wrote down, for whoever shows it: the web pages and the API. Read only."""
from __future__ import annotations

import json
import time

from . import common as C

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


def age() -> float | None:
    """Seconds since the supervisor last wrote its state; None: it never did. Its sign of life."""
    s = C.read_json(C.STATE) or {}
    return time.time() - s["at"] if s.get("at") else None


def hand_over() -> dict[str, list[str]]:
    """{service: feeds} the supervisor gives to the second machine because it cannot get them (D-109)."""
    given = (C.read_json(C.STATE) or {}).get("hand_over")
    return given if isinstance(given, dict) else {}


def snapshot() -> dict:
    s = C.read_json(C.STATE) or {}
    age = time.time() - s["at"] if s else None
    closed = [x for x in _tail_json(C.JOBS / "alerts.jsonl", 400) if x.get("what") == "closed"][-30:]
    return {"age_s": age, "now": time.time(), **{k: s.get(k) for k in (
                "host", "role", "started", "boot", "free_gb", "clock_offset_s", "services", "jobs", "downloads", "peer")},
            "alerts": alerts(), "runs": runs(),
            "solved": [{k: x.get(k) for k in ("title", "text", "level", "since", "until")} for x in closed[::-1]]}


def job_names() -> set[str]:
    """Every job the supervisor knows: its services and the downloads it has started."""
    s = C.read_json(C.STATE) or {}
    return set(s.get("jobs") or {}) | {d.get("job") for d in (s.get("downloads") or {}).values()}


def log_tail(job: str, n: int = 60) -> dict:
    if job not in job_names():
        return {"job": job, "lines": []}
    try:
        with (C.LOGS / f"{job}.log").open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 24000))
            lines = f.read().decode("utf-8", "replace").splitlines()[1:]
    except OSError:
        lines = []
    return {"job": job, "lines": [C.clean(x) for x in lines if x.strip()][-n:]}


def machines() -> list[dict]:
    """Every machine the operators' page shows: this one as its supervisor and ``machine.py`` wrote it
    down, then the other as ``peer_status`` last heard it (sentinel only). ``age_s`` is the age of
    the machine's supervisor record, counted to now."""
    from .machine import FILE as MACHINE
    from .peer_status import FILE as PEER
    now = time.time()
    here = snapshot()
    out = [_machine(here, C.read_json(C.JOBS / MACHINE, None), here=True, answered=now, error=None)]
    peer = C.read_json(C.JOBS / PEER, None)
    if peer:
        data = peer.get("data") or {}
        theirs = data.get("snapshot") or {}
        if theirs.get("age_s") is not None and data.get("exported"):
            theirs = {**theirs, "age_s": theirs["age_s"] + now - data["exported"]}
        m = _machine(theirs, data.get("machine"), here=False, answered=peer.get("answered"), error=peer.get("error"))
        m["name"] = m["name"] or peer.get("name")
        out.append(m)
    return out


def _machine(snap: dict, record: dict | None, *, here: bool, answered: float | None, error: str | None) -> dict:
    record = record or {}
    facts = record.get("facts")
    return {
        "name": snap.get("host") or (facts or {}).get("host"), "role": snap.get("role"), "here": here,
        "answered": answered, "error": error, "age_s": snap.get("age_s"), "started": snap.get("started"),
        "clock_offset_s": snap.get("clock_offset_s"), "facts": facts, "sample": record.get("sample"),
        "history": record.get("history") or [], "services": snap.get("services"), "jobs": snap.get("jobs"),
        "alerts": (snap.get("alerts") or {}).get("open") or [], "runs": snap.get("runs") or {},
    }
