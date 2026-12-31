"""What is reckoned from the gauges of a river."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field

from .common import Credit, Mark, Model


class GaugeValue(Model):
    quantity: Literal["discharge", "water_level"]
    series_id: int
    value: float
    unit: str | None
    ts: dt.datetime = Field(description="UTC. May be old when the gauge is silent.")
    marks: list[Mark] | None = Field(None, description="The levels that the owner of the gauge marks there.")
    live: bool = Field(True, description="false: from files handed over now and then, so never the state of now.")


class Gauge(Model):
    entity_id: int
    name: str = Field(examples=["Zminec"])
    newest: list[GaugeValue] = Field(description="The newest flow and level measured there; empty: none.")


class GaugeThere(Gauge):
    river: str | None = Field(description="The river it stands on, as its owner names it.")


class SeriesNow(Model):
    series_id: int
    marks: list[float] = Field(
        description="The numbers of the hazard thresholds that hold for it, such as ARSO's high-water marks, the lowest first."
    )
    ts: dt.datetime | None = Field(description="UTC, of the newest value of the last 9 hours; null: there is none.")
    value: float | None
    before_ts: dt.datetime | None = Field(
        description="UTC, of the last value at least two hours older than the newest one, in the same 9 hours."
    )
    before_value: float | None = Field(description="Against `value` it tells which way the water goes.")


class RiversNow(Model):
    items: list[SeriesNow]
    attribution: list[Credit] = []


class TravelHours(Model):
    median: float
    low: float = Field(description="With `high` it holds the middle half of the waves.")
    high: float


class TravelSpan(Model):
    first: dt.date
    last: dt.date


class TravelTime(Model):
    from_gauge: Gauge = Field(description="The upper gauge.")
    to_gauge: Gauge
    waves: int = Field(description="Flood waves counted, also where they are too few to tell anything.")
    lower_first: int | None = Field(
        description="Of them: the lower gauge did not rise later, as after rain that fell there. null: it cannot be told."
    )
    hours: TravelHours | None = Field(description="null: it cannot be told.")
    below_hours: float | None = Field(description="All that can be told is that it is less than this; else null.")
    spans: list[TravelSpan] = Field(description="Days (UTC) with values fine enough at both gauges.")


class TravelTimes(Model):
    step_minutes: int = Field(description="The spacing of the values: nothing finer can be told.")
    reckoned_at: dt.datetime | None = Field(description="UTC; null before the first count.")
    items: list[TravelTime]
    gauges: list[GaugeThere] = Field(
        [],
        description="With `municipality`: every gauge there that sent something in the last 30 days, also those without a pair.",
    )
    attribution: list[Credit] = []
