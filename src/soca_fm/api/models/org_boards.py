"""The dashboards made for portals (D-237)."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field

from .common import Credit, Model


class DayValue(Model):
    day: dt.date
    value: float | None = Field(None, description="None: too few hours of the day came.")


class ByHour(Model):
    days: int = Field(description="So many days are behind it.")
    means: list[float | None] = Field(description="From 0 to 23 o'clock in Slovenia, each hour by its start.")


class Compared(Model):
    """The dust in some hours of the last 28 days, and in the others."""

    hours: int
    hours_else: int
    mean: float
    mean_else: float


class Season(Model):
    days: int
    mean: float


class Dust(Model):
    series_id: int
    ts: dt.datetime = Field(description="Start of the newest hour.")
    value: float | None = Field(None, description="Its mean, µg/m³.")
    last_24h: float | None = Field(None, description="Mean of the last 24 hours; null when more than six are missing.")
    days: list[DayValue] = Field(description="The last 14 whole days.")
    by_hour: ByHour | None = None
    calm: Compared | None = Field(None, description="With less than 1 m/s of wind at the same place.")
    inversion: Compared | None = Field(None, description="While it was warmer 100 to 700 m higher up.")
    first: dt.date | None = Field(
        None, description="First day behind `weekdays` and `seasons`, at most five years ago."
    )
    last: dt.date | None = None
    weekdays: list[float] | None = Field(None, description="Means from Monday to Sunday; from four weeks on.")
    seasons: list[Season] | None = Field(None, description="October to April, then May to September.")


class Wind(Model):
    ts: dt.datetime
    value: float | None = Field(None, description="m/s, mean of the hour.")


class AirPlace(Model):
    entity_id: int
    name: str
    lon: float
    lat: float
    own: bool = Field(description="In the municipality itself.")
    official: bool = Field(description="False: a small sensor, not to be judged by the limits as a station is.")
    pm10: Dust | None = None
    pm2_5: Dust | None = None
    wind: Wind | None = None


class NoisePlace(Model):
    entity_id: int
    name: str
    lon: float
    lat: float
    own: bool
    all_day: list[DayValue] = Field(description="Level of day, evening and night (Lden), dB(A).")
    night: list[DayValue] = Field(description="Level at night, dB(A).")


class DustLimit(Model):
    who: Literal["eu", "who"]
    value: float = Field(description="Mean of a day, µg/m³.")
    from_year: int | None = Field(None, description="Not in force before this year.")


class AirNoise(Model):
    at: dt.datetime
    area: Literal["own", "around"]
    limits: dict[Literal["pm10", "pm2_5"], list[DustLimit]]
    places: list[AirPlace]
    official: AirPlace | None = Field(None, description="The nearest official station, wherever it is.")
    inversion_now: bool | None = Field(None, description="Null: not known.")
    heights: list[int] = Field(description="Metres above the sea of the thermometers that tell of an inversion.")
    noise: list[NoisePlace]
    attribution: list[Credit] = []


class RoadPace(Model):
    ts: dt.datetime
    speed: int | None = Field(None, description="km/h, weighted by the vehicles; null when none passed.")
    usual_speed: int | None = Field(None, description="In free traffic: 85th percentile of the hours of 14 days.")


class RoadHour(Model):
    ts: dt.datetime = Field(description="Start of the newest whole hour.")
    vehicles: int
    usual: int | None = Field(None, description="Mean of the same hour on days of the same kind.")
    days: int = Field(description="So many such days are behind `usual`.")


class RoadCourse(Model):
    days: int
    means: list[int | None] = Field(description="Vehicles in each hour from 0 to 23 o'clock in Slovenia.")


class RoadUsual(Model):
    work: RoadCourse | None = Field(None, description="Workdays; null below three days.")
    off: RoadCourse | None = Field(None, description="Saturdays, Sundays and holidays; null below three days.")


class RoadDirection(Model):
    name: str
    series_id: int = Field(description="Of one of its lanes.")
    now: RoadPace | None = None
    hour: RoadHour | None = None
    today: list[int | None] = Field(description="Vehicles in the whole hours of today, from midnight.")
    usual: RoadUsual


class RoadCounter(Model):
    entity_id: int
    name: str
    lon: float
    lat: float
    own: bool
    road: str | None = None
    directions: list[RoadDirection]


class PlaceValue(Model):
    series_id: int
    ts: dt.datetime
    value: float | None = Field(None, description="Null: marked as out of order.")
    unit: str | None = None


class PlaceValues(Model):
    entity_id: int
    name: str
    lon: float
    lat: float
    own: bool
    docks: float | None = None
    values: dict[str, PlaceValue] = Field(description="By the code of the quantity.")


class RoadsBikes(Model):
    at: dt.datetime
    area: Literal["own", "around"]
    day: Literal["work", "off"] = Field(description="What today is.")
    counters: list[RoadCounter]
    bikes: list[PlaceValues]
    weather: list[PlaceValues] = Field(description="Stations beside roads.")
    attribution: list[Credit] = []
