"""What the overview map draws beneath the data."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request
from starlette.responses import Response

from soca_fm.store.queries import registry

from .. import cache, models
from ..deps import Caller, Database
from ..models.common import ERRORS

router = APIRouter(tags=["map"], responses=ERRORS)

TTL_BASE = 6 * 3600  # the outlines change when the registry does, rarely


def _shapes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**r, "geometry": json.loads(r["geometry"])} for r in rows if r["geometry"]]


@router.get("/map/base", response_model=models.MapBase, summary="The country, its municipalities and larger rivers")
def map_base(request: Request, db: Database, access: Caller) -> Response:
    """Outlines for a map of Slovenia drawn without tiles: the country, the 212 municipalities and
    the watercourses longer than 40 km, simplified to a few thousand points (about 300 m)."""

    def build() -> tuple[Any, list[int]]:
        base = registry.map_base(db.conn, access)
        return {
            "country": json.loads(base["country"]) if base["country"] else None,
            "municipalities": _shapes(base["municipalities"]),
            "rivers": _shapes(base["rivers"]),
            "bands": [{"km": b["km"], "geometry": json.loads(b["geometry"])} for b in base["bands"] if b["geometry"]],
        }, []

    return cache.respond(request, access, ttl=TTL_BASE, build=build)


@router.get("/map/sites", response_model=models.MapSites, summary="Every place with series, for the map")
def map_sites(request: Request, db: Database, access: Caller) -> Response:
    """The places the caller may see series of, with their position and their series counted by
    kind and source: what the map's tree of layers and its markers need in one answer."""

    def build() -> tuple[Any, list[int]]:
        return registry.map_sites(db.conn, access), []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)
