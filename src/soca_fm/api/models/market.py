"""The property market by municipality and year (D-161)."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field

from .common import Credit, Model

Sales = float | Literal["<5"] | None


class PropertyYears(Model):
    """One value for each of `years`, None where there is none. A price is the median of what was sold, not the value
    of any home."""

    flat_price: list[float | None] = Field(
        description="Median price of used flats, EUR per m² of usable area; from at least 5 sales, rounded to 10."
    )
    house_price: list[float | None] = Field(
        description="Median price of a used house with its land, EUR; from at least 5 sales, rounded to 5,000."
    )
    flat_sales: list[Sales] = Field(
        description="Used flats sold, each alone and on the free market. `<5`: from 1 to 4, never given exactly."
    )
    house_sales: list[Sales] = Field(description="Used houses sold, likewise.")


class PropertyPlace(PropertyYears):
    entity_id: int
    name: str


class Property(Model):
    years: list[int] = Field(description="The whole calendar years, by the date of the contract.")
    database: dt.date | None = Field(description="The date of GURS's database that the values were made from.")
    fewest: int = Field(description="A price needs so many sales, and so does an exact number of them.")
    country: PropertyYears | None
    places: list[PropertyPlace] = Field(description="The municipalities, by name.")
    attribution: list[Credit] = []
