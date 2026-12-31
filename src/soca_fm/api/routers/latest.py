"""The newest value of a quantity everywhere: what a map draws."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm.registry.series_names import SAYS_LITTLE, in_language
from soca_fm.store.flags import NOT_EXACT
from soca_fm.store.queries import latest as latest_queries
from soca_fm.store.queries import registry

from .. import cache, models
from ..deps import Caller, Database, Towns, box, credits
from ..errors import not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(tags=["data"], responses=ERRORS)


@router.get(
    "/latest",
    response_model=models.LatestPage,
    summary="The latest value of a quantity at every entity",
    responses=NOT_FOUND,
)
def latest(
    request: Request,
    db: Database,
    access: Caller,
    quantity: Annotated[str, Query(description="A quantity code.", examples=["air_temperature"])],
    bbox: Annotated[str | None, Query(description="`west,south,east,north` in degrees.")] = None,
    type: Annotated[str | None, Query(description="An entity type.", examples=["station"])] = None,
    municipalities: Towns = None,
) -> Response:
    """One item per entity that measures the quantity: its newest value, when it was measured, how
    old that is, and the level of an open alert. Where an entity has several series of the quantity,
    the official one is taken, else the freshest. `country` is set for places abroad: leave them out
    of anything said about Slovenia. With `municipality` a value more than two years old is left out."""
    area = box(bbox)

    def build() -> tuple[Any, set[int]]:
        quantity_id = registry.quantity_id(db.conn, quantity)
        if quantity_id is None:
            raise not_found("quantity")
        most = latest_queries.LATEST_MAX
        rows = latest_queries.latest(
            db.conn, access, quantity_id, bbox=area, type=type, municipalities=municipalities, limit=most + 1
        )
        now = dt.datetime.now(dt.UTC)
        sources = {r.pop("source_id") for r in rows}
        for r in rows:
            r["age_s"] = (now - r["ts"]).total_seconds()
            if remark := NOT_EXACT.get(r.pop("flag")):
                r["remark"] = remark
        if quantity in SAYS_LITTLE:
            called = latest_queries.names(db.conn, access, [r["series_id"] for r in rows])
            for r in rows:
                name = called.get(r["series_id"])
                r["series_name"], r["series_name_sl"] = name, in_language(name, "sl")
        body = {
            "quantity": quantity,
            "items": rows[:most],
            "truncated": len(rows) > most,
            "attribution": credits(request, db, sources),
        }
        return body, sources

    return cache.respond(request, access, ttl=cache.TTL_LATEST, live=True, build=build)
