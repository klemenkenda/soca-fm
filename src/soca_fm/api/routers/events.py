"""Events: accidents, interventions, earthquakes, lightning, road events, outages (plan 10)."""

from __future__ import annotations

import base64
import binascii
import datetime as dt
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm.store.queries import events as queries

from .. import cache, models, shape
from ..deps import Caller, Database, Lang, Towns, box, credits, named, utc
from ..errors import Problem, not_found
from ..models.common import ERRORS, NOT_FOUND, inlined

router = APIRouter(tags=["events"], responses=ERRORS)

JSON_MAX = 1000  # events in one page of JSON
GEOJSON_MAX = 5000  # features in one answer
TTL_DENSITY = 3600  # months and years of events: an hour more or less does not show


def _cursor(row: dict[str, Any]) -> str:
    text = f"{row['t_start'].isoformat()}|{row['event_id']}"
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _before(cursor: str | None) -> tuple[dt.datetime, int] | None:
    if cursor is None:
        return None
    try:
        when, _, last = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode().partition("|")
        return dt.datetime.fromisoformat(when), int(last)
    except (ValueError, binascii.Error, UnicodeDecodeError):
        raise Problem(400, "The cursor is not one this API gave out.") from None


def _event(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in ("source_id", "geometry")}


Once = Annotated[
    bool,
    Query(
        description="Interventions only: each incident once. The live list and the yearly report have the same ones "
        "under different ids; a live one is left out when the report has one with the same start in the same "
        "municipality, whatever its kind there."
    ),
]


@router.get("/events/types", response_model=models.EventTypeList, summary="The types of events")
def event_types(request: Request, db: Database, access: Caller, lang: Lang) -> Response:
    """Every type with the type it is a kind of and with what its severity means."""

    def build() -> tuple[Any, list[int]]:
        return {"items": [{**r, "name": named(r, lang)} for r in queries.types(db.conn)]}, []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(lang,))


@router.get(
    "/events",
    response_model=models.EventPage,
    summary="Events by type, time and place",
    responses={
        **NOT_FOUND,
        200: {"content": {"application/geo+json": {"schema": inlined(models.FeatureCollection)}}},
    },
)
def events(
    request: Request,
    db: Database,
    access: Caller,
    type: Annotated[
        list[str] | None,
        Query(description="Event types; a type stands for the types below it too. May be repeated."),
    ] = None,
    start: Annotated[dt.datetime | None, Query(description="Events that began at or after this time.")] = None,
    end: Annotated[dt.datetime | None, Query(description="Events that began before this time.")] = None,
    ends_after: Annotated[
        dt.datetime | None,
        Query(
            description="Events with an end later than this time. With `type=official_warning` and the present time: "
            "the warnings in force and those announced."
        ),
    ] = None,
    bbox: Annotated[
        str | None, Query(description="`west,south,east,north` in degrees.", examples=["13.3,45.4,16.6,46.9"])
    ] = None,
    source: Annotated[str | None, Query(description="Name of a source.", examples=["police_accidents"])] = None,
    entity: Annotated[int | None, Query(description="Id of the entity the events are tied to.")] = None,
    municipalities: Towns = None,
    min_severity: Annotated[int | None, Query(ge=0, le=4, description="At least this severity.")] = None,
    open: Annotated[
        bool | None, Query(description="Road events only: still listed by the road operators (or no longer).")
    ] = None,
    phase: Annotated[
        Literal["now", "coming", "over"] | None,
        Query(
            description="`now`: what is going on, the latest to begin first. `coming`: what is announced, the nearest "
            "first. `over`: what has ended, the latest to begin first. An intervention, whose end nobody states, "
            "counts as going on for six hours. Left out: all of them, by their start, the newest first."
        ),
    ] = None,
    once: Once = False,
    limit: Annotated[
        int, Query(ge=1, le=GEOJSON_MAX, description="Items per page: up to 1000, as GeoJSON up to 5000.")
    ] = 100,
    cursor: Annotated[str | None, Query(description="`next` of the page before; leave out for the first.")] = None,
    format: Annotated[Literal["json", "geojson"], Query(description="`geojson`: a FeatureCollection.")] = "json",
) -> Response:
    """Events in the order of their start, the newest first (see `phase` for what comes, the nearest first). An event without a place (a 112
    intervention known by municipality only, a grid outage) has no `lon` and `lat` and, as GeoJSON,
    no geometry. What a caller may not see is left out without a word."""
    geo = format == "geojson"
    if limit > JSON_MAX and not geo:
        raise Problem(422, f"limit may exceed {JSON_MAX} only with format=geojson.")
    area, before = box(bbox), _before(cursor)

    def build() -> tuple[Any, set[int]]:
        kinds = None
        if type:
            kinds = queries.with_children(db.conn, type)
            if kinds is None:
                raise not_found("event type")
        rows = queries.events(
            db.conn,
            access,
            types=kinds,
            start=utc(start),
            end=utc(end),
            ends_after=utc(ends_after),
            bbox=area,
            source=source,
            entity=entity,
            municipalities=municipalities,
            min_severity=min_severity,
            open=open,
            phase=phase,
            before=before,
            limit=limit + 1,
            geometry=geo,
            once=once,
        )
        following = _cursor(rows[limit - 1]) if len(rows) > limit else None
        rows = rows[:limit]
        sources = {r["source_id"] for r in rows}
        credit = credits(request, db, sources)
        if not geo:
            return {"items": [_event(r) for r in rows], "next": following, "attribution": credit}, sources
        features = [
            {
                "type": "Feature",
                "id": r["event_id"],
                "geometry": shape.geometry(r["geometry"]),
                "properties": {k: v for k, v in _event(r).items() if k != "event_id"},
            }
            for r in rows
        ]
        return {
            "type": "FeatureCollection",
            "features": features,
            "next": following,
            "truncated": following is not None and limit >= GEOJSON_MAX,
            "attribution": credit,
        }, sources

    media_type = "application/geo+json" if geo else cache.JSON
    return cache.respond(request, access, ttl=cache.TTL_LATEST, live=True, build=build, media_type=media_type)


