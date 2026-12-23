"""The Ljubljana basin under an inversion: the answers of the dashboard "basin" (D-189)."""

from __future__ import annotations

import datetime as dt

from pydantic import Field

from .common import Credit, Model


class BasinUsual(Model):
    """The daily mean of PM10 from November to February: the middle, and where 8 of 10 days lie."""

    low: float
    middle: float
    high: float
    first: int = Field(description="The year in which the first winter of these begins.")
    last: int = Field(description="The year in which the last one ends.")


class BasinValues(Model):
    """Lists of equal length; None where too little was measured."""

    city: list[float | None] = Field(description="Temperature in Bežigrad, 299 m, °C.")
    hill: list[float | None] = Field(description="Temperature at Topol, 692 m, °C.")
    mountain: list[float | None] = Field(description="Temperature on Krvavec, 1742 m, °C.")
    wind: list[float | None] = Field(description="Mean wind in Bežigrad, m/s.")
    rain: list[float | None] = Field(description="Rain or melted snow in Bežigrad, mm.")
    pm10: list[float | None] = Field(description="PM10 in Bežigrad, µg/m³.")


class BasinDays(BasinValues):
    year: int = Field(description="The winter begins in November of this year.")
    first: dt.date = Field(description="The day of the first values; the others follow day by day.")


class BasinWinters(Model):
    usual: BasinUsual | None
    winters: list[BasinDays] = Field(description="November to February, by the day in Slovenia; the oldest first.")
    attribution: list[Credit] = []


class BasinWinter(BasinValues):
    year: int
    first: dt.datetime = Field(description="The hour of the first values; the others follow hour by hour.")
    forecast_of: int | None = Field(
        description="The series that `/series/{series_id}/forecast` goes on with; None for a winter that is over."
    )
    attribution: list[Credit] = []
