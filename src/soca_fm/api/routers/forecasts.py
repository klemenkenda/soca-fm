"""Forecasts (plan 13, part G): for a series, the newest forecast of one model and its evaluation."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm.store.queries import alerts as queries

from .. import cache, models
from ..deps import Caller, Database
from ..errors import Problem, not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(tags=["forecasts"], responses=ERRORS)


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
    try:
        from soca_fm.forecast import serve
    except ImportError as e:  # the extra "forecast" (PyYAML) is not installed on this machine
        raise Problem(503, "Forecasts are not available on this server.") from e

    def build() -> tuple[Any, set[int]]:
        if not queries.series_seen(db.conn, access, series_id):
            raise not_found("series")
        body = serve.of_series(db.conn, series_id, model)
        if model is not None and body["group"] is not None and model not in body["models"]:
            raise not_found("model")
        return body, set()

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(model or "",))
