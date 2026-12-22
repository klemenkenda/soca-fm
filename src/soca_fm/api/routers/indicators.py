"""Indicators: numbers with a written definition (plan 16, part B)."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm.indicators import load
from soca_fm.jobs import report
from soca_fm.store.queries import indicators as queries

from .. import cache, models
from ..deps import Caller, Database, Lang, credits
from ..errors import Problem as Refused
from ..errors import not_found
from ..models.common import ERRORS, NOT_FOUND, Problem

router = APIRouter(tags=["indicators"], responses=ERRORS)
DISK_GB = 200  # less free space than this is a warning
SLOW = ("aq_exceedance_days",)  # changes once an hour at most


@router.get("/indicators", response_model=models.IndicatorList, summary="The indicators and their definitions")
def indicators(request: Request, access: Caller, lang: Lang) -> Response:
    """What every number on a dashboard that is more than a measurement means, how it is worked out and by whom."""
    return cache.respond(
        request,
        access,
        ttl=cache.TTL_LIST,
        build=lambda: ({"items": [i.said(lang) for i in load().values()]}, []),
        extra=(lang,),
    )


def _disk() -> dict[str, Any]:
    free = report.snapshot().get("free_gb")
    level = "warning" if free is not None and free < DISK_GB else None
    return {"value": free, "of": None, "level": level, "items": [], "sources": set()}


@router.get(
    "/indicators/{code}",
    response_model=models.Indicator,
    summary="One indicator with its values",
    responses={**NOT_FOUND, 403: {"model": Problem, "description": "An indicator of operation, for operators."}},
)
def indicator(
    code: str,
    request: Request,
    db: Database,
    access: Caller,
    lang: Lang,
    top: Annotated[int, Query(ge=1, le=500, description="How many items.")] = 200,
) -> Response:
    """Worked out from what the caller may see, so two people may get different numbers. Those of kind `series` and
    `widget` have a definition only: 404 here."""
    about = load().get(code)
    if about is None or about.kind != "query":
        raise not_found("indicator")
    if about.scope and not access.has_scope(about.scope):
        raise Refused(403, "This indicator is for operators.")

    def build() -> tuple[Any, set[int]]:
        found = _disk() if code == "disk_free" else queries.VALUES[code](db.conn, access)
        sources = found.pop("sources")
        items = []
        for row in found["items"][:top]:
            names = {k: row.pop(k, None) for k in ("name_en", "name_sl", "detail_en", "detail_sl")}
            other = "en" if lang == "sl" else "sl"
            if "name" not in row:
                row["name"] = names[f"name_{lang}"] or names[f"name_{other}"] or ""
            if "detail" not in row:
                row["detail"] = names[f"detail_{lang}"] or names[f"detail_{other}"]
            row.pop("source_id", None)
            items.append(row)
        body = {
            **about.said(lang),
            **found,
            "items": items,
            "items_total": len(found["items"]),
            "computed_at": dt.datetime.now(dt.UTC),
            "attribution": credits(request, db, sources),
        }
        return body, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST if code in SLOW else 60, build=build, extra=(lang,))
