"""What a battery at the grid earns with the day-ahead price (D-200). EUR, without VAT; sums are for each kWh of battery."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field

from .common import Credit, Model

Grid = Literal["lv_line", "lv", "mv", "mv_free"]


class BatteryAssumed(Model):
    round_trip: float = Field(description="Share of the energy that comes out again.")
    cycles_a_day: float = Field(description="At most.")
    smallest_power: float = Field(
        description="Least agreed power in block 1, as a share of the connection above 43 kW."
    )
    smallest_kw: float = Field(description="And never less than this. Smaller batteries do not scale.")
    fee: float = Field(description="EUR/MWh bought that the plans reckon with.")


class BatteryMonth(Model):
    month: int = Field(ge=1, le=12, description="A month begun in one year and ended in the next is one.")
    income: float = Field(description="Sold less bought.")


class BatteryCase(Model):
    hours: int = Field(description="In how many hours the battery is empty at full power: 1, 2 or 4.")
    grid: Grid = Field(
        description="`lv_line`: on a low-voltage line (group 0); `lv`: directly at the low-voltage busbar of a transformer station (group 1); `mv`: on a medium-voltage line "
        "(group 2); `mv_free`: the same in the first three years without network charge."
    )
    strategy: Literal["published", "max"] = Field(
        description="`published`: a plan for each day after its prices are out, empty at midnight. `max`: all prices of the "
        "year known on its first day; nobody can reach it."
    )
    bought: float
    sold: float
    network_energy: float = Field(description="Network charge for the energy bought.")
    network_power: float = Field(description="Network charge for the agreed power.")
    charged_kwh: float
    cycles: float
    months: list[BatteryMonth]
    limits: list[float] | None = Field(
        description="Agreed power in blocks 1 to 5, as a share of the battery's power; null without a network charge."
    )


class BatteryDefault(Model):
    code: str = Field(description="Fixed.", examples=["battery_price"])
    value: float
    unit: str
    low: float
    high: float
    estimate: bool = Field(description="An estimate, not taken from a rule or a price list.")
    basis_en: str
    basis_sl: str
    as_of: dt.date


class Battery(Model):
    first_day: dt.date
    last_day: dt.date
    days: int = Field(description="Days with all prices.")
    missing: list[dt.date] = Field(description="Days in between without them; nothing is put in their place.")
    whole_year: bool = Field(description="False: too many days are missing, and there are no cases.")
    computed_at: dt.datetime
    rules: Literal["before", "2024", "2027"] = Field(
        description="Of the network charge, as in `/network-charge`; for all the days."
    )
    rules_since: dt.date
    prices_of: int = Field(description="The year whose prices of the network charge are used, for all the days.")
    battery: BatteryAssumed
    cases: list[BatteryCase]
    defaults: list[BatteryDefault]
    attribution: list[Credit] = []


class BatteryDay(Model):
    day: dt.date
    income: float = Field(description="Sold less bought, EUR for a kWh of battery.")
    price: list[float | None] = Field(description="EUR/MWh in the hours 0 to 23 by the clock in Slovenia.")
    power: list[float | None] = Field(description="Share of the battery's power: above zero it sells, below it buys.")


class BatteryDays(Model):
    computed_at: dt.datetime
    days: list[BatteryDay]
    attribution: list[Credit] = []
