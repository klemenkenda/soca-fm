"""The burja at Podnanos: every storm since 2015, and the course of one (D-150). All of it is public."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm import burja as wind

from .. import cache, models
from ..deps import Caller, Database, credits
from ..errors import Problem
from ..models.common import ERRORS

router = APIRouter(prefix="/burja", tags=["burja"], responses=ERRORS)


@router.get("/storms", response_model=models.BurjaStorms, summary="Every storm of burja at Podnanos")
def storms(request: Request, db: Database, access: Caller) -> Response:
    """Counted by our own rule, which the answer carries: with another rule there are more or fewer."""

    def build() -> tuple[Any, set[int]]:
        body, sources = wind.storms(db.conn, access)
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_DATA_PAST, build=build)


@router.get("/storm", response_model=models.BurjaCourse, summary="The course of one storm")
def storm(
    request: Request,
    db: Database,
    access: Caller,
    start: Annotated[dt.datetime, Query(description="The `start` of a storm in `/burja/storms`.")],
) -> Response:
    """Wind, gusts, direction and temperature every ten minutes, with some hours before and after."""
    if start.tzinfo is None:
        raise Problem(422, "start needs a time zone, for example 2017-11-15T04:10:00Z.")

    def build() -> tuple[Any, set[int]]:
        found = wind.course(db.conn, access, start)
        if found is None:
            raise Problem(404, "No storm begins at this time.")
        body, sources = found
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_DATA_PAST, build=build)
