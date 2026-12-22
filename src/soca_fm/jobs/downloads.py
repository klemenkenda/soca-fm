"""How the downloads of history go, for the operators' page: what is here, what is missing, what each one
does now and why it waits. Read only.

Three records are put together: ``plan.json`` (``jobs/plan.py``: the parts, by year), the supervisor's
``state.json`` (queued, running, when it tries again) and the notes of downloads that only wait
(``ingest.common.report_waiting``). The supervisor calls a download running as long as its process lives;
one that has slept for a day behind another is told apart here.
"""

from __future__ import annotations

import json
import time
from typing import Any

from ..ingest import common as ingest
from . import common as C
from .services import lanes, slug

TURN_S = 900  # a wait for ARSO's turn shorter than this is part of the work: the jobs take turns
SILENT_S = 2 * 3600  # running, nothing written for this long and no word why
STUCK = 3  # attempts in a row that got no further
MIN_PARTS = 3  # fewer parts than this are no speed


def waits() -> list[dict]:
    """The notes of the processes that only wait; those of dead processes stay on the disk."""
    out = []
    for f in (ingest.CACHE_DIR / "job_status").glob("*.json"):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):  # being written or removed
            continue
    return out


def _note(d: dict, notes: list[dict]) -> dict | None:
    """The note of this download's own process: its number may have been another's before."""
    pid, started = d.get("pid"), d.get("last_start") or 0
    if not pid:
        return None
    mine = [n for n in notes if pid in (n.get("pids") or ()) and (n.get("since") or 0) >= started - 60]
    return max(mine, key=lambda n: n["since"], default=None)


def activity(d: dict, note: dict | None, now: float) -> str:
    """What a download that is not finished does now, in one word."""
    state = d.get("state")
    if state == "running":
        if note and note.get("state") == "waiting":
            return "provider"
        if note and now - note["since"] > TURN_S:
            return "turn"
        last = max(d.get("last_write") or 0, d.get("last_start") or 0)
        return "silent" if last and now - last > SILENT_S else "working"
    return {"by hand": "by_hand", "waiting": "retry", "queued": "queued", "paused": "paused"}.get(state, "idle")


def speed(parts: dict, started: float | None, at: float) -> float | None:
    """Parts per hour, measured on the files that came in this run, of the last day at most; None: too few to say."""
    if not started:
        return None
    hours = min(24.0, (at - started) / 3600)
    if hours < 1:
        return None
    came = sum(parts["hours"][: int(hours)])
    return came / int(hours) if came >= MIN_PARTS else None


def _one(command: str, lane: str, plan: dict, d: dict, notes: list[dict], at: float, now: float) -> dict[str, Any]:
    parts = (plan.get("detail") or {}).get(command)
    known = (plan.get("commands") or {}).get(command) or {}
    note = _note(d, notes) if d.get("state") == "running" else None
    does = activity(d, note, now)
    if parts:
        group = "unfinished" if parts["missing"] else "finished"
    else:  # the plan asks the provider, has no parts, or could not be made: nobody can say how far it is
        group = "unknown" if d.get("state") in ("complete", None) and not known.get("error") else "unfinished"
    active = group == "unfinished"
    rate = speed(parts, d.get("last_start"), at) if parts and active and does == "working" else None
    failed = bool(d.get("last_exit")) and d.get("state") != "running"
    return {
        "command": command,
        "source": command.split()[0],
        "job": slug(command),
        "lane": lane,
        "group": group,
        "activity": does if active else None,
        "stuck": active and (does == "silent" or (does == "retry" and (d.get("stalls") or 0) >= STUCK)),
        "why": note["why"] if note and does in ("turn", "provider") else None,
        "since": note["since"] if note and does in ("turn", "provider") else None,
        "until": (note.get("until") if note and does == "provider" else d.get("next") if does == "retry" else None),
        "behind": None,
        "last_error": d.get("last_error"),
        "failed": failed,
        "plan_error": known.get("error"),
        "last_part": parts["last"] if parts else d.get("last_write"),
        "last_run": d.get("last_end"),
        "parts": {k: parts[k] for k in ("total", "here", "missing", "open", "empty", "undated")} if parts else None,
        "years": [
            {"year": y, "total": t, "here": h, "empty": e, "open": o, "missing": t - h - e - o}
            for y, t, h, e, o in (parts["years"] if parts else [])
        ],
        "rate_per_h": round(rate, 2) if rate else None,
        "ends_at": at + parts["missing"] / rate * 3600 if parts and rate else None,
    }


def history(now: float | None = None) -> dict[str, Any]:
    """Every download the connectors declare, in the order of the queues."""
    now = now or time.time()
    state, plan = C.read_json(C.STATE) or {}, C.read_json(C.JOBS / "plan.json") or {}
    down, notes, at = state.get("downloads") or {}, waits(), plan.get("at") or now
    out = []
    for lane, commands in lanes().items():
        out += [_one(c, lane, plan, down.get(c) or {}, notes, at, now) for c in commands]
    for x in out:  # whom it waits for: the one that works in its queue, or that has ARSO's turn
        if x["activity"] == "queued":
            others = [o for o in out if o["lane"] == x["lane"] and o["activity"] in ("working", "provider", "turn")]
        elif x["activity"] == "turn":
            others = [o for o in out if o["source"].startswith("arso") and o["activity"] == "working"]
        else:
            continue
        x["behind"] = next((o["job"] for o in others if o is not x), None)
    return {
        "now": now,
        "age_s": now - state["at"] if state.get("at") else None,
        "planned_at": plan.get("at"),
        "downloads": out,
    }
