"""The burja at Podnanos: the answers of the dashboard "burja" (D-150). Speeds are in m/s, times in UTC."""

from __future__ import annotations

import datetime as dt

from pydantic import Field

from .common import Credit, Model


class BurjaRule(Model):
    """What we count as one storm; our own rule, not ARSO's."""

    gust: float = Field(description="The least gust that counts.")
    from_deg: float
    to_deg: float = Field(description="The wind comes from between these two directions.")
    readings: int = Field(description="At least so many readings of ten minutes.")
    pause_h: float = Field(description="A storm is over after so many hours without such a gust.")


class BurjaUsual(Model):
    """The strongest gust of each ten minutes, over all years: the middle, and where 8 of 10 lie."""

    low: float
    middle: float
    high: float


class BurjaStorm(Model):
    start: dt.datetime = Field(description="The first reading that counts; names the storm in `/burja/storm`.")
    end: dt.datetime
    hours: float
    readings: int = Field(description="How many readings of ten minutes had such a gust.")
    gust: float = Field(description="The strongest.")
    gust_at: dt.datetime


class BurjaStorms(Model):
    rule: BurjaRule
    entity_id: int | None = Field(description="The station; None when it is not in the store.")
    first: dt.datetime | None
    last: dt.datetime | None = Field(description="The newest reading: a storm after it is not counted yet.")
    usual: BurjaUsual | None
    storms: list[BurjaStorm] = Field(description="The oldest first.")
    attribution: list[Credit] = []


class BurjaCourse(Model):
    storm: BurjaStorm
    first: dt.datetime = Field(description="The time of the first value of each list, some hours before the storm.")
    step_s: int
    mean: list[float | None] = Field(description="The mean wind; None where there is no reading.")
    gust: list[float | None]
    direction: list[float | None] = Field(description="Degrees the wind comes from.")
    temperature: list[float | None] = Field(description="°C")
    attribution: list[Credit] = []
