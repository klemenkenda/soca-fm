"""What else was going on when a problem opened (D-203): it tells a provider that is down from a fault of ours.

Names of jobs and sources, kinds, times and counts, nothing else.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.config import PROJECT_ROOT

from . import bundle

Conn = psycopg.Connection[Any]
Open = tuple[str, dict[str, Any], dict[str, Any]]
NEAR_S, FRESH_S, HOUR_S = 1800, 600, 3600  # opened together; a record that still counts; "lately"
SHOWN = 6


def _together(near: list[tuple[str, str, str | None]]) -> dict[str, Any] | None:
    """``near``: (role, kind, source) of the other problems."""
    if not near:
        return None
    rows = [{"kind": k, "source": s, "machine": bundle.MACHINES.get(r, "main")} for r, k, s in near[:SHOWN]]
    return {
        "n": len(near),
        "of_other_sources": len({s for _, _, s in near if s}),
        "problems": [{k: v for k, v in r.items() if v} for r in rows],
    }


def _code_changed(git: Path) -> float | None:
    """When the code on this machine last changed: a pull, a checkout or a commit."""
    try:
        return (git / "logs" / "HEAD").stat().st_mtime
    except OSError:
        return None


def _other_machine(role: str, p: dict[str, Any], machines: list[tuple[str, dict[str, Any]]], now: float) -> Any:
    m = next((m for r, m in machines if r != role), None)
    if m is None or not p.get("job"):
        return None
    if m.get("age_s") is None or m["age_s"] > FRESH_S:
        return {"state": "not known: it has not reported lately"}
    job = (m.get("jobs") or {}).get(p["job"])
    if not job:
        return {"state": "does not run this job"}
    if job.get("standby") or job.get("paused"):
        return {"state": "does not run this job now"}
    return {
        "state": "runs this job too",
        "same_problem_open": any(x.get("key") == p["key"] for x in m.get("alerts") or []),
        "failed_runs_in_a_row": job.get("fails") or 0,
        "last_good_run_min_ago": bundle._minutes(now, job.get("last_ok")),
        "last_file_min_ago": bundle._minutes(now, job.get("last_write")),
    }


def facts(
    role: str, machine: dict[str, Any], p: dict[str, Any], machines: list[tuple[str, dict[str, Any]]], open_: list[Open],
    now: float, git: Path = PROJECT_ROOT / ".git",
) -> dict[str, Any]:  # fmt: skip
    """For an open problem ``p`` of the machine ``role``."""
    since, job = p.get("since") or now, (machine.get("jobs") or {}).get(p.get("job")) or {}
    source, near = bundle.source_of(str(p["key"]), p.get("job")), []
    for r, _, x in open_:
        key = str(x["key"])
        theirs = bundle.source_of(key, x.get("job"))
        if (r, key) == (role, str(p["key"])) or abs((x.get("since") or 0) - since) > NEAR_S:
            continue
        if key == p["key"] or key.split(":", 1)[0] not in bundle.KINDS:  # the first is said of the other machine
            continue
        if not bundle.hidden(theirs, key, x.get("job"), x.get("title"), x.get("text")):
            near.append((r, key.split(":", 1)[0], None if theirs == source else theirs))
    lately = {
        "scheduler_started_min_before": machine.get("started"),
        "job_started_min_before": job.get("last_start") if job.get("state") == "running" else None,
        "code_changed_min_before": _code_changed(git) if machine.get("here") else None,
    }
    out = {
        "last_file_min_ago": bundle._minutes(now, job.get("last_write")),
        "opened_together": _together(near),
        "other_machine": _other_machine(role, p, machines, now),
        **{k: round((since - t) / 60) for k, t in lately.items() if t and 0 <= since - t <= HOUR_S},
    }
    return {k: v for k, v in out.items() if v is not None}


_THEN = """
SELECT machine, key, kind, source FROM problem_case
WHERE origin = 'scheduler' AND case_id <> %(id)s AND opened_at <= %(at)s AND (closed_at IS NULL OR closed_at > %(at)s)
  AND (key = %(key)s OR opened_at > %(at)s - %(near)s) ORDER BY opened_at DESC, case_id
"""


def then(conn: Conn, row: dict[str, Any]) -> dict[str, Any]:
    """The same for a past case, at the moment it opened, as far as the cases tell."""
    args = {"id": row["case_id"], "at": row["opened_at"], "key": row["key"], "near": dt.timedelta(seconds=NEAR_S)}
    rows = conn.execute(_THEN, args).fetchall()
    out: dict[str, Any] = {}
    if any(key == row["key"] and m != row["machine"] for m, key, *_ in rows):
        out["other_machine"] = {"state": "runs this job too", "same_problem_open": True}
    near = [(m, k, None if s == row["source"] else s) for m, key, k, s in rows if key != row["key"]]
    return out | ({"opened_together": _together(near)} if near else {})
