"""Forecasts (plan 13, part G): for a series, the newest forecast of one model and its evaluation."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm.registry import series_names
from soca_fm.store.queries import alerts as queries
from soca_fm.store.queries import forecasts as by_group
from soca_fm.store.queries import registry

from .. import cache, models
from ..access import Access
from ..deps import Caller, Database, Db, Lang, Towns, credits
from ..errors import Problem, not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(tags=["forecasts"], responses=ERRORS)


def serving() -> Any:
    try:
        from soca_fm.forecast import serve
    except ImportError as e:  # the extra "forecast" (PyYAML) is not installed on this machine
        raise Problem(503, "Forecasts are not available on this server.") from e
    return serve


def _there(db: Db, access: Access, ids: list[int], municipalities: list[int] | None) -> list[int]:
    """The series of a group, or those of them in the municipalities asked for."""
    return ids if municipalities is None else registry.series_in(db.conn, access, ids, municipalities)


@router.get("/forecasts", response_model=models.ForecastGroups, summary="What is forecast, how fresh and how good")
def forecast_groups(request: Request, db: Database, access: Caller) -> Response:
    """The groups of series that are forecast on a schedule (rivers, air, sea, electricity), as far as
    the caller may see their series. `skill` is from the back-tests, against the simple reference model."""
    serve = serving()

    def build() -> tuple[Any, set[int]]:
        items = serve.groups(db.conn, access, dt.datetime.now(dt.UTC))
        for g in items:
            del g["series"]
            g["skill"] = by_group.skill(db.conn, access, g["id"], g["model"])
            g["errors"] = by_group.typical_error(db.conn, access, g["id"], g["model"])
        return {"items": items}, set()

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


@router.get(
    "/forecasts/{group}/series",
    response_model=models.ForecastSeriesList,
    summary="What the newest forecast says for every series of a group",
    responses=NOT_FOUND,
)
def forecast_series(
    group: str, request: Request, db: Database, access: Caller, lang: Lang, municipalities: Towns = None
) -> Response:
    """Per series the newest measurement and the median of the forecast: in 6 hours, in 24 hours, and the
    highest and the last value it reaches, with the accuracy of the model on history. The whole curve is at `/series/{series_id}/forecast`."""
    serve = serving()

    def build() -> tuple[Any, set[int]]:
        now = dt.datetime.now(dt.UTC)
        found = next((g for g in serve.groups(db.conn, access, now) if g["id"] == group), None)
        if found is None:
            raise not_found("group of forecasts")
        ids = _there(db, access, found["series"], municipalities)
        issued, rows = by_group.series(db.conn, access, group, found["model"], ids, now)
        sources = {r.pop("source_id") for r in rows}
        leads = by_group.LATER_DAYS if found["step_s"] >= 86400 else by_group.FIRST_DAY
        good = by_group.accuracy(db.conn, access, group, found["model"], leads)
        for r in rows:
            r["accuracy"] = good.get(r["series_id"])
            r["name"] = series_names.in_language(r["name"], lang)
        body = {"group": group, "model": found["model"], "issue_time": issued, "items": rows}
        return {**body, "attribution": credits(request, db, sources)}, sources

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(lang,))


@router.get(
    "/forecasts/models/{model}",
    response_model=models.ForecastModel,
    summary="A model: where and how it is run, and how good it was",
    responses=NOT_FOUND,
)
def forecast_model(model: str, request: Request, db: Database, access: Caller) -> Response:
    """For every group the model forecasts: what it is given and how often, its accuracy in the back-tests
    beside the other models of the group and by quantity, and its newest runs."""
    serve = serving()

    def build() -> tuple[Any, set[int]]:
        body = serve.of_model(db.conn, access, model, dt.datetime.now(dt.UTC))
        if body is None:
            raise not_found("model")
        return body, set()

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


@router.get(
    "/forecasts/{group}/curves",
    response_model=models.ForecastCurves,
    summary="A week back and a week ahead of every series of a group, for small charts",
    responses=NOT_FOUND,
)
def forecast_curves(
    group: str, request: Request, db: Database, access: Caller, municipalities: Towns = None
) -> Response:
    """Means of three hours in lists of equal length that all begin at `start`: what was measured
    (`past`) and the forecast (`p10`, `p50`, `p90`), null where there is nothing."""
    serve = serving()

    def build() -> tuple[Any, set[int]]:
        found = next((g for g in serve.groups(db.conn, access, dt.datetime.now(dt.UTC)) if g["id"] == group), None)
        if found is None:
            raise not_found("group of forecasts")
        ids = _there(db, access, found["series"], municipalities)
        start, rows = by_group.curves(db.conn, access, group, found["model"], ids,
                                       dt.timedelta(seconds=found["step_s"]))  # fmt: skip
        return {"group": group, "start": start, "step_s": by_group.CURVE_STEP_S, "items": rows}, set()

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build)


@router.get(
    "/series/{series_id}/forecast",
    response_model=models.SeriesForecast,
    summary="The forecast of a series and how good it has been",
    responses=NOT_FOUND,
)
def series_forecast(
    series_id: int,
    request: Request,
    db: Database,
    access: Caller,
    model: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=100,
            pattern=r"^[A-Za-z0-9_.:-]+$",
            description="Another model than the one shown for the series; one of `models`.",
        ),
    ] = None,
) -> Response:
    """The newest run of one model for the series: the median with the band from the 10th to the
    90th percentile. With it the model's evaluation on this series, by lead time and kept apart by
    origin: `backtest` is the model tried on history, `live` the forecasts as they were issued.
    Skill is counted against the reference model on the same forecasts. A series that nothing
    forecasts answers with `forecast` null and an empty evaluation."""
    serve = serving()

    def build() -> tuple[Any, set[int]]:
        if not queries.series_seen(db.conn, access, series_id):
            raise not_found("series")
        body = serve.of_series(db.conn, series_id, model)
        if model is not None and body["group"] is not None and model not in body["models"]:
            raise not_found("model")
        if body["group"] is None:
            other = serve.beside(db.conn, series_id)
            body["beside"] = other if other and queries.series_seen(db.conn, access, other) else None
        return body, set()

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(model or "",))
