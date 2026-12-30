"""Vector tiles of the networks, the entities, the flood zones and the events (plan 12 step 7)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Request
from starlette.responses import Response

from soca_fm.store.queries import tiles as queries

from .. import cache
from ..deps import Caller, Database, Towns
from ..errors import Problem
from ..models.common import ERRORS

router = APIRouter(tags=["map"], responses=ERRORS)

TTL_STATIC = 6 * 3600  # the registers change when they are imported again, rarely
TTL_EVENTS = 60
MVT = {200: {"content": {queries.MEDIA_TYPE: {}}, "description": "A Mapbox Vector Tile (empty when nothing is in it)"}}


@router.get(
    "/tiles/{layer}/{z}/{x}/{y}.mvt",
    response_class=Response,
    responses=MVT,  # type: ignore[arg-type]
    summary="A vector tile of one layer",
)
def tile(
    request: Request,
    db: Database,
    access: Caller,
    layer: Literal["roads", "rivers", "entities", "floods", "events"],
    z: Annotated[int, Path(ge=0, le=queries.MAX_ZOOM)],
    x: Annotated[int, Path(ge=0)],
    y: Annotated[int, Path(ge=0)],
    types: Annotated[str | None, Query(description="entities: comma-separated entity types", max_length=1500)] = None,
    scenario: Annotated[Literal["Q10", "Q100", "Q500", "valid"], Query(description="floods: the scenario")] = "Q100",
    days: Annotated[int, Query(ge=1, le=31, description="events: those that began in the last days")] = 7,
    municipalities: Towns = None,
) -> Response:
    """One layer of the map in the tile grid of web maps (EPSG:3857). What each layer holds at which
    zoom is in ``soca_fm.store.queries.tiles``; the entities and the events are those the caller may see.
    With `municipality` lines and areas are cut at its border, and nothing outside is in the tile."""
    if not queries.valid(z, x, y):
        raise Problem(400, f"There is no tile {z}/{x}/{y}.")
    wanted = sorted({t.strip() for t in types.split(",") if t.strip()}) if types else None
    kw: dict[str, object] = {}
    if layer == "entities" and wanted:
        kw["types"] = wanted
    if layer == "floods":
        kw["scenario"] = scenario
    if layer == "events":
        kw["days"] = days
    if municipalities is not None:
        kw["municipalities"] = municipalities

    def build() -> tuple[bytes, list[int]]:
        return queries.tile(db.conn, access, layer, z, x, y, **kw), []

    live = layer == "events"
    return cache.respond(
        request, access, ttl=TTL_EVENTS if live else TTL_STATIC, live=live, build=build, media_type=queries.MEDIA_TYPE
    )
