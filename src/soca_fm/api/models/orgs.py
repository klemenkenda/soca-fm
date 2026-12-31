"""The portal of an organisation: a municipality with its neighbours (D-233)."""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import Field

from .common import Credit, Mark, Model
from .registry import Citation, Original

State = Literal["works", "late", "silent", "off"]
Box = tuple[float, float, float, float]


class OrgName(Model):
    slug: str = Field(examples=["example"])
    title: str = Field(description="In the caller's language.")


class OrgTown(Model):
    entity_id: int
    name: str


class OrgNeighbour(OrgTown):
    border: dict[str, Any] = Field(description="As a GeoJSON geometry, about 5 m exact.")


class OrgEmblem(Model):
    url: str = Field(description="Show it only as an image (`<img>`).", examples=["/api/v1/org/example/emblem"])
    alt: str = Field(description="What it shows, in the caller's language.")


class OrgDistributor(Model):
    """A company that distributes electricity in the municipality or in a neighbouring one."""

    company: str = Field(examples=["Elektro Primorska"])
    municipalities: list[int] = Field(description="Those it supplies, whole or in part.")
    part: list[int] = Field(description="Of these, those where it is not the only one.")
    covered: bool = Field(
        description="False: its power cuts are not among the events here. That none is shown then says nothing."
    )


class Org(Model):
    slug: str
    title: str
    municipality: OrgTown
    neighbours: list[OrgNeighbour]
    bbox: Box = Field(description="West, south, east, north of the municipality.")
    bbox_around: Box = Field(description="With the neighbours.")
    border: dict[str, Any] = Field(description="Of the municipality, as a GeoJSON geometry, about 2 m exact.")
    dashboards: list[str] = Field(description="Slugs in the order to show; those the caller may open.")
    boards: list[str] = Field([], description="Names of the dashboards made for portals, in the order to show.")
    modules: list[Literal["situation", "forecasts", "dashboards", "sensors", "map", "objects", "scenarios"]]
    emblem: OrgEmblem | None = None
    distributors: list[OrgDistributor] | None = Field(None, description="Null: power cuts are not for the caller.")


class SensorAlert(Model):
    alert_id: int
    rule: str = Field(examples=["stale"])
    title: str
    level: Literal["info", "warning", "alarm"]
    opened_at: dt.datetime


class SensorSeries(Model):
    series_id: int
    source: str
    quantity: str | None = None
    quantity_name: str | None = None
    variable: str | None = None
    name: str | None = None
    name_sl: str | None = Field(None, description="The name in Slovenian, where there is one.")
    unit: str | None = None
    state: State = Field(
        description="`late`: a value should be here by now. `silent`: long since. `off`: none is awaited."
    )
    reason: Literal["season", "ended", "irregular", "archive", "elsewhere"] | None = Field(
        None,
        description="Why it is off. `season`: it rests now, as in the years before; `ended`: nothing for 90 days; "
        "`irregular`: its values come without a rhythm; `archive`: an archive that is not asked for newer values yet; "
        "`elsewhere`: the same quantity comes from the station by another feed.",
    )
    last_ts: dt.datetime
    last_value: float | None = Field(None, description="None where the value is marked invalid.")
    flag: str | None = Field(None, description="The value is a limit, not a number measured.")
    interval_s: int | None = Field(None, description="The usual time between two values.")
    late_after_s: int | None = Field(None, description="The age of the last value from which it is late.")
    silent_after_s: int | None = Field(None, description="The age of the last value from which it is silent.")
    silent_since: dt.datetime | None = None
    share_30d: float | None = Field(
        None, description="Of the values due in the last 30 whole days, the part that came; none: not known."
    )
    alerts: list[SensorAlert] = Field(description="Open alerts on its data.")
    marks: list[Mark] | None = Field(None, description="The levels that the owner of the gauge marks there.")
    live: bool | None = Field(
        None, description="false: from files handed over now and then, so never the state of now, however new it is."
    )


class SensorSource(Model):
    name: str
    title: str | None = None
    publisher: str | None = None
    restricted: bool = Field(description="Not public: the caller sees it by a grant.")


class SensorStation(Model):
    entity_id: int
    name: str
    type: str
    kind: str | None = None
    river: str | None = Field(None, description="The river or stream that a gauge stands on.")
    lon: float | None = Field(None, description="With `lat`; none: its position is not known, only its municipality.")
    lat: float | None = None
    municipality_id: int | None = None
    state: Literal["works", "partly", "late", "silent", "off"] = Field(
        description="`partly`: some of its measurements come and others do not."
    )
    last_ts: dt.datetime
    silent_since: dt.datetime | None = None
    sources: list[SensorSource]
    series: list[SensorSeries]


class SensorTotals(Model):
    """Of the whole area, whatever part of it the answer holds."""

    stations: int
    works: int
    partly: int
    late: int
    silent: int
    off: int


class OrgSensors(Model):
    at: dt.datetime
    area: Literal["own", "around"]
    totals: SensorTotals
    alerts_shown: bool = Field(description="False when `alerts` are left out; now always true.")
    stations: list[SensorStation]
    next: str | None = Field(None, description="`cursor` of the next page; null on the last one.")
    attribution: list[Credit] = []


class OrgSource(Model):
    name: str = Field(description="The identifier of the source.")
    title: str
    publisher: str | None = Field(None, description="The owner.")
    licence: str | None = None
    licence_url: str | None = None
    attribution: str | None = None
    citations: list[Citation] = []
    originals: list[Original] = []
    restricted: bool = Field(description="Not public: the caller sees it by a grant.")
    measures: list[str] = Field(description="What it measures there.")
    reports: list[str] = Field(description="The kinds of events there in the last two years, the most frequent first.")
    n_places: int = Field(description="Places with measurements in the municipality.")
    n_places_around: int = Field(description="And in the neighbours.")
    n_events: int = Field(description="In the municipality and the neighbours, in the last two years.")
    n_objects: int = Field(description="Things there that come from its register, such as roads or buildings.")
    last_ts: dt.datetime | None = Field(None, description="The newest value or event there.")
    used_for: list[Literal["warnings", "forecasts", "map"]] = Field(
        description="What the portal's pages draw from it whatever it has there."
    )


class OrgSources(Model):
    items: list[OrgSource]
