"""The Ljubljana basin under an inversion: every winter day, and one winter by the hour (D-189). All of it is public."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm import basin

from .. import cache, models
from ..deps import Caller, Database, credits
from ..errors import Problem
from ..models.common import ERRORS

router = APIRouter(prefix="/basin", tags=["basin"], responses=ERRORS)


@router.get("/winters", response_model=models.BasinWinters, summary="Temperature inversions and dust in Ljubljana")
def winters(request: Request, db: Database, access: Caller) -> Response:
    """Every day from November to February since 2023. An inversion is a day with `mountain` above `city`."""

    def build() -> tuple[Any, set[int]]:
        body, sources = basin.winters(db.conn, access, dt.datetime.now(basin.ZONE).date())
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


@router.get("/winter", response_model=models.BasinWinter, summary="One of these winters by the hour")
def winter(
    request: Request,
    db: Database,
    access: Caller,
    year: Annotated[int, Query(description="The year in which the winter begins.")],
) -> Response:
    """Hourly means at three heights, wind, rain and dust from 1 November. An hour without a value is null, not filled.

    Up to 2025 the dust is known by the day only: its hours are null, and the days are in `/basin/winters`.
    `forecast_of` is the series whose forecast goes on where the dust ends.
    """

    def build() -> tuple[Any, set[int]]:
        found = basin.winter(db.conn, access, year, dt.datetime.now(dt.UTC))
        if found is None:
            raise Problem(404, "There is no such winter here.")
        body, sources = found
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)
