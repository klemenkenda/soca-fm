"""The electricity of one day (D-176). Power is in MW, times are in UTC."""

from __future__ import annotations

import datetime as dt

from pydantic import Field

from .common import Credit, Model

Values = list[float | None]


class PowerAnswer(Model):
    allowed: bool = Field(description="False: the caller may not see these sources; all else is empty.")
    attribution: list[Credit] = []


class PowerUntil(Model):
    """The last value of each part on this day; the parts come at different times."""

    production: dt.datetime | None = None
    borders: dt.datetime | None = Field(None, description="Of the border whose values end first.")


class PlantPower(Model):
    entity_id: int = Field(description="The plant, as in `/map/grid`.")
    kind: str = Field(description="As in `kinds`.")
    mw: Values = Field(description="Below 0 while a pumped-storage plant takes more than it gives.")
    until: dt.datetime | None


class PowerDay(PowerAnswer):
    date: dt.date | None = Field(description="The day by the clock in Slovenia.")
    today: dt.date | None
    first: dt.datetime | None = Field(description="The time of the first value of each list.")
    step_s: int
    kinds: dict[str, Values] = Field(description="Production by kind.")
    use: Values = Field(description="Gross consumption, without pumping; an estimate of ELES.")
    pumping: Values
    borders: dict[str, Values] = Field(description="Measured flow; above 0 out of Slovenia.")
    plants: list[PlantPower] = Field(description="Only those with a series of their own.")
    until: PowerUntil


class LinePower(Model):
    entity_id: int = Field(description="The line, as in `/map/grid`.")
    out: str | None = Field(description="The country that values above 0 flow to; None: the direction is not known.")
    mw: Values = Field(description="All circuits together; without a sign where `out` is None.")


class PowerLines(PowerAnswer):
    first_day: dt.date
    last_day: dt.date
    first: dt.datetime | None
    step_s: int
    lines: list[LinePower]
    borders: dict[str, Values] = Field(description="All measured lines to a country; above 0 out of Slovenia.")
