"""What the hazard zones hold: buildings, estimated residents, critical infrastructure (plan 12, step 12)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm.store.queries import exposure as queries

from .. import cache, models
from ..deps import Caller, Database, credits
from ..models.common import ERRORS

router = APIRouter(tags=["map"], responses=ERRORS)


@router.get(
    "/exposure", response_model=models.Exposure, summary="Buildings, residents and critical entities in hazard zones"
)
def exposure(
    request: Request,
    db: Database,
    access: Caller,
    hazard: Annotated[Literal["flood"], Query(description="The hazard.")] = "flood",
    scenario: Annotated[
        Literal["Q10", "Q100", "Q500", "valid"],
        Query(description="The flood's return period; `valid`: where the flood map says anything at all."),
    ] = "Q100",
    municipality: Annotated[int | None, Query(description="Entity id of a municipality; leave out for all.")] = None,
    by: Annotated[
        Literal["category", "municipality"],
        Query(
            description="`category`: by use of building and type of entity; `municipality`: buildings by municipality."
        ),
    ] = "category",
) -> Response:
    """Sums, counted in advance. **Residents are an estimate**: the 2021 census per square kilometre, spread over the
    residential area of the buildings there. A building counts by its point, not its outline. A municipality that
    lies largely outside the flood map (compare scenario `valid`) shows few buildings because it was not mapped."""

    def build() -> tuple[Any, list[int]]:
        rows = queries.exposure(db.conn, access, hazard=hazard, scenario=scenario, municipality=municipality, by=by)
        sources = queries.source_ids(db.conn, access, hazard)
        return {
            "hazard": hazard,
            "scenario": scenario,
            "municipality_id": municipality,
            "people_are": "estimate",
            "items": rows,
            "attribution": credits(request, db, sources),
        }, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)
