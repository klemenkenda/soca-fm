"""The time blocks of the network charge (D-191). Power is in MW, prices of energy in EUR/MWh, tariffs in EUR."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field

from .common import Credit, Model

Values = list[float | None]
Kind = Literal["winter_work", "winter_off", "summer_work", "summer_off"]
Rules = Literal["before", "2024", "2027"]


class ChargeHits(Model):
    grid: dict[str, int] = Field(
        description="By rules: of the highest hours of what the grid brings in, those in block 1."
    )
    use: dict[str, int] = Field(description="The same of what people use.")


class ChargeDay(Model):
    """The usual day of a kind in one year: the middle value of each hour, 0 to 23 by the clock in Slovenia."""

    kind: Kind = Field(description="Winter is November to February; `off` are weekends and days free of work.")
    grid: Values = Field(description="Load less sun and wind: what the grid has to bring in.")
    use: Values = Field(description="Load. Not to be compared over 1 September 2025: since then more sun is counted.")
    price: Values = Field(description="The day-ahead price.")


class ChargeYear(Model):
    year: int
    hits: ChargeHits
    days: list[ChargeDay]


class ChargeRules(Model):
    code: Rules
    first: dt.date | None
    last: dt.date | None
    hours: dict[Kind, list[int]] = Field(
        description="The block of each hour; under the rules `before`, 1 is the higher daily tariff and 2 the lower."
    )


class ChargePrice(Model):
    kw: float = Field(description="EUR for a kW of agreed power in a month.")
    kwh: float


class ChargeMonth(Model):
    work: int = Field(description="Working days.")
    off: int = Field(description="Days off.")
    prices: list[ChargePrice] = Field(description="Of blocks 1 to 5, as billed to a household.")


class ChargeBilled(Model):
    year: int
    rules: Rules
    months: list[ChargeMonth]


class ChargeBefore(Model):
    """The tariff of January to September 2024."""

    kw: float
    day: float
    night: float


class NetworkCharge(Model):
    top: int = Field(description="How many highest hours of a year are looked at.")
    last_day: dt.date | None
    left_out: int = Field(description="Hours left out of the load, as the source has a wrong value there.")
    rules: list[ChargeRules]
    before: ChargeBefore
    billed: list[ChargeBilled] = Field(description="Without VAT and levies.")
    years: list[ChargeYear]
    attribution: list[Credit] = []
