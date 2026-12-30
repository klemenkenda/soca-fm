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


class DayKinds(Model):
    work: ByHour | None = None
    off: ByHour | None = Field(None, description="Saturdays, Sundays and holidays.")


class GasPlace(Model):
    entity_id: int
    name: str
    lon: float
    lat: float
    series_id: int = Field(description="The series that goes on longest.")
    own: bool = Field(description="In the municipality itself.")
    official: bool
    closed: bool = Field(description="Not public: shown to this reader by their rights.")
    ts: dt.datetime = Field(description="Start of the newest hour.")
    value: float | None = Field(None, description="Its mean, µg/m³; null when it is older than six hours.")
    last_24h: float | None = Field(None, description="Mean of the last 24 hours; null when more than six are missing.")
    highest_8h: float | None = Field(None, description="Highest mean of eight hours that ended in the last 24.")
    by_hour: DayKinds = Field(description="The usual course of a day, over the last 28 days.")
    year_mean: float | None = Field(None, description="NO2: mean of `year`; null with fewer than 310 days.")


class GasLimit(Model):
    who: Literal["eu", "who"]
    over: Literal["hour", "eight_hours", "day", "year"]
    value: float = Field(description="µg/m³")
    times: int | None = Field(None, description="May be exceeded so often a year.")
    from_year: int | None = Field(None, description="Not in force before this year.")


class Gases(Model):
    limits: dict[Literal["no2", "o3"], list[GasLimit]]
    year: int = Field(description="The last whole year.")
    ozone_season: bool = Field(description="April to September: outside it ozone stays low.")
    no2: list[GasPlace]
    o3: list[GasPlace]


class AirNoise(Model):
    at: dt.datetime
    area: Literal["own", "around"]
    limits: dict[Literal["pm10", "pm2_5"], list[DustLimit]]
    places: list[AirPlace]
    official: AirPlace | None = Field(None, description="The nearest official station, wherever it is.")
    inversion_now: bool | None = Field(None, description="Null: not known.")
    heights: list[int] = Field(description="Metres above the sea of the thermometers that tell of an inversion.")
    gases: Gases | None = Field(None, description="Null: no station in the municipality measures one.")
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


class CarPark(Model):
    entity_id: int
    name: str
    lon: float
    lat: float
    own: bool
    series_id: int
    ts: dt.datetime
    free: int | None = Field(None, description="Null: marked as out of order.")
    capacity: int | None = Field(None, description="Null: not known, or fewer than the spaces said to be free.")
    since: dt.datetime = Field(description="Of its first count here.")
    usual: int | None = Field(None, description="Mean in this hour of such days; null below three weeks of counts.")
    days: int = Field(description="So many such days are behind `usual`.")


class CityTraffic(Model):
    at: dt.datetime
    area: Literal["own", "around"]
    day: Literal["work", "off"] = Field(description="What today is.")
    parks: list[CarPark]
    bikes: list[PlaceValues]
    attribution: list[Credit] = []


class WaterDay(Model):
    day: dt.date
    value: float


class WaterPlace(Model):
    entity_id: int
    name: str
    lon: float
    lat: float
    own: bool
    water: str | None = Field(None, description="The river, or the plain that the groundwater lies under.")
    series_id: int
    ts: dt.datetime
    value: float = Field(description="The newest: cm from the surface (negative below it), m³/s, or mm in a day.")
    days: list[WaterDay] = Field(description="Means of whole days in UTC, of rain the sums.")


class WellSeason(Model):
    day: int = Field(description="Day of the year.")
    levels: list[int] = Field(description="As `levels` of the well.")


class WellUsual(Model):
    years: int = Field(description="Years with values at this time of the year, 15 days either way.")
    first: int = Field(description="First year of the archive.")
    last: int
    lower: int = Field(description="In so many of `years` the mean level at this time was lower than now.")
    levels: list[int] = Field(
        description="At this time, cm from the surface: 10, 25, 50, 75 and 90 % of years are lower."
    )
    course: list[WellSeason] = Field(description="The same through the year, every fifth day.")


class Well(WaterPlace):
    surface_known: bool = Field(
        description="Without the height of its surface a level cannot be set beside the archive."
    )
    usual: WellUsual | None = None


class CityWater(Model):
    at: dt.datetime
    area: Literal["own", "around"]
    wells: list[Well]
    rivers: list[WaterPlace]
    rain: list[WaterPlace]
    attribution: list[Credit] = []


class SafetyTown(Model):
    entity_id: int
    name: str
    own: bool
    people: int | None = Field(None, description="Residents by the census of 2021, spread over the buildings.")


class TownInterventions(Model):
    entity_id: int
    kinds: dict[str, list[int]] = Field(description="By kind, the number in each of `years`. `other` holds the rest.")
    rate: float | None = Field(None, description="Per 1,000 inhabitants in the usual year: the median of `rate_years`.")


class MonthCount(Model):
    month: dt.date
    n: int
    usual: int = Field(description="Median of the same month in the five years before.")


class Peak(Model):
    """Of the year with the most among `rate_years`, in the municipality of the portal: when, and what."""

    year: int
    n: int
    month: dt.date = Field(description="With the most in that year.")
    month_n: int
    kind: str | None = Field(None, description="The most frequent in that month; null where that is `other`.")
    kind_n: int | None = None


class Interventions(Model):
    """Of the yearly report of the 112 system; the last year may not be whole (`until`)."""

    years: list[int]
    until: dt.date
    rate_years: list[int] | None = Field(None, description="First and last of the whole years behind `rate`.")
    towns: list[TownInterventions]
    months: list[MonthCount] = Field(description="The last 24 whole months in the municipality of the portal.")
    peak: Peak | None = None


class TownAccidents(Model):
    entity_id: int
    all: list[int]
    injured: list[int] = Field(description="Accidents in which somebody was hurt and nobody died.")
    dead: list[int] = Field(description="Accidents in which somebody died.")
    rate: float | None = None


class Accidents(Model):
    """Of the police; the last year may not be whole (`until`)."""

    years: list[int]
    until: dt.date
    rate_years: list[int] | None = None
    towns: list[TownAccidents]


class Shake(Model):
    event_id: int
    ts: dt.datetime
    magnitude: float | None = None


class Earthquakes(Model):
    """With their epicentre there; nothing is said on whether they were felt."""

    count: int
    first: dt.datetime
    strongest: list[Shake]


class Safety(Model):
    at: dt.datetime
    area: Literal["own", "around"]
    towns: list[SafetyTown] = Field(description="The municipality of the portal first.")
    interventions: Interventions | None = None
    accidents: Accidents | None = None
    earthquakes: Earthquakes | None = None
    since: dict[str, dt.datetime] = Field(description="By source, from when its events are collected.")
    attribution: list[Credit] = []
