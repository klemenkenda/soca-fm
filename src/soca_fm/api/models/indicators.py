"""An indicator: its written definition, and what it is now (plan 16, part B)."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field

from .common import Credit, Model

Level = Literal["info", "warning", "alarm"]


class IndicatorAbout(Model):
    code: str = Field(examples=["river_state"])
    kind: Literal["query", "series", "widget"] = Field(
        description="`query`: `GET /indicators/{code}` has its values; `series`: it is a series, see `series`; "
        "`widget`: a widget of a dashboard counts it."
    )
    title: str
    definition: str = Field(description="One paragraph in the language asked for.")
    formula: str
    unit: str | None = None
    update: str = Field(description="How often it changes.")
    owner: str
    basis_url: str | None = None
    series: str | None = Field(None, description="A regular expression over the keys of the series that it is.")
    scope: str | None = Field(None, description="`ops`: only operators get its values.")


class IndicatorList(Model):
    items: list[IndicatorAbout]


class IndicatorItem(Model):
    """A place, a source or an alert behind the number."""

    name: str
    value: float | None = None
    of: float | None = Field(None, description="What the value is out of.")
    level: Level | None = None
    detail: str | None = None
    share: float | None = Field(None, description="For a bar; can pass 1.")
    reading: float | None = Field(None, description="The measurement it was judged by.")
    unit: str | None = Field(None, description="Of the reading.")
    series_id: int | None = None
    entity_id: int | None = None
    lon: float | None = None
    lat: float | None = None
    ts: dt.datetime | None = None


class Indicator(IndicatorAbout):
    value: float | None = Field(None, description="The headline.")
    of: float | None = Field(None, description="What it is out of.")
    level: Level | None = None
    computed_at: dt.datetime
    items: list[IndicatorItem] = Field(description="What is behind it, the most important first.")
    items_total: int
    attribution: list[Credit]
