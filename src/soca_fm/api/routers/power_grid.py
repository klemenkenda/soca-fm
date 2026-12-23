"""The electricity of one day: what the dashboard "power-grid" shows (D-176). For users with a grant for ELES or ENTSO-E;
who has none gets ``allowed: false`` and no number."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm import power_grid as power

from .. import cache, models
from ..deps import Caller, Database, credits
from ..errors import Problem
from ..models.common import ERRORS

router = APIRouter(prefix="/power-grid", tags=["power-grid"], responses=ERRORS)


@router.get("/day", response_model=models.PowerDay, summary="Production, use, borders and plants on one day")
def day(
    request: Request,
    db: Database,
    access: Caller,
    date: Annotated[
        dt.date | None,
        Query(
            description="By the clock in Slovenia; without it today, or yesterday while today has less than an hour or its values are old."
        ),
    ] = None,
) -> Response:
    """Every quarter of an hour. The parts end at different times: `until` says when each does.
    The newest quarter of each series is left out, as the sources give it before it is complete."""

    def build() -> tuple[Any, set[int]]:
        body, sources = power.day(db.conn, access, date, dt.datetime.now(dt.UTC))
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


@router.get("/lines", response_model=models.PowerLines, summary="Measured flows on some lines, 2015 to 2017")
def lines(
    request: Request,
    db: Database,
    access: Caller,
    date: Annotated[dt.date, Query(description="A day from 2015-01-01 to 2017-01-15.")],
) -> Response:
    """By the hour. The direction is given only for the lines to Austria and Croatia, where it could be proved."""
    if not power.FROM <= date <= power.TO:
        raise Problem(422, f"date must be from {power.FROM} to {power.TO}.")

    def build() -> tuple[Any, set[int]]:
        body, sources = power.lines(db.conn, access, date)
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_DATA_PAST, build=build)
