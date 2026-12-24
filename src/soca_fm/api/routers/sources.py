"""Where the data comes from, and under which terms."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from starlette.responses import Response

from soca_fm.registry.plain import words
from soca_fm.store.queries import registry

from .. import cache, models, uses
from ..deps import Caller, Database, Lang
from ..errors import not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(tags=["sources"], responses=ERRORS)


def _item(row: dict[str, Any], lang: str) -> dict[str, Any]:
    item = {k: v for k, v in row.items() if k != "source_id"}
    said = words().get(row["name"])  # the registry has its titles in English only
    return {**item, "title": said["name_sl"]} if lang == "sl" and said else item


@router.get("/sources", response_model=models.SourcePage, summary="The sources")
def sources(request: Request, db: Database, access: Caller, lang: Lang) -> Response:
    """Every source the caller may see, with its licence, how to credit it, and the number and the
    time span of its series. The list is short and comes whole: `next` is always null. `total`
    counts every source and series there is, so that a caller knows how much lies beyond the list."""

    def build() -> tuple[Any, list[int]]:
        items = [_item(r, lang) for r in registry.sources(db.conn, access)]
        return {"items": items, "next": None, "total": registry.totals(db.conn)}, []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(lang,))


@router.get("/arrivals", response_model=models.Arrivals, summary="When each source came, and what it is used for")
def arrivals(request: Request, db: Database, access: Caller, lang: Lang) -> Response:
    """The sources the caller may see, the newest first, each with the moment its first data were in the
    system (the time of the oldest file kept of it), what it brings in plain words, how much there is of it, and what
    is made with it: the forecasts of its series, those that read it, and the dashboards that show it. Of these too
    only what the caller may see. A source whose first data have not been found yet comes last, without a time."""

    def build() -> tuple[Any, list[int]]:
        return uses.arrivals(db.conn, access, lang), []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(lang,))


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
def source(name: str, request: Request, db: Database, access: Caller, lang: Lang) -> Response:
    """One source by its name, as in the list."""

    def build() -> tuple[Any, list[int]]:
        found = registry.sources(db.conn, access, name=name)
        if not found:
            raise not_found("source")
        return _item(found[0], lang), []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(lang,))
