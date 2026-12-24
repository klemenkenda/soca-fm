"""How things stand, for the helper (D-209): the alerts, and which data are missing. The same queries as the pages use.

Somebody who may see more than anybody gets the numbers on our page only: the model gets their names, the same ones whether
anything that is not public is among them or not. What is missing is a page for operators, so all of it stays here."""

from __future__ import annotations

import datetime as dt
import math
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from soca_fm import admins_only
from soca_fm.api import missing as counted
from soca_fm.rules import notify
from soca_fm.store.queries import alerts as kept

from .words import Result, Value

if TYPE_CHECKING:
    from .tools import Desk

Row = dict[str, Any]
MOST = 5000
SHOWN = 20  # rows of a table
TOLD = 8  # public alerts told one by one
_LEVEL = {"info": ("notice", "obvestilo"), "warning": ("warning", "opozorilo"), "alarm": ("alarm", "alarm")}
_WHY = {
    "not_loaded": ("in our files, not in the database", "so v naših datotekah, a ne v bazi"),
    "unreadable": ("a file of ours cannot be read", "naše datoteke ni mogoče prebrati"),
    "not_run": ("our download did not run as planned", "naš prenos ni tekel po načrtu"),
    "failed": ("our download failed", "naš prenos ni uspel"),
    "not_given": ("the provider did not send them", "ponudnik jih ni poslal"),
    "not_in_files": ("not in what we received", "niso v tem, kar smo prejeli"),
}  # what our records do not prove is not told (completeness/reasons.py)
_UNKNOWN = ("not known", "ni znano")


class Alerts(BaseModel):
    """The alerts of this site: measured values over a threshold and, for operators, faults of data and system. Counts, the
    newest, the gravest, and the list on the page. Not the official warnings."""

    model_config = ConfigDict(extra="forbid")
    state: Literal["open", "closed", "all"] = "open"
    about: Literal["hazard", "data", "values", "system"] | None = None
    least: Literal["info", "warning", "alarm"] | None = None
    quantity: Annotated[str, Field(min_length=2, max_length=80)] | None = None
    near: Annotated[int, Field(ge=1, le=2**31 - 1)] | None = Field(None, description="number of a place")
    km: Annotated[float, Field(gt=0, le=100)] = 25
    first_day: dt.date | None = Field(None, description="opened on this day or later")
    last_day: dt.date | None = None


class Missing(BaseModel):
    """Which data did not come, and why, as far as our records prove it: of all sources, or of one with its places."""

    model_config = ConfigDict(extra="forbid")
    source: Annotated[str, Field(min_length=2, max_length=80)] | None = None
    span: Literal["day", "month", "year"] = "month"


def sees_more(desk: Desk) -> bool:
    """May this person see anything that not everybody may?"""
    return desk.access.has_scope("ops") or desk.access.cache_key != "public"


def _word(pair: tuple[str, str], desk: Desk) -> str:
    return pair[desk.lang == "sl"]


def _origins(desk: Desk, names: list[str], lo: dt.datetime | None, hi: dt.datetime, n: dict[str, int], how: str) -> Row:
    from .tools import _short

    items = []
    for name in names:
        s = desk._sources[name]
        items.append(
            {"source": name, "title": s["title"] or name, "publisher": s["publisher"], "licence": _short(s["licence"]),
             "licence_url": s["licence_url"], "quantity": None, "unit": None, "from": lo and lo.isoformat(),
             "to": hi.isoformat(), "n": n[name], "missing": None}
        )  # fmt: skip
    return {"type": "method", "items": items, "how": how}


