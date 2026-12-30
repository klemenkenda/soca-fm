"""Series: one quantity measured at one place by one source. Their values are in ``data``."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm.store.queries import registry

from .. import cache, models, shape
from ..deps import Caller, Database, Db, Paging, Towns, credits
from ..errors import not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(tags=["series"], responses=ERRORS)


@router.get("/series", response_model=models.SeriesPage, summary="Series by source, quantity, entity")
def series(
    request: Request,
    db: Database,
    access: Caller,
    page: Paging,
    source: Annotated[str | None, Query(description="A source name.", examples=["arso_live"])] = None,
    quantity: Annotated[str | None, Query(description="A quantity code.", examples=["discharge"])] = None,
    entity: Annotated[int | None, Query(description="An entity id.")] = None,
    kind: Annotated[
        str | None, Query(description="measured, model, forecast, satellite, derived, statistic or reading.")
    ] = None,
    official: Annotated[bool | None, Query(description="Measured by the responsible authority.")] = None,
    q: Annotated[
        str | None,
        Query(min_length=2, max_length=100, description="Part of the key, the variable, the quantity or the place."),
    ] = None,
    domain: Annotated[str | None, Query(max_length=40, description="A domain of sources.")] = None,
    variable: Annotated[str | None, Query(max_length=200, description="The provider's variable.")] = None,
    municipalities: Towns = None,
) -> Response:
    """Series in the order of their id, without values."""

    def build() -> tuple[Any, list[int]]:
        rows = registry.series(
            db.conn,
            access,
            source=source,
            quantity=quantity,
            entity=entity,
            kind=kind,
            official=official,
            q=q,
            domain=domain,
            variable=variable,
            municipalities=municipalities,
            after=page.after,
            limit=page.limit + 1,
        )
        rows, following = page.cut(rows, "series_id")
        body = {
            "items": [shape.series(r) for r in rows],
            "next": following,
            "attribution": credits(request, db, {r["source_id"] for r in rows}),
        }
        return body, []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


def one(request: Request, db: Db, access: Any, **by: Any) -> tuple[Any, list[int]]:
    """One series with its latest value as the API gives it, and the source it is from."""
    row = registry.series_one(db.conn, access, **by)
    if row is None:
        raise not_found("series")
    body = shape.series(row, latest=True)
    body["meta"] = shape.meta(row)
    body["attribution"] = credits(request, db, [row["source_id"]])
    return body, [row["source_id"]]


@router.get(
    "/series/by-key",
    response_model=models.SeriesDetail,
    summary="One series by its key",
    responses=NOT_FOUND,
)
def series_by_key(
    request: Request,
    db: Database,
    access: Caller,
    key: Annotated[str, Query(min_length=1, max_length=500, description="The text identifier of the series.")],
) -> Response:
    """The same as `/series/{series_id}`, for who knows the series by its key."""
    return cache.respond(
        request, access, ttl=cache.TTL_LATEST, live=True, build=lambda: one(request, db, access, key=key)
    )


@router.get("/series/days", response_model=models.SeriesDays, summary="Whole series by the day", responses=NOT_FOUND)
def series_days(
    request: Request,
    db: Database,
    access: Caller,
    key: Annotated[list[str], Query(min_length=1, max_length=4, description="The text identifiers of 1 to 4 series.")],
) -> Response:
    """Every day from the first value to the last, None where there is none: the value of a daily series, or the mean of the
    readings of a day (UTC). Series that do not exist, or that the caller may not see, are left out; 404 if none is left."""

    def build() -> tuple[Any, set[int]]:
        found = [r for r in registry.by_day(db.conn, access, key) if r["days"]]
        if not found:
            raise not_found("series")
        first, last = min(min(r["days"]) for r in found), max(max(r["days"]) for r in found)
        every = [first + dt.timedelta(n) for n in range((last - first).days + 1)]
        sources = {int(r["source_id"]) for r in found}
        out = [
            {k: r[k] for k in ("key", "series_id", "entity_id", "unit")}
            | {"values": [None if (v := r["days"].get(d)) is None else round(v, 2) for d in every]}
            for r in found
        ]
        return {"first": first, "series": out, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, live=True, build=build)


@router.get("/series/latest", response_model=models.SeriesLatest, summary="Several series with their latest values")
def series_latest(
    request: Request,
    db: Database,
    access: Caller,
    id: Annotated[list[int], Query(min_length=1, max_length=100, description="Series ids, one parameter for each.")],
) -> Response:
    """For the numbers of a dashboard, in one call. A series that does not exist, or is not the
    caller's to see, is left out. Of a series that reaches into the future, such as tomorrow's price, the
    value that holds now."""

    def build() -> tuple[Any, set[int]]:
        rows = registry.series_with_latest(db.conn, access, sorted(set(id)))
        sources = {r["source_id"] for r in rows}
        body = {"items": [shape.series(r, latest=True) for r in rows], "attribution": credits(request, db, sources)}
        return body, sources

    return cache.respond(request, access, ttl=cache.TTL_LATEST, live=True, build=build)


@router.get(
    "/series/{series_id}",
    response_model=models.SeriesDetail,
    summary="One series with its latest value",
    responses=NOT_FOUND,
)
def series_one(series_id: int, request: Request, db: Database, access: Caller) -> Response:
    """What the series is, its latest value and the one before it."""
    return cache.respond(
        request, access, ttl=cache.TTL_LATEST, live=True, build=lambda: one(request, db, access, series_id=series_id)
    )
