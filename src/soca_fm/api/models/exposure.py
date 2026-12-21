"""What lies in the zones of a hazard."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Credit, Model


class ExposureItem(Model):
    subject: Literal["building", "entity"] | None = Field(None, description="By category: what is counted.")
    category: str | None = Field(
        None, description="The buildings' main use or the entities' type.", examples=["residential"]
    )
    municipality_id: int | None = Field(None, description="By municipality.")
    municipality: str | None = None
    n: int = Field(description="In the zones.")
    n_all: int = Field(description="In the municipality, or in all of them.")
    people: int | None = Field(None, description="Estimated residents in the zones; none for entities.")
    people_all: int | None = None
    area_m2: int | None = Field(None, description="Floor area of the buildings in the zones.")
    area_all_m2: int | None = None


class Exposure(Model):
    hazard: str
    scenario: str
    municipality_id: int | None = None
    people_are: Literal["estimate"] = "estimate"
    items: list[ExposureItem]
    attribution: list[Credit] = []
