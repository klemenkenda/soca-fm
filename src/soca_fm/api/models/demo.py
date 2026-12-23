"""A busy day of the past, for the demonstration on the situation board."""

from __future__ import annotations

import datetime as dt

from pydantic import Field

from .common import Credit, Model


class DemoDay(Model):
    code: str = Field(examples=["flood-2023"])
    day: dt.date
    interventions: int = Field(description="Of 112, all day, as far as the caller may see them.")


class DemoDays(Model):
    items: list[DemoDay] = Field(description="Empty for a caller who may not see interventions.")


class DemoPlace(Model):
    municipality_id: int | None = Field(None, description="Null: interventions without a municipality.")
    name: str | None = None
    counts: list[list[int]] = Field(description="`[step, interventions]`, steps with none left out.")


class DemoRain(Model):
    name: str
    lon: float
    lat: float
    mm: list[float | None] = Field(description="The 48 half hours of the day; null where nothing was measured.")


class DemoRiver(Model):
    entity_id: int
    name: str
    lon: float
    lat: float
    quantity: str
    unit: str | None = None
    value: float = Field(description="The mean of the day.")
    level: int = Field(description="The highest high-water level that the mean of the day lies above, 1 to 3.")
    threshold: float


class DemoDayDetail(DemoDay):
    start: dt.datetime
    end: dt.datetime
    step_min: int = Field(description="Minutes in a step of `places`.")
    middle_day: float | None = Field(None, description="Interventions on the middle day of that year.")
    places: list[DemoPlace]
    rain: list[DemoRain]
    rivers: list[DemoRiver] = Field(
        description="Worked out afterwards from daily means: the hour at which a level was passed is not known."
    )
    attribution: list[Credit] = []
