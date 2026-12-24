"""How the system itself runs, for the helper (D-209): jobs, downloads and open problems of the machines, from the
supervisors' records, as on the operators' page. For operators, and all of it stays on our page: of the jobs the model learns
nothing, also not whether there is one of the name it asked for. Sources for admins only are left out, for admins too."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from soca_fm import admins_only
from soca_fm.jobs import report

from .quantities import alike
from .words import Result, Value

if TYPE_CHECKING:
    from .tools import Desk

Row = dict[str, Any]
SHOWN = 20
STALE_S = 480  # the supervisor writes every 15 s, and the other machine is asked every 5 minutes
_STATE = {
    "running": ("running", "teče"), "idle": ("waits for its time", "čaka na svoj čas"), "queued": ("in the queue", "v vrsti"),
    "waiting": ("waits for the next attempt", "čaka na nov poskus"), "paused": ("paused", "ustavljeno"),
    "standby": ("on standby", "v pripravljenosti"), "by hand": ("started by hand", "zagnano ročno"),
    "done": ("done", "končano"),
}  # fmt: skip
_LEVEL = {"ok": ("fine", "v redu"), "warning": ("warning", "opozorilo"), "critical": ("critical", "kritično")}


class Jobs(BaseModel):
    """Whether the system runs: its jobs and downloads, how many run or are in trouble, and the open problems. For operators.
    name: of one job or source, for its state and last good run."""

    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=2, max_length=80)] | None = None


def _list(found: Any) -> list[Row]:
    return [r for r in admins_only.without(found or []) if isinstance(r, dict)]


def _dict(found: Any) -> dict[str, Row]:
    return {k: r for k, r in admins_only.without(found or {}).items() if isinstance(r, dict)}


def jobs(desk: Desk, a: Jobs) -> Row:
    if not desk.access.has_scope("ops"):  # a page for operators
        return {"nothing": "this is not answered here: offer the newest values, or the page of the sources"}
    sl = desk.lang == "sl"
    none = "nobeden" if sl else "none"

    def fits(*texts: Any) -> bool:
        return a.name is None or any(
            alike(a.name, str(t).replace("_", " ")) or a.name.casefold() in str(t).casefold() for t in texts if t
        )

    def when(t: Any) -> str | None:
        return desk._when(dt.datetime.fromtimestamp(t, dt.UTC)) if t else None

    def said(words: dict[str, tuple[str, str]], code: Any) -> str:
        return words[code][sl] if code in words else str(code or "-")

    ones, problems, silent = [], [], 0
    for m in report.machines():
        host = str(m["name"] or "-")
        silent += bool(m["error"]) or m["age_s"] is None or m["age_s"] > STALE_S
        ones += [{**j, "name": n, "host": host} for n, j in _dict(m["jobs"]).items() if fits(n)]
        problems += [
            {**p, "host": host} for p in _list(m["alerts"]) if fits(p.get("job"), p.get("key"), p.get("title"))
        ]
    downloads = [
        d
        for c, d in _dict(report.snapshot()["downloads"]).items()
        if fits(c, d.get("job")) and not admins_only.named(c)
    ]
    problems.sort(key=lambda p: (p.get("level") != "critical", p.get("since") or 0))
    trouble = [j for j in ones if j.get("health") in ("warning", "critical")]
    first = problems[0] if problems else None
    values = {
        "jobs": Value(len(ones)),
        "running": Value(sum(j.get("state") == "running" for j in ones)),
        "in_trouble": Value(len(trouble)),
        "downloads": Value(len(downloads)),
        "downloads_running": Value(sum(d.get("state") == "running" for d in downloads)),
        "problems": Value(len(problems)),
        "critical_problems": Value(sum(p.get("level") == "critical" for p in problems)),
        "gravest": Value(str(first.get("title") or first.get("key")) if first else none, form="text"),
        "gravest_since": Value(when(first.get("since")) or "-" if first else "-", form="text"),
        "machines_not_answering": Value(silent),
    }
    title = "Opravila in prenosi" if sl else "Jobs and downloads"
    key = desk._add(Result(title, "jobs and downloads of the system", values, True), titled=False)
    table = [
        [p.get("title") or p.get("key"), said(_LEVEL, p.get("level")), when(p.get("since")), p["host"]]
        for p in problems
    ]
    desk.blocks.append({"type": "table", "columns": desk._heads("problem", "level", "since", "machine"), "rows": table[:SHOWN],
                        "more": max(0, len(table) - SHOWN)})  # fmt: skip
    if a.name is not None:
        rows = [[j["name"], said(_STATE, j.get("state")), said(_LEVEL, j.get("health") or "ok"), when(j.get("last_ok")), j["host"]]
                for j in ones]  # fmt: skip
        desk.blocks.append({"type": "table", "columns": desk._heads("job", "state", "level", "last_ok", "machine"), "rows": rows[:SHOWN],
                            "more": max(0, len(rows) - SHOWN)})  # fmt: skip
    desk.blocks.append({"type": "method", "items": [], "how": "jobs"})
    desk._link("/ops", "Obratovanje" if sl else "Operations")
    return {
        "results": [desk._told(key)],
        "path": "/ops",
        "shown_on_the_page": [
            "table of the open problems",
            *(["table of the jobs of this name"] if a.name is not None else []),
        ],
        "say": "whether there are any of this name is among the numbers: do not say that there are, or that all is well",
    }
