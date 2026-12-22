"""A busy day of the past, for the demonstration on the situation board (D-164). Only reading."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from starlette.responses import Response

from soca_fm.store.queries import demo as queries

from .. import cache, models
from ..deps import Caller, Database, credits
from ..errors import not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(tags=["events"], responses=ERRORS)
TTL = 24 * 3600  # the past does not change; a correction shows the next day


@router.get("/demo", response_model=models.DemoDays, summary="Days of the past that the board can play")
def demo_days(request: Request, db: Database, access: Caller) -> Response:
    """Empty for whoever may not see the interventions of 112, of which such a day is made."""
    return cache.respond(request, access, ttl=TTL, build=lambda: ({"items": queries.days(db.conn, access)}, []))


@router.get(
    "/demo/{code}", response_model=models.DemoDayDetail, summary="A day of the past to play", responses=NOT_FOUND
)
def demo_day(request: Request, db: Database, access: Caller, code: str) -> Response:
    """Interventions by municipality and ten minutes, rain by half hours, and the rivers above a high-water level by the
    mean of the day. Not live, and nothing in it is an alert: no alert is written and nobody is told."""

    def build() -> tuple[Any, list[int]]:
        found = queries.day(db.conn, access, code)
        if found is None:
            raise not_found("day")
        payload, sources = found
        return {**payload, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=TTL, build=build)
