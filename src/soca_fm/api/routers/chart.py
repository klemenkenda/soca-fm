"""What a chart of one series shows, in one answer: a dashboard with many charts asks once for each."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from starlette.responses import Response

from soca_fm.rules import engine
from soca_fm.store.queries import forecasts as by_group

from .. import cache, models
from ..deps import Caller, Database, Lang, credits
from ..errors import Problem
from ..models.common import ERRORS, NOT_FOUND
from . import data, forecasts, series

router = APIRouter(tags=["series"], responses=ERRORS)

WEATHER_AHEAD = dt.timedelta(days=5)
FORECAST_DAYS = 31  # a forecast of some days would be a speck on a chart of a year


def _span(row: dict[str, Any], days: int) -> tuple[dt.datetime, dt.datetime]:
    """The range ends at the last value of the series, not now: an archive that ended in 2024 shows 2024."""
    last = row["last_ts"] or dt.datetime.now(dt.UTC)
    start = last - dt.timedelta(days=days)
    if row["first_ts"] is not None:
        start = max(start, row["first_ts"])
    return start, last + dt.timedelta(seconds=1)  # the end is not part of the answer


@router.get(
    "/series/{series_id}/chart",
    response_model=models.SeriesChart,
    summary="What a chart of a series shows, in one answer",
    responses=NOT_FOUND,
)
def series_chart(
    series_id: int,
    request: Request,
    db: Database,
    access: Caller,
    lang: Lang,
    days: Annotated[int, Query(ge=1, le=366, description="How far back from the last value of the series.")] = 7,
    max_points: Annotated[int, Query(ge=10, le=5_000, description="As for `/series/{series_id}/data`.")] = 1500,
) -> Response:
    """The series with its latest value, its values over the last `days` before that value, its
    thresholds and its newest forecast: the answers of `/series/{series_id}`, `/data`, `/rules` and
    `/forecast` together. A temperature or wind that we do not forecast has ECMWF's forecast for the nearest
    grid point, and `weather_km` says how far that is. `forecast` is null when there is neither, and for
    more than 31 days."""

    def build() -> tuple[Any, list[int]]:
        about, sources = series.one(request, db, access, series_id=series_id)  # not found: not the caller's to see
        lo, hi = _span(about, days)
        curve, _ = data.values(request, db, access, series_id, lo, hi, "auto", max_points)
        body = {
            "series": about,
            "data": curve,
            "rules": engine.series_rules(db.conn, series_id, lang),
            "forecast": None,
            "weather_km": None,
        }
        if days > FORECAST_DAYS:
            return body, sources
        try:
            ours = forecasts.serving().of_series(db.conn, series_id, evaluated=False)
        except Problem:  # this server has no forecasts of ours
            ours = {"group": None, "forecast": None}
        body["forecast"] = ours["forecast"]
        if ours["group"] is None and (ecmwf := by_group.weather_ahead(db.conn, access, series_id, WEATHER_AHEAD)):
            body["forecast"], body["weather_km"] = ecmwf["forecast"], ecmwf["km"]
            sources = [*sources, ecmwf["source_id"]]
            curve["attribution"] = credits(request, db, sources)
        return body, sources

    return cache.respond(request, access, ttl=cache.TTL_DATA_OPEN, live=True, build=build, extra=(lang,))
