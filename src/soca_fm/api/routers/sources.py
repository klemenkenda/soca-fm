"""Where the data comes from, and under which terms."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from starlette.responses import Response

from soca_fm.store.queries import registry

from .. import cache, models
from ..deps import Caller, Database
from ..errors import not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(tags=["sources"], responses=ERRORS)


def _item(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k != "source_id"}


@router.get("/sources", response_model=models.SourcePage, summary="The sources")
def sources(request: Request, db: Database, access: Caller) -> Response:
    """Every source the caller may see, with its licence, how to credit it, and the number and the
    time span of its series. The list is short and comes whole: `next` is always null. `total`
    counts every source and series there is, so that a caller knows how much lies beyond the list."""

    def build() -> tuple[Any, list[int]]:
        items = [_item(r) for r in registry.sources(db.conn, access)]
        return {"items": items, "next": None, "total": registry.totals(db.conn)}, []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


GROWTH_DAYS = 8


@router.get("/growth", response_model=models.Growth, summary="How many values and events came each day")
def growth(request: Request, db: Database, access: Caller) -> Response:
    """Of each of the last eight spans of 24 hours, the oldest first, so that the last can be compared with
    the one before. Counts of everything, also of what the caller may not see."""

    def build() -> tuple[Any, list[int]]:
        return registry.growth(db.conn, GROWTH_DAYS), []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


@router.get(
    "/sources/{name}",
    response_model=models.SourceDetail,
    summary="One source",
    responses=NOT_FOUND,
)
def source(name: str, request: Request, db: Database, access: Caller) -> Response:
    """One source by its name, as in the list."""

    def build() -> tuple[Any, list[int]]:
        found = registry.sources(db.conn, access, name=name)
        if not found:
            raise not_found("source")
        return _item(found[0]), []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)
