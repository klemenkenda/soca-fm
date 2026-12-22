"""What a chart of one series shows, put together from the other answers."""

from __future__ import annotations

from pydantic import Field

from .alerts import SeriesRule
from .common import Model
from .data import SeriesData
from .forecasts import ForecastRun
from .registry import SeriesDetail


class SeriesChart(Model):
    series: SeriesDetail
    data: SeriesData = Field(description="The values over the last `days` before the last one.")
    rules: list[SeriesRule] = Field(description="The thresholds: the lines across the chart.")
    forecast: ForecastRun | None = Field(
        description="The newest run of the model shown; null when nothing forecasts the series, or the range is long."
    )
    weather_km: float | None = Field(
        description="Set when `forecast` is not ours but ECMWF's, as issued: the kilometres to its grid point."
    )