def alerts(desk: Desk, a: Alerts) -> Row:
    from .tools import Wrong, _middle

    code = desk._quantity(a.quantity) if a.quantity else None
    middle = None
    if a.near is not None:
        middle = _middle(desk.conn, desk.access, desk._place(a.near)[0])
        if middle is None:
            raise Wrong("there is no such place")
    lo = hi = None
    if a.first_day or a.last_day or a.state != "open":
        lo, hi = desk._days(a.first_day, a.last_day)
    names = {s["source_id"]: s["name"] for s in desk._sources.values()}

    def far(r: Row) -> float:
        if middle is None:
            return 0.0
        if r["lon"] is None:
            return math.inf
        return math.hypot((r["lon"] - middle[0]) * 77, (r["lat"] - middle[1]) * 111.2)

    seen = kept.alerts(
        desk.conn,
        desk.access,
        state=a.state,
        classes=[a.about] if a.about else None,
        min_level=a.least,
        start=lo,
        end=hi,
        limit=MOST + 1,
    )
    if len(seen) > MOST:  # a count of the first ones would be told as the count of all
        raise Wrong("too many alerts to count at once: ask for fewer days, or for a higher level")
    rows = [
        r
        for r in seen
        if (r["source_id"] is None or r["source_id"] in names)
        and not any(admins_only.named(r[k]) for k in ("subject", "title", "rule"))
        and (code is None or r["quantity"] == code)
        and far(r) <= a.km
    ]
    hidden = sees_more(desk)
    title = "Opozorila" if desk.lang == "sl" else "Alerts"
    values: dict[str, Value] = {"n": Value(len(rows))}
    values |= {k: Value(sum(r["level"] == k for r in rows)) for k in kept.LEVELS}
    if rows or hidden:  # the names of the values are the same when there is none: else that would be told
        none = "nobeno" if desk.lang == "sl" else "none"
        newest = rows[0] if rows else None
        worst = max(rows, key=lambda r: kept.LEVELS.index(r["level"])) if rows else None  # of equal ones the newest
        for name, r in (("newest", newest), ("gravest", worst)):
            values[name] = Value(notify.title(r, desk.lang) if r else none, form="text")
            values[f"{name}_since"] = Value(r["opened_at"], form="time") if r else Value(none, form="text")
    out: Row = {"results": [desk._told(desk._add(Result(title, "alerts of this site", values, hidden), titled=False))]}
    if not hidden:
        out["newest_first"] = [
            {"title": desk._tell(notify.title(r, desk.lang)), "level": r["level"], "since": desk._day(r["opened_at"]),
             **({"path": desk._link(f"/series/{r['series_id']}", notify.title(r, desk.lang))} if r["series_id"] else {})}
            for r in rows[:TOLD]
        ]  # fmt: skip
    if rows:
        table = [
            [_word(_LEVEL[r["level"]], desk), notify.title(r, desk.lang), desk._when(r["opened_at"])]
            for r in rows[:SHOWN]
        ]
        columns = desk._heads("level", "what", "since")
        desk.blocks.append({"type": "table", "columns": columns, "rows": table, "more": max(0, len(rows) - SHOWN)})
    n: dict[str, int] = {}
    for r in rows:
        if r["source_id"] is not None:
            n[names[r["source_id"]]] = n.get(names[r["source_id"]], 0) + 1
    first = min((r["opened_at"] for r in rows), default=None)
    desk.blocks.append(_origins(desk, sorted(n), first, hi or desk.now, n, "alerts"))
    desk._link("/alerts", "Opozorila" if desk.lang == "sl" else "Alerts")
    if lo and hi:
        desk.period = (a.first_day or lo.date(), a.last_day or desk.now.date())
    return {
        **out,
        "path": "/alerts",
        "say": "these are alerts of this site from measurements, not the official warnings; in Slovenian 'opozorila te strani', never "
        "'tega mesta'",
    }


def _reason(cells: list[Row], desk: Desk) -> str:
    """The reason that explains the most missing values; what is not proven is no reason."""
    of: dict[str, int] = {}
    for c in cells:
        found = (c.get("why") or {}).get("code")
        if found in _WHY:
            of[found] = of.get(found, 0) + c["missing"]
    return _word(_WHY[max(of, key=lambda k: of[k])] if of else _UNKNOWN, desk)