SUMMARY_DAYS_MAX = 31


@router.get("/events/summary", response_model=models.EventSummary, summary="How many events, by hour and by place")
def event_summary(
    request: Request,
    db: Database,
    access: Caller,
    days: Annotated[int, Query(ge=1, le=SUMMARY_DAYS_MAX, description="The days up to now.")] = 7,
    municipalities: Towns = None,
    once: Once = False,
) -> Response:
    """Counts of the events that began in the last ``days`` days, per type and hour and per type and
    cell of a grid: what a heatmap of activity needs, without the events themselves."""
    end = dt.datetime.now(dt.UTC).replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=1)
    start = end - dt.timedelta(days=days)

    def build() -> tuple[Any, set[int]]:
        found = queries.summary(db.conn, access, start=start, end=end, municipalities=municipalities, once=once)
        sources = found.pop("sources")
        body = {"start": start, "end": end, "cell_deg": queries.CELL_DEG, **found}
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(days,))


PERIODS = {"month": 30, "year": 365, "years3": 1096, "all": None}  # days
LAG = dt.timedelta(days=31)  # an older newest event: the source publishes late, and a period ends with it


@router.get(
    "/events/density",
    response_model=models.EventDensity,
    summary="Events of a type per cell of a grid, over a longer period",
    responses=NOT_FOUND,
)
def event_density(
    request: Request,
    db: Database,
    access: Caller,
    type: Annotated[
        str, Query(description="An event type; it stands for the types below it too.", examples=["traffic_accident"])
    ],
    period: Annotated[Literal["month", "year", "years3", "all"], Query(description="Up to now.")] = "year",
    min_severity: Annotated[int | None, Query(ge=0, le=4, description="At least this severity.")] = None,
    municipalities: Towns = None,
    once: Once = False,
) -> Response:
    """For a map of where things happen. The period ends now, or with the newest event where a source
    publishes months later (the police accidents). Events without a place are counted, not drawn."""

    def build() -> tuple[Any, set[int]]:
        kinds = queries.with_children(db.conn, [type])
        if kinds is None:
            raise not_found("event type")
        now = dt.datetime.now(dt.UTC)
        newest = queries.newest(db.conn, access, kinds)
        end = newest if newest is not None and now - newest > LAG else now
        days = PERIODS[period]
        start = None if days is None else end - dt.timedelta(days=days)
        found = queries.density(
            db.conn,
            access,
            types=kinds,
            start=start,
            end=end,
            min_severity=min_severity,
            municipalities=municipalities,
            once=once,
        )
        sources = found.pop("sources")
        first = found.pop("first")
        body = {"type": type, "start": start or first, "end": end, "cell_deg": queries.DENSITY_DEG, **found}
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=TTL_DENSITY, build=build)


@router.get("/events/{event_id}", response_model=models.EventDetail, summary="One event", responses=NOT_FOUND)
def event(event_id: int, request: Request, db: Database, access: Caller) -> Response:
    """The event with its geometry."""

    def build() -> tuple[Any, set[int]]:
        found = queries.event(db.conn, access, event_id)
        if found is None:
            raise not_found("event")
        sources = {found["source_id"]}
        return {**_event(found), "geometry": shape.geometry(found["geometry"]), "attribution": credits(request, db, sources)}, sources  # fmt: skip

    return cache.respond(request, access, ttl=cache.TTL_LATEST, live=True, build=build)
