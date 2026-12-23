"""Natural radiation and the weather: what the dashboard "radioactivity" shows (D-155).

The network of URSJV states no licence: its values are for users with a grant. Who has none gets ``allowed: false``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Request
from starlette.responses import Response

from soca_fm import radiation as examples

from .. import cache, models
from ..deps import Caller, Database, Db, credits
from ..models.common import ERRORS

router = APIRouter(prefix="/radiation", tags=["radiation"], responses=ERRORS)


def _answer(request: Request, db: Db, access: Any, part: Callable[..., tuple[dict[str, Any], set[int]]]) -> Response:
    def build() -> tuple[Any, set[int]]:
        body, sources = part(db.conn, access)
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_DATA_PAST, build=build)


@router.get("/rain", response_model=models.RadiationRain, summary="Dose rate and rain in chosen rains")
def rain(request: Request, db: Database, access: Caller) -> Response:
    """Rain washes the decay products of radon out of the air: the dose rate at the ground rises for some hours."""
    return _answer(request, db, access, examples.rain)


@router.get("/snow", response_model=models.RadiationSnow, summary="Dose rate and snow in chosen winters")
def snow(request: Request, db: Database, access: Caller) -> Response:
    """Snow shields what comes from the ground. By the day, October to May, where dose rate and depth are both measured."""
    return _answer(request, db, access, examples.snow)


@router.get("/nights", response_model=models.RadiationNights, summary="Dose rate and wind in chosen still nights")
def nights(request: Request, db: Database, access: Caller) -> Response:
    """Without wind the level is higher before dawn than in the afternoon, probably from radon that gathers near the ground."""
    return _answer(request, db, access, examples.nights)


@router.get("/stations", response_model=models.RadiationStations, summary="Every station during one rain front")
def stations(request: Request, db: Database, access: Caller) -> Response:
    """The place, the height and the usual level of each station, and its course while a front crossed the country."""
    return _answer(request, db, access, examples.stations)


@router.get(
    "/rules", response_model=models.RadiationRules, summary="What the what-if on natural radiation calculates with"
)
def rules(request: Request, db: Database, access: Caller) -> Response:
    """Our own rules from the study of 2025 and 2026 (D-154), and the usual level of the places one can choose."""
    return _answer(request, db, access, examples.rules)
