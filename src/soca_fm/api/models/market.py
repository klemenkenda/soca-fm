"""The property market by municipality and year (D-161)."""

from __future__ import annotations

from pydantic import Field

from .common import Credit, Model


class PropertyYears(Model):
    """One value for each of `years`, None where there is none."""

    flat_price: list[float | None] = Field(
        description="Median price of used flats, EUR per m² of usable area; from at least 5 sales, rounded to 10."
    )
    house_price: list[float | None] = Field(
        description="Median price of a used house with its land, EUR; from at least 5 sales, rounded to 5,000."
    )
    flat_sales: list[float | None] = Field(description="Used flats sold, each alone and on the free market.")
    house_sales: list[float | None] = Field(description="Used houses sold, each alone and on the free market.")


class PropertyPlace(PropertyYears):
    entity_id: int
    name: str


class Property(Model):
    years: list[int] = Field(description="The whole calendar years, by the date of the contract.")
    country: PropertyYears | None
    places: list[PropertyPlace] = Field(description="The municipalities, by name.")
    attribution: list[Credit] = []
