"""A busy day of the past, for the situation board to show."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field

from .common import Credit, Model


class DemoDays(Model):
    items: list[dt.date] = Field(description="Empty for a caller who may not see interventions.")


class DemoEvents(Model):
    """The events by column, in the order in which they began."""

    type: list[int] = Field(description="Place of the type in `types`.")
    minute: list[int] = Field(description="Minutes from the start of the day; negative: the day before.")
    entity_id: list[int | None] = Field(description="Of an intervention the municipality.")
    lon: list[float | None]
    lat: list[float | None]
    magnitude: list[float | None]


class DemoGauge(Model):
    entity_id: int
    place: str
    lon: float
    lat: float
    quantity: str
    unit: str | None = None
    value: float = Field(description="The mean of the day.")
    passed: int = Field(description="The highest high-water level that the mean of the day lies above, 1 to 3.")
    level: Literal["warning", "alarm"] = Field(description="As the rules of the live alerts have it.")
    threshold: float


class DemoExpected(Model):
    """What our model would have warned of: a replay made afterwards (D-104). Neither the model nor this system ran then."""

    entity_id: int
    place: str
    lon: float
    lat: float
    quantity: str
    unit: str | None = None
    minute: int = Field(description="Minutes from the start of the day at which the forecast could have been known.")
    issued: dt.date
    expected_day: dt.date = Field(description="The first day whose mean was expected above the threshold.")
    probability: float
    median: float = Field(description="The median forecast of the mean of that day.")
    threshold: float


class DemoDay(Model):
    day: dt.date
    start: dt.datetime
    end: dt.datetime
    types: list[str]
    events: DemoEvents
    gauges: list[DemoGauge] = Field(
        description="Worked out afterwards from daily means: the hour at which a level was passed is not known."
    )
    expected: list[DemoExpected]
    attribution: list[Credit] = []
