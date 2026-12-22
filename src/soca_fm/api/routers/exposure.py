"""What the hazard zones hold: buildings, estimated residents, critical infrastructure (plan 12, step 12)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from starlette.responses import Response

from soca_fm.store.queries import exposure as queries

from .. import cache, models
from ..access import Access
from ..deps import Caller, Database, credits, require_role
from ..errors import Problem, not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(tags=["map"], responses=ERRORS)


@router.get(
    "/exposure", response_model=models.Exposure, summary="Buildings, residents and critical entities in hazard zones"
)
def exposure(
    request: Request,
    db: Database,
    access: Caller,
    hazard: Annotated[Literal["flood", "landslide", "wildfire"], Query(description="The hazard.")] = "flood",
    scenario: Annotated[
        Literal["Q10", "Q100", "Q500", "medium", "high", "very_high", "low", "valid"] | None,
        Query(
            description="flood: the return period, `Q100` if left out. landslide: the least susceptibility, `high` if left "
            "out. wildfire: the least degree of fire risk of a forest within 100 m, `high` if left out. "
            "`valid` (flood, landslide): where the hazard's map says anything at all."
        ),
    ] = None,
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
    lies largely outside the hazard's map (compare scenario `valid`) shows few buildings because it was not mapped. The
    landslide map shows where slides may start, not how far they reach."""
    scenario = scenario or queries.SCENARIOS[hazard][0]  # type: ignore[assignment]
    if scenario not in queries.SCENARIOS[hazard]:
        raise Problem(422, f"{hazard} has the scenarios {', '.join(queries.SCENARIOS[hazard])}.")

    def build() -> tuple[Any, list[int]]:
        rows = queries.exposure(db.conn, access, hazard=hazard, scenario=scenario, municipality=municipality, by=by)
        sources = queries.source_ids(db.conn, access, hazard)
        return {
            "hazard": hazard,
            "scenario": scenario,
            "municipality_id": municipality,
            "people_are": "estimate",
            "refreshed_at": queries.refreshed_at(db.conn, hazard),
            "items": rows,
            "origins": queries.origins(db.conn, access, hazard, scenario),
            "attribution": credits(request, db, sources, whole=hazard == "landslide"),
        }, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


def _admin(access: Annotated[Access, Depends(require_role("admin"))]) -> Access:
    """An admin; a token of an admin only with the scope that lets it see more than public data."""
    if not access.everything:
        raise Problem(403, "This needs a token with the scope read:restricted.")
    return access


@router.get(
    "/exposure/buildings",
    response_model=models.ExposedBuildings,
    summary="The single buildings of a municipality in a hazard",
    responses=NOT_FOUND,
)
def exposed_buildings(
    request: Request,
    db: Database,
    access: Annotated[Access, Depends(_admin)],
    municipality: Annotated[int, Query(description="Entity id of the municipality.")],
    hazard: Annotated[Literal["flood", "landslide", "wildfire"], Query(description="The hazard.")] = "flood",
    scenario: Annotated[
        Literal["Q10", "Q100", "Q500", "medium", "high", "very_high", "low"] | None,
        Query(description="As for `/exposure`, without `valid`."),
    ] = None,
    use: Annotated[str | None, Query(max_length=40, description="Only this main use.", examples=["education"])] = None,
    limit: Annotated[int, Query(ge=1, le=20000, description="At most this many, the worst and largest first.")] = 1000,
) -> Response:
    """For admins only: no public view shows a single building. A building is in a hazard by its point, not its
    outline, and being in it does not say that it would be damaged. Its residents are not given: the estimate holds
    for a municipality, not for a house."""
    names = queries.single_scenarios(hazard)
    asked = scenario or queries.SCENARIOS[hazard][0]
    if asked not in names:
        raise Problem(422, f"For single buildings {hazard} has the scenarios {', '.join(names)}.")

    def build() -> tuple[Any, list[int]]:
        found = queries.buildings(
            db.conn, access, hazard=hazard, scenario=asked, municipality=municipality, use=use, limit=limit
        )
        if found is None:
            raise not_found("municipality")
        rows, total = found
        sources = queries.source_ids(db.conn, access, hazard)
        return {
            "hazard": hazard,
            "scenario": asked,
            "municipality_id": municipality,
            "total": total,
            "items": rows,
            "attribution": credits(request, db, sources, whole=hazard == "landslide"),
        }, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)
