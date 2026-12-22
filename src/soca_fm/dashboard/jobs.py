"""Job monitor for the old web pages: the "Still to download" table. What the supervisor wrote down is
read by ``soca_fm.jobs.report``; its functions are named here as before."""

from __future__ import annotations

import time

from ..jobs import common as C
from ..jobs.report import alerts, log_tail, runs, snapshot  # noqa: F401  (server.py and progress.py ask here)
from ..jobs.services import SERVICES, service_of


# ------------------------------------------------------------------ the "Still to download" table
def schedule_of(name: str, state: dict) -> dict | None:
    """Last and next run of a service in the form schedule.py uses."""
    j, s = (state.get("jobs") or {}).get(name), (state.get("services") or {}).get(name)
    if not j or not s:
        return None
    loop = s["kind"] == "loop"
    out = {
        "every_min": s["every"],
        "last": j.get("last_write") if loop else (j.get("last_end") or j.get("last_ok")),
        "next": j.get("next"),
        "errors": bool(j.get("last_error")),
        "running_since": j.get("last_start") if j.get("state") == "running" and not loop else None,
    }
    if name == "arso_live":
        from ..ingest.arso_live import EVERY_MIN

        f = j.get("feeds") or {}
        out["every_min"] = None
        out["feeds"] = {
            k: {"last": f[k], "next": f[k] + m * 60, "errors": False, "every_min": m}
            for k, m in EVERY_MIN.items()
            if k in f
        }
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
                    it["wait"] = {
                        "state": "waiting",
                        "why": "next attempt by the job scheduler",
                        "since": d.get("last_end"),
                        "until": d.get("next"),
                    }
            out.append(it)
        elif s.name not in seen:
            seen.add(s.name)
            out.append(_live(it, s, state))
    for s in SERVICES:
        if s.group == "live" and s.name not in seen:
            out.append(
                _live(
                    {"command": s.command, "source": s.command.split()[0], "profile": None, "lane": None, "exit": None},
                    s,
                    state,
                )
            )
    return out


def _live(it: dict, s, state: dict) -> dict:
    for k in ("eta_hours", "wait", "limit", "task"):
        it.pop(k, None)
    it.update(
        state="live",
        job=s.name,
        command=s.command,
        schedule=schedule_of(s.name, state),
        log=f"{s.name}.log",
        recent=log_tail(s.name, 6)["lines"],
    )
    return it
