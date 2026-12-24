"""Sun, water and the price of electricity (D-156). Power is in MW, prices in EUR/MWh, times in UTC, all by the hour."""

from __future__ import annotations

import datetime as dt

from pydantic import Field

from .common import Credit, Model

Values = list[float | None]


class SunPriceDay(Model):
    date: dt.date = Field(description="The day by the clock in Slovenia.")
    first: dt.datetime = Field(description="The time of the first value of each list; one follows every hour.")
    first_day: dt.date
    last_day: dt.date | None = Field(description="The newest day with values; its last hours may be missing.")
    load: Values = Field(description="Without known errors of the source and values below 450 MW.")
    left_out: int = Field(description="Hours without a load, as the source has a wrong value there.")
    kinds: dict[str, Values] = Field(description="Output by kind.")
    imports: Values = Field(description="Over all borders; above 0 into Slovenia.")
    borders: dict[str, Values] = Field(description="Over each border; above 0 into Slovenia.")
    price: Values = Field(description="The day-ahead price, as the mean of the hour.")
    attribution: list[Credit] = []


class EveningRise(Model):
    days: int
    low: int = Field(description="MW; one day in ten has less.")
    middle: int
    high: int = Field(description="MW; one day in ten has more.")


class SunPriceYear(Model):
    """One summer, April to September."""

    year: int
    over: bool = Field(description="False: this summer is not over yet.")
    evening: EveningRise = Field(description="The largest rise of load less sun and wind in three hours of an evening.")
    price: Values = Field(description="The mean price of each hour of the day, 0 to 23, in % of the mean of all 24.")


class SunPriceYears(Model):
    years: list[SunPriceYear]
    left_out: int = Field(description="Hours of these summers without a load, as the source has a wrong value there.")
    attribution: list[Credit] = []


class SunChange(Model):
    place: str = Field(description="`all` borders, or a country; for the prices `IT` is the zone Italy North.")
    change: float = Field(description="Where there is `more_mw` more sun: MW over the border, or EUR/MWh.")
    low: float = Field(description="The 95 % range, from here ...")
    high: float = Field(description="... to here.")


class SunPriceSun(Model):
    more_mw: int
    first: dt.datetime = Field(description="The hours from here ...")
    end: dt.datetime = Field(description="... to before here.")
    studied: dt.date
    left_out: int = Field(description="Hours of the study without a load, as the source has a wrong value there.")
    imports: list[SunChange]
    prices: list[SunChange] | None = Field(description="None while the prices of the neighbours are not in the store.")
    attribution: list[Credit] = []
