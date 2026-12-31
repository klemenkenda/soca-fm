"""What is reckoned from the gauges of a river."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from pydantic import Field
from starlette.responses import Response

from soca_fm.rules import engine
from soca_fm.store.queries import rivers as queries

from .. import cache, models
from ..deps import Caller, Database, Towns, credits
from ..models.common import ERRORS

router = APIRouter(tags=["rivers"], responses=ERRORS)


@router.get("/rivers/now", response_model=models.RiversNow, summary="How high the water is and which way it goes")
def rivers_now(
    request: Request,
    db: Database,
    access: Caller,
    series_id: Annotated[
        list[Annotated[int, Field(ge=1, le=2**63 - 1)]],
        Query(min_length=1, max_length=200, description="A series of flow or level. May be repeated."),
    ],
) -> Response:
    """For many gauges at once: the thresholds of each series, its newest value and the one some hours before. A series
    that the caller may not see, or that does not exist, is left out."""

    def build() -> tuple[Any, list[int]]:
        rows = queries.lately(db.conn, access, series_id)
        marks = engine.hazard_marks(db.conn, [r["series_id"] for r in rows])
        sources = sorted({r.pop("source_id") for r in rows})
        items = [{**r, "marks": marks.get(r["series_id"], [])} for r in rows]
        return {"items": items, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LATEST, build=build, live=True)


@router.get(
    "/rivers/travel-times", response_model=models.TravelTimes, summary="How long high water takes between gauges"
)
def travel_times(request: Request, db: Database, access: Caller, municipalities: Towns = None) -> Response:
    """For pairs of gauges on the Sora rivers, from the upper to the lower one: the median over the flood waves on record
    and the middle half of them. **No promise of warning time:** in some waves the lower gauge rises first.
    With `municipality`: the pairs whose lower gauge lies there, so `from_gauge` is what stands above it,
    and in `gauges` all that measure there: on most rivers no travel time is known."""

    def build() -> tuple[Any, list[int]]:
        rows = queries.travel_times(db.conn, access, municipalities)
        there = queries.gauges(db.conn, access, municipalities) if municipalities is not None else []
        ids = {i for r in rows for i in (r["from_id"], r["to_id"])} | {g["entity_id"] for g in there}
        now = queries.newest(db.conn, access, sorted(ids))
        told = {v.pop("source_id") for values in now.values() for v in values}
        sources = sorted(told | set(queries.source_ids(db.conn, access)))
        items = [
            {
                "from_gauge": {"entity_id": r["from_id"], "name": r["from_name"], "newest": now.get(r["from_id"], [])},
                "to_gauge": {"entity_id": r["to_id"], "name": r["to_name"], "newest": now.get(r["to_id"], [])},
                "waves": r["waves"],
                "lower_first": r["lower_first"],
                "hours": None
                if r["median_h"] is None
                else {"median": r["median_h"], "low": r["low_h"], "high": r["high_h"]},
                "below_hours": r["below_h"],
                "spans": [{"first": a, "last": b} for a, b in r["spans"]],
            }
            for r in rows
        ]
        return {
            "step_minutes": 30,
            "reckoned_at": max((r["reckoned_at"] for r in rows), default=None),
            "items": items,
            "gauges": [{**g, "newest": now.get(g["entity_id"], [])} for g in there],
            "attribution": credits(request, db, sources),
        }, sources

    return cache.respond(request, access, ttl=cache.TTL_LATEST, build=build)
