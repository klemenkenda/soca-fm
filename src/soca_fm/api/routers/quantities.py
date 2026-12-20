"""The vocabulary of what is measured."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from starlette.responses import Response

from soca_fm.store.queries import registry

from .. import cache, models
from ..deps import Caller, Database, Lang, named
from ..models.common import ERRORS

router = APIRouter(tags=["quantities"], responses=ERRORS)


@router.get("/quantities", response_model=models.QuantityPage, summary="The quantities")
def quantities(request: Request, db: Database, access: Caller, lang: Lang) -> Response:
    """Every quantity with its canonical unit and its plausible range. `code` is what the other
    endpoints take as `quantity`. The list comes whole: `next` is always null."""

    def build() -> tuple[Any, list[int]]:
        items = [
            {
                "code": r["code"],
                "name": named(r, lang),
                **{k: r[k] for k in ("unit", "setting", "valid_min", "valid_max")},
            }
            for r in registry.quantities(db.conn)
        ]
        return {"items": items, "next": None}, []

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(lang,))
