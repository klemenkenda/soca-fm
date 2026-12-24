"""Which series are good enough to train a forecasting model with: what the dashboard "training-data" shows (D-207)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from starlette.responses import Response

from soca_fm import training_data as training

from .. import cache, models
from ..deps import Caller, Database, Lang, credits
from ..errors import Problem
from ..models.common import ERRORS
from ..models.training_data import Origin, Theme

router = APIRouter(prefix="/training-data", tags=["training-data"], responses=ERRORS)


def _choice(
    split: Annotated[str | None, Query(max_length=40)] = None,
    min_h: Annotated[float | None, Query(ge=0, le=100, description="Least usable years of an hourly series.")] = None,
    min_d: Annotated[float | None, Query(ge=0, le=100, description="Least usable years of a daily series.")] = None,
    domain: Theme | None = None,
    quantity: Annotated[str | None, Query(max_length=80)] = None,
    step: Annotated[int | None, Query(ge=1, description="Seconds between two values.")] = None,
    licence: Annotated[str | None, Query(max_length=80)] = None,
    state: Annotated[
        Literal["taken", "whole", "short", "train", "left"] | None,
        Query(description="`taken` is `whole`, `short` and `train` together."),
    ] = None,
    reason: Annotated[str | None, Query(max_length=40)] = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
    min_w: Annotated[float | None, Query(ge=0, le=100, description="Least usable years of a weekly series.")] = None,
    origin: Annotated[Origin | None, Query(description="Measured on the ground, or from space.")] = None,
    source: Annotated[str | None, Query(max_length=80)] = None,
) -> training.Choice:
    return training.Choice(
        split,
        min_h,
        min_d,
        domain,
        quantity,
        step,
        licence,
        state,
        reason,
        q,
        min_w=min_w,
        origin=origin,
        source=source,
    )


Choice = Annotated[training.Choice, Depends(_choice)]
Inside = Annotated[bool, Query(description="Also the series that may not be passed on, for who may see them.")]
Space = Annotated[bool, Query(description="Also the series from satellites; `origin=satellite` gives only them.")]
Cursor = Annotated[str | None, Query(max_length=200)]


@router.get("", response_model=models.TrainingData, summary="The proposed data by field")
def proposal(
    request: Request,
    db: Database,
    access: Caller,
    split: Annotated[str | None, Query(max_length=40)] = None,
    min_h: Annotated[float | None, Query(ge=0, le=100)] = None,
    min_d: Annotated[float | None, Query(ge=0, le=100)] = None,
    min_w: Annotated[float | None, Query(ge=0, le=100)] = None,
    origin: Annotated[Origin, Query(description="Whose series are counted; the two are never added up.")] = "measured",
) -> Response:
    """Counts of the usable series the caller may see, for one division of time and one least length."""

    def build() -> tuple[Any, set[int]]:
        body, sources = _found(
            lambda: training.proposal(db.conn, access, training.Choice(split, min_h, min_d, min_w=min_w, origin=origin))
        )
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


@router.get("/series", response_model=models.TrainingSeriesPage, summary="Every series, taken or left out, and why")
def series(
    request: Request,
    db: Database,
    access: Caller,
    lang: Lang,
    choice: Choice,
    sort: Literal["usable", "name", "values", "share"] = "usable",
    cursor: Cursor = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> Response:
    """The usable stretch, the years of values in each part, and the reason where one is left out."""

    def build() -> tuple[Any, set[int]]:
        return _found(lambda: training.series(db.conn, access, choice, lang, sort=sort, cursor=cursor, limit=limit))

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(lang,))


@router.get("/context", response_model=models.TrainingContextPage, summary="Series with others beside them")
def context(
    request: Request,
    db: Database,
    access: Caller,
    lang: Lang,
    choice: Choice,
    cursor: Cursor = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> Response:
    """Usable series, each with those that help to forecast it."""

    def build() -> tuple[Any, set[int]]:
        return _found(lambda: training.context_page(db.conn, access, choice, lang, cursor=cursor, limit=limit))

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(lang,))


@router.get("/list.csv", summary="The chosen series as a list", response_class=Response)
def as_list(
    db: Database, access: Caller, lang: Lang, choice: Choice, inside: Inside = False, satellite: Space = False
) -> Response:
    """No values, only which series, their usable stretch, parts and licence."""
    return _file(
        _found(lambda: training.as_csv(db.conn, access, replace(choice, inside=inside, satellite=satellite), lang)),
        "text/csv",
        "training-data.csv",
    )


@router.get("/card.md", summary="The data card of the chosen series", response_class=Response)
def as_card(
    db: Database, access: Caller, lang: Lang, choice: Choice, inside: Inside = False, satellite: Space = False
) -> Response:
    """What is in the set, how it was chosen, the licence of each source, and the known limits."""
    return _file(
        _found(lambda: training.as_card(db.conn, access, replace(choice, inside=inside, satellite=satellite), lang)),
        "text/markdown",
        "training-data.md",
    )


def _found[T](answer: Callable[[], T]) -> T:
    try:
        return answer()
    except training.NotYet:
        raise Problem(404, "The series are not judged yet.") from None


def _file(text: str, kind: str, name: str) -> Response:
    headers = {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store"}
    return Response(text, media_type=f"{kind}; charset=utf-8", headers=headers)
