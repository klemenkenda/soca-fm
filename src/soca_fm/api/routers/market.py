"""What flats and houses are sold for (D-159, D-161): medians and counts only, no single sale."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from starlette.responses import Response

from soca_fm import market

from .. import cache, models
from ..deps import Caller, Database, credits
from ..models.common import ERRORS

router = APIRouter(tags=["property"], responses=ERRORS)


@router.get("/property", response_model=models.Property, summary="Flats and houses sold, by municipality and year")
def property_years(request: Request, db: Database, access: Caller) -> Response:
    """Whole calendar years only: a month is written about four months after its end, as sales are registered late.
    GURS changed how sales are reported in the second half of 2013 and the first half of 2015."""

    def build() -> tuple[Any, set[int]]:
        body, sources = market.years(db.conn, access)
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_DATA_PAST, build=build)
