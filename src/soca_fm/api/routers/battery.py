"""What a battery at the grid earns with the day-ahead price (D-200). A job works it out; here it is only read."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm import battery
from soca_fm.battery.defaults import DEFAULTS

from .. import cache, models
from ..deps import Caller, Database, credits
from ..errors import Problem
from ..models.battery import Grid
from ..models.common import ERRORS

router = APIRouter(prefix="/battery", tags=["battery"], responses=ERRORS)
NOT_YET = "The earnings of the battery are not worked out yet."


@router.get("", response_model=models.Battery, summary="What a battery earns in a year, for each kWh of it")
def earnings(request: Request, db: Database, access: Caller) -> Response:
    """The last 365 days of prices, by the rules of the network charge that hold today. Not financial advice."""

    def build() -> tuple[Any, set[int]]:
        found = battery.answer(db.conn, access)
        if found is None:
            raise Problem(404, NOT_YET)
        body, sources = found
        return {**body, "defaults": DEFAULTS, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


@router.get("/days", response_model=models.BatteryDays, summary="The plan of every day, by the hour")
def days(
    request: Request,
    db: Database,
    access: Caller,
    hours: Annotated[Literal["1", "2", "4"], Query(description="In how many hours the battery is empty.")] = "2",
    grid: Annotated[Grid, Query(description="As in `/battery`.")] = "lv",
) -> Response:
    """Of the plans made after the prices are out. An hour that the day does not have is null."""

    def build() -> tuple[Any, set[int]]:
        found = battery.day_plans(db.conn, access, int(hours), grid)
        if found is None:
            raise Problem(404, NOT_YET)
        body, sources = found
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)
