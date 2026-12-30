"""Things with identity and place: stations, rivers, municipalities, plants; and how they relate."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from starlette.responses import Response

from soca_fm.infra import cerknica
from soca_fm.store.queries import registry

from .. import cache, models, shape
from ..deps import Caller, Database, Lang, Page, Towns, box, credits, get_page, named
from ..errors import Problem, not_found
from ..models.common import ERRORS, NOT_FOUND, inlined

router = APIRouter(tags=["entities"], responses=ERRORS)

JSON_MAX = 1000  # entities in one page of JSON
GEOJSON_MAX = 5000  # features in one answer; beyond that the tiles are the way


def _page(
    limit: Annotated[
        int, Query(ge=1, le=GEOJSON_MAX, description="Items per page: up to 1000, as GeoJSON up to 5000.")
    ] = 100,
    cursor: Annotated[str | None, Query(description="`next` of the page before; leave out for the first.")] = None,
) -> Page:
    return Page(limit, get_page(1, cursor).after)


@router.get(
    "/entities",
    response_model=models.EntityPage,
    summary="Entities by type, place and name",
    responses={200: {"content": {"application/geo+json": {"schema": inlined(models.FeatureCollection)}}}},
)
def entities(
    request: Request,
    db: Database,
    access: Caller,
    page: Annotated[Page, Depends(_page)],
    type: Annotated[str | None, Query(description="An entity type.", examples=["station"])] = None,
    bbox: Annotated[
        str | None, Query(description="`west,south,east,north` in degrees.", examples=["13.3,45.4,16.6,46.9"])
    ] = None,
    q: Annotated[str | None, Query(min_length=2, max_length=100, description="Part of the name.")] = None,
    within: Annotated[int | None, Query(description="Id of an entity whose geometry they must touch.")] = None,
    municipalities: Towns = None,
    has_quantity: Annotated[str | None, Query(description="A quantity code: entities that measure it.")] = None,
    order: Annotated[
        Literal["id", "match"],
        Query(
            description="`match`, with `q`: those called just so first, and what has a place before what has none. "
            "Only the first `limit` are given, without further pages."
        ),
    ] = "id",
    format: Annotated[Literal["json", "geojson"], Query(description="`geojson`: a FeatureCollection.")] = "json",
) -> Response:
    """Entities in the order of their id, or the best matches of a search. As GeoJSON each feature carries its full geometry; an answer
    holds at most 5000 features and says `truncated` when there are more: draw those from the tiles."""
    geo = format == "geojson"
    if page.limit > JSON_MAX and not geo:
        raise Problem(422, f"limit may exceed {JSON_MAX} only with format=geojson.")
    best = order == "match"
    if best and (q is None or page.after):
        raise Problem(422, "order=match needs q and takes no cursor.")
    area = box(bbox)

    def build() -> tuple[Any, list[int]]:
        rows = registry.entities(
            db.conn,
            access,
            type=type,
            bbox=area,
            q=q,
            within=within,
            municipalities=municipalities,
            has_quantity=has_quantity,
            after=page.after,
            limit=page.limit + 1,
            geometry=geo,
            best=best,
        )
        more = len(rows) > page.limit
        rows, following = page.cut(rows, "entity_id")
        if best:
            following = None  # the cursor is an id: it says nothing in this order
        if not geo:
            return {"items": rows, "next": following, "attribution": []}, []
        return {
            "type": "FeatureCollection",
            "features": [shape.feature(r) for r in rows],
            "next": following,
            "truncated": more and page.limit >= GEOJSON_MAX,
            "attribution": [],
        }, []

    media_type = "application/geo+json" if geo else cache.JSON
    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, media_type=media_type)


# the tile layers that hold no entities, with the connector each was read from
NETWORKS = {"roads": "gurs_kgi", "rivers": "drsv_hidro", "floods": "drsv_hidro"}


@router.get("/entities/types", response_model=models.EntityTypeList, summary="The types of entities, counted")
def entity_types(request: Request, db: Database, access: Caller, lang: Lang, municipalities: Towns = None) -> Response:
    """Every type there is a word for, with how many entities of it the caller sees and how many of
    them have a place: what a map can show, and what is still missing."""

    def build() -> tuple[Any, list[int]]:
        rows = registry.entity_types(db.conn, access, municipalities=municipalities)
        ids = registry.source_ids(
            db.conn, access, sorted({o for r in rows for o in r["origins"]} | {*NETWORKS.values()})
        )
        items = [
            {
                **{k: r[k] for k in ("code", "geom_kind", "critical", "n", "n_placed", "kinds")},
                "name": named(r, lang),
                "sources": sorted(o for o in r["origins"] if o in ids),
            }
            for r in rows
        ]
        networks = [{"layer": k, "sources": [s] if s in ids else []} for k, s in NETWORKS.items()]
        return {"items": items, "networks": networks, "attribution": credits(request, db, ids.values())}, []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(lang,))


@router.get(
    "/entities/{entity_id}",
    response_model=models.EntityDetail,
    summary="One entity with its relations and series",
    responses=NOT_FOUND,
)
def entity(entity_id: int, request: Request, db: Database, access: Caller) -> Response:
    """The entity, its geometry, its providers' identifiers, the entities it relates to, and its
    series, each with the latest value."""

    def build() -> tuple[Any, set[int]]:
        found = registry.entity(db.conn, access, entity_id)
        if found is None:
            raise not_found("entity")
        rows = registry.series(db.conn, access, entity=entity_id, limit=500, latest=True)
        sources = {r["source_id"] for r in rows} | registry.origin_ids(db.conn, access, found["attrs"])
        found["geometry"] = shape.geometry(found["geometry"])
        found["series"] = [shape.series(r, latest=True) for r in rows]
        found["attribution"] = credits(request, db, sources)
        return found, sources

    return cache.respond(request, access, ttl=cache.TTL_LATEST, live=True, build=build)


@router.get(
    "/entities/{entity_id}/water",
    response_model=models.WaterNow,
    summary="The area of a lake that comes and goes, as it is now",
    responses=NOT_FOUND,
)
def water(entity_id: int, request: Request, db: Database, access: Caller) -> Response:
    """Only for an entity with `water_today` among its attributes (Lake Cerknica); others answer 404. The area is
    calculated by us from the level of a gauge, by a curve fitted on satellite images: show it with its range."""

    def build() -> tuple[Any, set[int]]:
        found = registry.entity(db.conn, access, entity_id)
        if found is None or found["attrs"].get("water_today") is not True:
            raise not_found("water of this entity")
        level = registry.newest(db.conn, access, cerknica.LEVEL + "live") or {}
        sources = {int(level["source_id"])} if level else set()
        out = cerknica.now(level.get("value"), level.get("ts"), dt.datetime.now(dt.UTC))
        return {**out, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LATEST, live=True, build=build)


@router.get(
    "/lakes/cerknica/history",
    response_model=models.WaterHistory,
    summary="Lake Cerknica day by day since 1954",
    responses=NOT_FOUND,
)
def cerknica_history(request: Request, db: Database, access: Caller) -> Response:
    """The mean level of every day at Dolenje Jezero and the curve that turns a level into an area with its range.
    The area is calculated by us, not measured. `forecast` holds the coming days with their range, and what the lake did
    in earlier years from a similar level. ARSO has not published the levels of 2025 to 16 November 2026."""

    def build() -> tuple[Any, set[int]]:
        keys = {step: [cerknica.LEVEL + part for part in parts] for step, (parts, _, _) in cerknica.FROM.items()}
        days, sources = registry.level_by_day(db.conn, access, keys["daily"], keys["live"])
        if not days:
            raise not_found("history of this lake")
        level = registry.newest(db.conn, access, cerknica.LEVEL + "live") or {}
        lake = registry.by_code(db.conn, access, cerknica.SCHEME, cerknica.CODE)
        out = cerknica.history(days)
        out |= {"entity_id": lake, "ts": level.get("ts"), "level_cm": level.get("value")}
        out["forecast"] = cerknica.outlook(db.conn, dt.datetime.now(dt.UTC))
        if out["forecast"]["days"]:  # made with its rain
            sources |= set(registry.source_ids(db.conn, access, [cerknica.RAIN]).values())
        return {**out, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, live=True, build=build)


@router.get(
    "/entities/{entity_id}/related",
    response_model=models.Neighbourhood,
    summary="The entities reached along relations",
    responses=NOT_FOUND,
)
def related(
    entity_id: int,
    request: Request,
    db: Database,
    access: Caller,
    type: Annotated[str | None, Query(description="Follow only this relation.", examples=["upstream_of"])] = None,
    depth: Annotated[int, Query(ge=1, le=5, description="Steps to follow.")] = 1,
    direction: Annotated[
        Literal["out", "in"], Query(description="`out`: along the relations; `in`: against them.")
    ] = "out",
) -> Response:
    """The neighbourhood of an entity in the graph of relations: the entities at most `depth` steps
    away (`nodes`, the entity itself at depth 0) and the relations among them (`edges`)."""

    def build() -> tuple[Any, list[int]]:
        found = registry.related(db.conn, access, entity_id, type=type, depth=depth, inward=direction == "in")
        if found is None:
            raise not_found("entity")
        return {**found, "truncated": len(found["nodes"]) >= registry.RELATED_MAX}, []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)
