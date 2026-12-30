"""The dashboard of safety and outages of a portal (D-237)."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm.store.queries import events
from soca_fm.store.queries import safety as queries

from .. import models, safety
from ..deps import Caller, Database, credits
from ..models.common import ERRORS, NOT_FOUND
from .orgs import Named, _found, _send

router = APIRouter(prefix="/org", tags=["org"], responses={**ERRORS, **NOT_FOUND})

STRONGEST = 5


@router.get("/{slug}/boards/safety", response_model=models.Safety, summary="Safety in a municipality")
def safety_and_outages(
    slug: Named,
    request: Request,
    db: Database,
    access: Caller,
    area: Annotated[Literal["own", "around"], Query(description="`around`: also the neighbours.")] = "own",
) -> Response:
    """Interventions of the 112 system by kind and year for each municipality, per 1,000 inhabitants in the usual year, and by month for the
    municipality of the portal; road accidents of the police by year and severity; earthquakes located there. Only from what
    the caller may see; a part that is null has nothing. Help with ill people is only in the total and in `other`. What goes
    on now, power cuts and official warnings are events (`/events`); `since` tells from when they are collected."""
    row = _found(db, access, slug)
    own = row["municipality_id"]
    ids = [own, *(row["neighbour_ids"] if area == "around" else [])]
    conn = db.conn
    towns = sorted(queries.towns(conn, access, ids), key=lambda t: (t["entity_id"] != own, t["name"]))
    people = {t["entity_id"]: t["people"] for t in towns}
    used: set[int] = set()

    calls = None
    yearly = queries.interventions(conn, access, ids, "year")
    reach = queries.covers(conn, access, "sos112")
    if yearly and reach:
        last = reach[1]
        used |= {r["source_id"] for r in yearly}
        # the report begins with 2005; a few of the last night before it are in the files too
        first, whole = safety.whole_years(*reach)
        years = range(first, last.year + 1)
        recent = range(max(first, whole - safety.YEARS + 1), whole + 1)
        monthly = queries.interventions(conn, access, [own], "month")
        calls = {
            "years": list(years),
            "until": last,
            "rate_years": [recent[0], recent[-1]] if recent else None,
            "towns": [
                {
                    "entity_id": t["entity_id"],
                    "kinds": (kinds := safety.by_kind(yearly, t["entity_id"], years)),
                    "rate": safety.rate([sum(v[y - first] for v in kinds.values()) for y in recent], people[t["entity_id"]]),
                }
                for t in towns
            ],
            "months": safety.months(monthly, own, last),
            "peak": safety.peak(monthly, own, recent),
        }  # fmt: skip

    crashes = None
    counted = queries.accidents(conn, access, ids)
    reach = queries.covers(conn, access, "police_accidents")
    if counted and reach:
        used |= {r["source_id"] for r in counted}
        last = reach[1]
        first, whole = safety.whole_years(*reach)
        years = range(first, last.year + 1)
        recent = range(max(years[0], whole - safety.YEARS + 1), whole + 1)
        of: dict[tuple[int, int, int], int] = {(r["entity_id"], r["year"], r["severity"]): r["n"] for r in counted}
        crashes = {
            "years": list(years),
            "until": last,
            "rate_years": [recent[0], recent[-1]] if recent else None,
            "towns": [
                {
                    "entity_id": t["entity_id"],
                    **{
                        name: [sum(of.get((t["entity_id"], y, s), 0) for s in severities) for y in years]
                        for name, severities in (("all", range(5)), ("injured", (2, 3)), ("dead", (4,)))
                    },
                    "rate": safety.rate([sum(of.get((t["entity_id"], y, s), 0) for s in range(5)) for y in recent], people[t["entity_id"]]),
                }
                for t in towns
            ],
        }  # fmt: skip

    quakes = events.events(conn, access, types=["earthquake"], source="seismic", municipalities=ids, limit=1000)
    shakes = None
    if quakes:
        used |= {q["source_id"] for q in quakes}
        strong = sorted(quakes, key=lambda q: (-(q["magnitude"] or 0), -q["t_start"].timestamp()))[:STRONGEST]
        shakes = {
            "count": len(quakes),
            "first": min(q["t_start"] for q in quakes),
            "strongest": [{"event_id": q["event_id"], "ts": q["t_start"], "magnitude": q["magnitude"]} for q in strong],
        }
    return _send(
        {
            "at": dt.datetime.now(dt.UTC),
            "area": area,
            "towns": [{**t, "own": t["entity_id"] == own} for t in towns],
            "interventions": calls,
            "accidents": crashes,
            "earthquakes": shakes,
            "since": {
                k: v for k, v in queries.begun(conn, access, ["power_cuts", "meteoalarm"]).items() if v is not None
            },
            "attribution": credits(request, db, used),
        }
    )
