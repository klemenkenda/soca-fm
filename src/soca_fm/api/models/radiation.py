"""Natural radiation and the weather: the answers of the dashboard "radioactivity" (D-155). Dose rates are in nSv/h."""

from __future__ import annotations

import datetime as dt

from pydantic import Field

from .common import Credit, Model


class RadiationAnswer(Model):
    allowed: bool = Field(description="False: the caller may not see the network of stations; all else is empty.")
    attribution: list[Credit] = []


class UsualLevel(Model):
    """Of late summer 2026, without snow: the middle, and where 8 of 10 readings lie."""

    low: float
    middle: float
    high: float


class RainCase(Model):
    entity_id: int
    name: str
    start: dt.datetime
    usual: UsualLevel
    factor: float = Field(description="The rule: this times the square root of the mm is the typical highest rise.")
    dose: list[float | None] = Field(description="Every 10 minutes; None where there is no reading.")
    rain: list[float | None] = Field(description="mm in each half hour, measured by ARSO at the same place.")


class RadiationRain(RadiationAnswer):
    cases: list[RainCase]


class SnowSeason(Model):
    entity_id: int
    name: str
    shows: bool = Field(description="Whether the level falls under snow at this place.")
    year: int = Field(description="The year in which the winter begins.")
    first: dt.date
    dose: list[float | None] = Field(description="The median of each day (UTC).")
    depth: list[float | None] = Field(description="cm of snow in the morning, measured by ARSO at the same place.")


class RadiationSnow(RadiationAnswer):
    winters: list[SnowSeason]


class NightPlace(Model):
    entity_id: int
    name: str
    start: dt.datetime
    dose: list[float | None] = Field(description="Every half hour.")
    wind: list[float | None] = Field(description="m/s in each half hour, measured by ARSO at the same place.")


class RadiationNights(RadiationAnswer):
    places: list[NightPlace]


class NetworkStation(Model):
    entity_id: int
    name: str
    lon: float
    lat: float
    elevation_m: float | None = Field(None, description="Of the ARSO station at the same place, where there is one.")
    usual: UsualLevel
    values: list[float | None] = Field(description="Every half hour while a rain front crossed the country.")


class RadiationStations(RadiationAnswer):
    start: dt.datetime | None = None
    stations: list[NetworkStation]


class PlayPlace(Model):
    entity_id: int
    name: str
    usual: UsualLevel
    afternoon: float = Field(
        description="The middle of the values from 12 to 15 UTC in the same weeks: what `still` is counted from."
    )
    factor: float = Field(description="As in `RainCase`.")
    still: list[float] | None = Field(
        None, description="Percent above the afternoon in still nights, for each hour from 12 UTC on."
    )
    still_range: list[float] | None = Field(None, description="Where 8 of 10 such nights lie before dawn, in percent.")


class RainCourse(Model):
    """The course of a rain as shares of its rule, every half hour from its beginning."""

    up_to_h: float = Field(
        description="For rains that last as long as this, and longer than those of the course before."
    )
    mean: list[float]
    low: list[float]
    high: list[float]


class RadiationRules(RadiationAnswer):
    places: list[PlayPlace]
    courses: list[RainCourse]
    rain_mm: list[float] | None = Field(None, description="From and to how many mm the rule for rain holds.")
    snow_cm: list[float] | None = Field(None, description="From and to how many cm the rule for snow holds.")
