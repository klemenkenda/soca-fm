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
    smallest_kw: float = Field(
        description="Until the end of 2026 also never less than this; later the share is always more. Smaller batteries do not scale."
    )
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


class BatteryLater(Model):
    """A later step of the least agreed power, with its cases: all else as in the first year."""

    year: int = Field(description="From this year on, until the next step.")
    smallest_power: float
    cases: list[BatteryCase] = Field(description="Only `published`, and only with a network charge.")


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
    first_year: int | None = Field(None, description="The year of `cases`: the first of the battery.")
    battery: BatteryAssumed
    cases: list[BatteryCase]
    later: list[BatteryLater] = []
    defaults: list[BatteryDefault]
    attribution: list[Credit] = []


class SolarStation(Model):
    name: str
    lat: float
    lon: float


class SolarAssumed(BatteryAssumed):
    tilt: float = Field(description="Of the panels, in degrees, facing south.")
    kept: float = Field(description="Share of what an ideal panel gives, after heat, dirt, wiring and inverter.")


class SolarMonth(Model):
    month: int = Field(ge=1, le=12)
    kwh: float = Field(description="Sold.")
    income: float


class SolarAlone(Model):
    """A year of the panels by themselves, for each kW. They stand still when the price is below zero."""

    yield_kwh: float = Field(description="What they could give.")
    cut_kwh: float = Field(description="Of that, not given because the price was below zero.")
    sold: float = Field(description="EUR.")
    mean_price: float = Field(description="EUR/MWh over all hours of these days, to compare.")
    months: list[SolarMonth]


class SolarCase(Model):
    solar: float = Field(description="kW of panels for each kWh of battery; 0: the battery alone.")
    hours: int = Field(description="As in `/battery`.")
    grid: Grid = Field(description="As in `/battery`.")
    bought: float
    sold: float = Field(description="From the battery and straight from the panels.")
    network_energy: float = Field(description="Network charge for the energy bought.")
    network_power: float = Field(description="Network charge for the agreed power.")
    charged_kwh: float = Field(description="Into the battery from the grid.")
    stored_kwh: float = Field(description="Into the battery from the panels.")
    direct_kwh: float = Field(description="From the panels straight to the grid.")
    cycles: float
    limits: list[float] | None = Field(description="As in `/battery`.")


class SolarLater(Model):
    year: int = Field(description="As in `/battery`.")
    smallest_power: float
    cases: list[SolarCase]


class SolarProof(Model):
    """One ratio between two of the cases, reckoned directly: what is left in a year, EUR for each kWh of battery."""

    hours: int
    grid: Grid
    solar: float
    direct: float
    between: float = Field(description="By the straight line between its neighbours.")


class OpenPoint(Model):
    code: str = Field(description="Fixed.", examples=["levies"])
    en: str
    sl: str


class BatterySolar(Model):
    first_day: dt.date
    last_day: dt.date = Field(description="The last with both prices and measured radiation.")
    days: int = Field(description="Days with both.")
    missing: list[dt.date] = Field(description="Days in between without one of them, left out on all sides.")
    whole_year: bool
    computed_at: dt.datetime
    rules: Literal["before", "2024", "2027"] = Field(description="As in `/battery`.")
    rules_since: dt.date
    prices_of: int = Field(description="As in `/battery`.")
    first_year: int | None = None
    station: SolarStation = Field(description="Where the radiation was measured.")
    assumed: SolarAssumed
    panels: SolarAlone
    cases: list[SolarCase]
    later: list[SolarLater] = []
    proof: SolarProof
    defaults: list[BatteryDefault]
    open: list[OpenPoint] = Field(description="What the rules leave open, or what was not checked.")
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
