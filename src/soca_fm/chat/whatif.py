"""The results of saved scenarios, for the helper (D-209). They are for people with internal data, titles and all: the model
learns only which indicators the run has. What a run may not be shown without, its limits, stands on the page beside it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from soca_fm.scenarios import INDICATORS, TYPES
from soca_fm.store.queries import scenarios as kept

from .quantities import alike
from .words import Result, Value

if TYPE_CHECKING:
    from .tools import Desk

Row = dict[str, Any]
LOOKED = 100
# docs/SCENARIOS.md §1: what may be said of a number, by its claim
_VERBS = {
    "count": "say that they lie or live inside the area, never that they are flooded, hit or in danger",
    "computed": "say would: on the network as known it would take longer, never will",
    "could": "say could, never will",
    "statistical": "say that the model gives it",
}


class Scenarios(BaseModel):
    """The results of the newest finished run of a saved what-if scenario: who and what lies in an area, or what the closing of a
    road would do. words: from its title; without them the newest scenario."""

    model_config = ConfigDict(extra="forbid")
    words: Annotated[str, Field(min_length=2, max_length=80)] | None = None
    type: Literal["exposure", "road_closure"] | None = None


def scenarios(desk: Desk, a: Scenarios) -> Row:
    sl = desk.lang == "sl"
    found = kept.scenarios(desk.conn, desk.access, limit=LOOKED)
    found = [s for s in found if a.type in (None, s["type"]) and (a.words is None or alike(a.words, s["title"]))]
    for s in found:
        one = kept.scenario(desk.conn, desk.access, s["scenario_id"])
        done = next((r for r in one["runs"] if r["status"] == "done"), None) if one else None
        run = kept.run(desk.conn, desk.access, done["scenario_run_id"]) if done else None
        if run and run["summary"]:
            return _told(desk, s, run, sl)
    desk.none_open = True
    return {"nothing": "no finished scenario like this is open to this person: say this and no more, not why"}


def _told(desk: Desk, s: Row, run: Row, sl: bool) -> Row:
    summary, values, table = run["summary"], {}, []
    for h in summary["headline"]:
        ind = INDICATORS.get(h["indicator"])
        if ind is None:  # of an older version
            continue
        unit = {"km2": "km²", "m2": "m²", "km": "km"}.get(h["unit"], "")
        if h["value"] is None:  # too few people to be told as a number
            few = f"{'manj kot' if sl else 'fewer than'} {h.get('below')}" if h.get("below") else "-"
            values[h["indicator"]] = Value(few, form="text")
        else:
            values[h["indicator"]] = Value(h["value"], unit)
        name = ind.name_sl if sl else ind.name_en
        table.append([name, few if h["value"] is None else h["value"], unit or None])
    values["title"] = Value(s["title"], form="text")
    if run["finished_at"]:
        values["computed_at"] = Value(run["finished_at"], form="time")
    kind = TYPES.get(s["type"])
    about = f"what-if scenario ({kind.name_en if kind else s['type']})"
    key = desk._add(Result(s["title"], about, values, True), titled=False)
    desk.blocks.append({"type": "table", "columns": desk._heads("what", "value", "unit"), "rows": table, "more": 0})
    limits = [[x["sl" if sl else "en"]] for x in summary["limits"]]
    desk.blocks.append({"type": "table", "columns": desk._heads("limits"), "rows": limits, "more": 0})
    desk.blocks.append({"type": "method", "items": [], "how": "scenario"})
    desk._link("/scenarios", "Scenariji »kaj če«" if sl else "What-if scenarios")
    desk.counts |= {"65"}  # of the name of a result: aged 65 and over
    claims = dict.fromkeys(h["claim"] for h in summary["headline"])
    return {
        "results": [desk._told(key)],
        "path": "/scenarios",
        "shown_on_the_page": ["table", "limits of the result"],
        "how_to_say_it": [_VERBS[c] for c in claims if c in _VERBS],
        "say": "a computation on stated assumptions, not a forecast and not a warning; its limits are below the answer",
    }
