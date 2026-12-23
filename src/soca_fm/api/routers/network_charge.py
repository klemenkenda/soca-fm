"""The time blocks of the network charge: what the dashboard "network-charge" shows (D-191). All of it is public."""

from __future__ import annotations

import datetime as dt
from typing import Any

from fastapi import APIRouter, Request
from starlette.responses import Response

from soca_fm import network_charge as charge
from soca_fm.power_grid import ZONE

from .. import cache, models
from ..deps import Caller, Database, credits
from ..models.common import ERRORS

router = APIRouter(prefix="/network-charge", tags=["network-charge"], responses=ERRORS)


@router.get("", response_model=models.NetworkCharge, summary="Time blocks and tariffs, against load and price")
def network_charge(request: Request, db: Database, access: Caller) -> Response:
    """The hours of the blocks in three versions, what a household is billed, and the usual day of each year."""

    def build() -> tuple[Any, set[int]]:
        body, sources = charge.years(db.conn, access, dt.datetime.now(ZONE).date())
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_DATA_PAST, build=build)
