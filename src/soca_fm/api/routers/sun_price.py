"""Sun, water and the price of electricity: what the dashboard "sun-price" shows (D-156). All of it is public."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm import sun_price as market
from soca_fm.power_grid import ZONE

from .. import cache, models
from ..deps import Caller, Database, credits
from ..errors import Problem
from ..models.common import ERRORS

router = APIRouter(prefix="/sun-price", tags=["sun-price"], responses=ERRORS)


@router.get("/day", response_model=models.SunPriceDay, summary="Load, output, imports and price on one day")
def day(
    request: Request,
    db: Database,
    access: Caller,
    date: Annotated[dt.date, Query(description="By the clock in Slovenia, from 2015-01-01.")],
) -> Response:
    """By the hour. The source counts more solar plants since 1 September 2025: do not compare the sun over that day."""
    if not market.FIRST_DAY <= date <= dt.datetime.now(ZONE).date():
        raise Problem(422, f"date must be from {market.FIRST_DAY} to today.")

    def build() -> tuple[Any, set[int]]:
        body, sources = market.day(db.conn, access, date)
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


@router.get("/years", response_model=models.SunPriceYears, summary="Price and evening rise in each summer since 2018")
def years(request: Request, db: Database, access: Caller) -> Response:
    """April to September. Load less sun and wind may be compared over the years; load or sun alone may not."""

    def build() -> tuple[Any, set[int]]:
        body, sources = market.years(db.conn, access, dt.datetime.now(ZONE).date())
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_DATA_PAST, build=build)


@router.get("/sun", response_model=models.SunPriceSun, summary="Imports and prices where there is more sun")
def sun(request: Request, db: Database, access: Caller) -> Response:
    """At the same load, water and nuclear output, against the usual for the month and hour. What goes together, not
    what causes what."""

    def build() -> tuple[Any, set[int]]:
        body, sources = market.sun(db.conn, access)
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_DATA_PAST, build=build)
