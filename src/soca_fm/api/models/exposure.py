"""What lies in the zones of a hazard."""

from __future__ import annotations

import datetime as dt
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


class ExposureOrigin(Model):
    part: Literal["map", "buildings", "residents"] = Field(description="What of the numbers comes from here.")
    source: str = Field(description="The identifier of the source.", examples=["zgs"])
    publisher: str | None = None
    landing_url: str | None = None
    licence: str | None = None
    licence_url: str | None = None
    file_date: dt.date | None = Field(None, description="The date of the publisher's file that was counted.")
    file_date_is: Literal["published", "fetched"] = Field(
        "published", description="`fetched`: the publisher gives no date, so this is the day the file was fetched."
    )
    imported_at: dt.datetime


class Exposure(Model):
    hazard: str
    scenario: str
    municipality_id: int | None = None
    people_are: Literal["estimate"] = "estimate"
    refreshed_at: dt.datetime | None = Field(None, description="When this was counted: a snapshot of the registers.")
    items: list[ExposureItem]
    origins: list[ExposureOrigin] = Field([], description="Where the numbers come from, file by file.")
    attribution: list[Credit] = []


class ExposedBuilding(Model):
    building_id: int = Field(description="The cadastre's identifier (EID).")
    lon: float
    lat: float
    use: str = Field(description="Its main use.", examples=["residential"])
    area_m2: int | None = Field(None, description="Floor area.")
    floors: int | None = None
    dwellings: int | None = None
    built: int | None = Field(None, description="Year.")
    worst: str = Field(description="The worst scenario it is in: every wider one holds it too.", examples=["Q10"])


class ExposedBuildings(Model):
    hazard: str
    scenario: str
    municipality_id: int
    total: int = Field(description="How many there are; `items` may hold fewer.")
    items: list[ExposedBuilding]
    attribution: list[Credit] = []
