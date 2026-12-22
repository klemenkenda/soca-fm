"""Events: what happened, when and where."""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import Field

from .common import Credit, Model


class EventType(Model):
    code: str = Field(examples=["earthquake"])
    parent: str | None = Field(None, description="The type this one is a kind of.", examples=["road_event"])
    name: str | None = Field(None, description="In the caller's language.")
    name_en: str
    name_sl: str | None = None
    severity_scale: str | None = Field(None, description="What severity 0 to 4 means for this type.")


class EventTypeList(Model):
    items: list[EventType]


class Event(Model):
    event_id: int
    type: str = Field(examples=["earthquake"])
    source: str = Field(description="Name of the source that reported it.", examples=["arso_potresi"])
    ext_id: str = Field(description="The provider's own id, or one made from time and place where it has none.")
    t_start: dt.datetime
    t_end: dt.datetime | None = Field(None, description="None: a moment, or still going on.")
    lon: float | None = None
    lat: float | None = None
    geom_quality: Literal["exact", "approximate", "settlement", "unknown"]
    entity_id: int | None = Field(None, description="The entity it happened at or to, where known.")
    severity: int | None = Field(None, ge=0, le=4, description="0 to 4 on the scale of its type.")
    magnitude: float | None = Field(None, description="The number of its type: magnitude, MW, euros.")
    attrs: dict[str, Any] = Field(description="What else the source says; the keys differ by type.")
    first_seen: dt.datetime
    last_seen: dt.datetime = Field(description="When the source last listed it.")


class EventPage(Model):
    items: list[Event]
    next: str | None = None
    attribution: list[Credit] = []


class EventDetail(Event):
    geometry: dict[str, Any] | None = Field(None, description="GeoJSON geometry.")
    attribution: list[Credit] = []


class EventHour(Model):
    type: str
    hour: dt.datetime = Field(description="The start of the hour, UTC.")
    n: int
    magnitude: float | None = Field(None, description="Of earthquakes: the strongest of the hour.")


class EventCell(Model):
    type: str
    lon: float = Field(description="West edge of the cell.")
    lat: float = Field(description="South edge of the cell.")
    n: int
    magnitude: float | None = Field(None, description="The strongest of the cell's earthquakes; null for other types.")


class EventSummary(Model):
    start: dt.datetime
    end: dt.datetime
    cell_deg: float = Field(description="Size of a cell in degrees, both ways.")
    by_hour: list[EventHour]
    cells: list[EventCell]
    attribution: list[Credit] = []


class DensityCell(Model):
    lon: float = Field(description="West edge of the cell.")
    lat: float = Field(description="South edge of the cell.")
    n: int
    magnitude: float | None = Field(None, description="The strongest of the cell's earthquakes; null for other types.")


class EventDensity(Model):
    type: str
    start: dt.datetime | None = Field(description="The beginning of the period; for all years, of the first event.")
    end: dt.datetime
    cell_deg: float = Field(description="Size of a cell in degrees, both ways.")
    n: int = Field(description="Events in all, in and around Slovenia.")
    unplaced: int = Field(description="Those of them without a place, which are in no cell.")
    cells: list[DensityCell]
    attribution: list[Credit] = []