def missing(desk: Desk, a: Missing) -> Row:
    if not desk.access.has_scope("ops"):  # a page for operators
        return {
            "nothing": "an overview of missing data is not given here: say just that, and offer to look for gaps in the series of one "
            "place or source. Never say that nothing was found or that nothing is missing. When the person did name one, use "
            "series_of, then analyse with kind gaps"
        }
    conn, access, now = desk.conn, desk.access, desk.now
    if a.source is not None and a.source not in desk._sources:
        from .tools import Wrong

        raise Wrong("there is no source of this name: use find for the name")
    if a.span == "day":
        rows = [{**r, "live": True, "last": None} for r in counted.last_day(conn, access, now)["rows"]]
    else:
        rows = counted.overview(conn, access, a.span, now)["rows"]
    rows = [r for r in rows if r["source"] in desk._sources and r["live"] and r["due"]]
    if a.source is not None:
        rows = [r for r in rows if r["source"] == a.source]
        if not rows:
            return {
                "nothing": "of this source it is not counted: its values come without a rhythm, or it is an archive. Say that"
            }
    due, lost = sum(r["due"] for r in rows), sum(r["missing"] for r in rows)
    none = "nobeden" if desk.lang == "sl" else "none"

    def name(r: Row) -> str:
        return f"{r['source']} ({r['feed']})" if r["feed"] else str(r["source"])

    rows.sort(key=lambda r: -r["missing"] / r["due"])
    gaps = [r for r in rows if r["missing"]]
    values = {
        "missing_share": Value(lost / due if due else 0.0, form="share"),
        "missing": Value(lost),
        "due": Value(due),
        "reason": Value(_reason([c for r in rows for c in r["cells"]], desk), form="text"),
    }
    if a.source is None:
        worst = gaps[0] if gaps else None
        values |= {
            "sources": Value(len({r["source"] for r in rows})),
            "sources_with_gaps": Value(len({r["source"] for r in rows if not r["complete"]})),
            "worst": Value(name(worst) if worst else none, form="text"),
            "worst_share": Value(worst["missing"] / worst["due"] if worst else 0.0, form="share"),
        }
        table = [[name(r), 100 * r["missing"] / r["due"], _reason(r["cells"], desk)] for r in gaps[:SHOWN]]
        more, heads = len(gaps) - SHOWN, desk._heads("source", "missing", "reason", units={"missing": "%"})
    else:
        until = now.astimezone(counted.completeness.ZONE).date() + dt.timedelta(days=1)
        since = until - dt.timedelta(days={"day": 2, "month": 31, "year": 365}[a.span])
        places: list[Row] = []
        for r in rows:
            found = counted.detail(
                conn, access, r["source"], r["feed"], "month" if a.span == "year" else "day", since, until
            )
            places += found["places"] if found else []
        places.sort(key=lambda p: -p["missing"])
        values |= {
            "places_with_gaps": Value(len(places)),
            "worst_place": Value(places[0]["name"] if places else none, form="text"),
        }
        table = [[p["name"], p["missing"], _reason(p["cells"], desk)] for p in places[:SHOWN]]
        more, heads = len(places) - SHOWN, desk._heads("place", "missing", "reason")
    title = ("Manjkajoči podatki" if desk.lang == "sl" else "Missing data") + (f", {a.source}" if a.source else "")
    about = f"missing data ({a.source})" if a.source else "missing data"
    key = desk._add(Result(title, about, values, True), titled=False)
    if table:
        desk.blocks.append({"type": "table", "columns": heads, "rows": table, "more": max(0, more)})
    starts = {"day": dt.timedelta(days=1), "month": dt.timedelta(days=31), "year": dt.timedelta(days=364)}[a.span]
    n = {a.source: due - lost} if a.source else {}
    desk.blocks.append(_origins(desk, sorted(n), now - starts, now, n, "missing"))
    path = "/ops/missing"
    desk._link(path, title)
    over = {"day": "24 hours", "month": "31 days", "year": "12 months"}[a.span]
    desk.counts.add(over.split()[0])
    return {
        "results": [desk._told(key)],
        "path": path,
        "shown_on_the_page": ["table"],
        "counted_over": f"the last {over}, also when a month or a year was asked for: say 'in the last {over}'",
        "how_to_say_it": "missing and due are numbers of values, sources_with_gaps of sources, places_with_gaps of places: write that "
        "noun after each; reason explains the most missing values",
    }
