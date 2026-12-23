"""Alerts: what the rules found, and the thresholds a chart draws."""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import Field

from .common import Credit, Model


class Expectation(Model):
    """What a forecast says about a threshold."""

    from_: dt.datetime = Field(alias="from", description="From when the probability is high enough.")
    peak: float = Field(description="The highest value of the median forecast.")
    peak_ts: dt.datetime
    probability: float = Field(description="Of being above the threshold, at the most probable time.")
    issued: dt.datetime = Field(description="When the forecast was issued.")
    model: str
    group: str = Field(examples=["rivers"])

    model_config = {**Model.model_config, "populate_by_name": True}


class Alert(Model):
    alert_id: int
    cls: Literal["system", "data", "values", "hazard"] = Field(
        alias="class",
        description="hazard is for everybody, the others for operators: values (what comes looks wrong), data (nothing comes), system.",
    )
    level: Literal["info", "warning", "alarm"]
    state: Literal["open", "acknowledged", "closed"]
    kind: str = Field(description="The kind of rule.", examples=["threshold", "forecast_exceedance"])
    rule: str = Field(examples=["dose_rate_warning"])
    label: str = Field(description="What the rule is, in the caller's language.", examples=["warning level"])
    title: str = Field(examples=["Ljubljana: Dose rate above the warning level"])
    subject: str = Field(description="What the alert is about: series:<id>, source:<name>, scheduler:<problem>.")
    series_id: int | None = None
    entity_id: int | None = None
    place: str | None = None
    lon: float | None = None
    lat: float | None = None
    quantity: str | None = None
    series_name: str | None = Field(
        None,
        description="The series' own name, where its source gives one; in Slovenian for some.",
        examples=["Wind gust"],
    )
    unit: str | None = None
    opened_at: dt.datetime = Field(description="When the values first passed the rule: the time of the data.")
    closed_at: dt.datetime | None = None
    peak_value: float | None = None
    peak_ts: dt.datetime | None = None
    last_value: float | None = None
    last_ts: dt.datetime | None = None
    threshold: float | None = None
    expected: Expectation | None = Field(None, description="Only of a warning from a forecast.")
    acknowledged_at: dt.datetime | None = None
    evidence: dict[str, Any] = Field(
        description="What the rule judged by: threshold, how it was compared, why it ended."
    )
    basis: str | None = Field(None, description="Who sets the threshold.")
    basis_url: str | None = None
    text: str | None = None

    model_config = {**Model.model_config, "populate_by_name": True}


class AlertPage(Model):
    items: list[Alert]
    next: str | None = None
    attribution: list[Credit] = []


class AlertArea(Model):
    """The open alerts of one quantity in one area, as one line."""

    quantity: str | None = Field(None, examples=["discharge"])
    quantity_name: str | None = Field(None, description="In the caller's language.")
    area_id: int | None = Field(None, description="Id of the municipality or region; null: outside all of them.")
    area: str | None = None
    level: Literal["info", "warning", "alarm"] = Field(description="The highest level among the alerts.")
    places: int = Field(description="Places with an open alert. One place may have several alerts.")
    opened_at: dt.datetime = Field(description="When the first of them opened.")
    alerts: list[Alert]


class AlertAreas(Model):
    by: Literal["region", "municipality"]
    items: list[AlertArea]
    attribution: list[Credit] = []


class MissingPlace(Model):
    """What does not come from one station, for one cause."""

    entity_id: int | None = None
    place: str | None = None
    lon: float | None = None
    lat: float | None = None
    kind: str | None = Field(None, description="Kind of station.", examples=["meteo"])
    source: str | None = Field(None, examples=["arso_live"])
    cause: Literal["silent", "gap"] = Field(description="silent: no new values; gap: many of the last day are missing.")
    whole: bool = Field(description="Nothing of this source comes from the station any more.")
    last_value_at: dt.datetime | None = None
    opened_at: dt.datetime
    level: Literal["info", "warning", "alarm"]
    state: Literal["open", "acknowledged"]
    back: int = Field(description="Measurements that came back while others are still missing.")
    alerts: list[Alert] = Field(description="One per measurement.")


class MissingSource(Model):
    """A source that lost many stations: the fault is there and not at each of them."""

    source: str = Field(examples=["arso_live"])
    kind: str | None = Field(None, description="Kind of the stations; null: all of the source.", examples=["meteo"])
    silent: int = Field(description="Stations from which nothing comes.")
    stations: int = Field(description="Stations of the source and kind with a value in the last 7 days.")
    first_at: dt.datetime | None = Field(None, description="The last value of the station that is silent for longest.")
    last_at: dt.datetime | None = Field(None, description="The last value of the station that went silent last.")
    opened_at: dt.datetime
    level: Literal["info", "warning", "alarm"]
    state: Literal["open", "acknowledged"]
    alerts: list[Alert] = Field(description="The alert on the source as a whole, if the rules opened one.")
    places: list[MissingPlace]


class AlertsMissing(Model):
    count: int = Field(description="Lines: sources, and stations that are in none of them.")
    sources: list[MissingSource]
    places: list[MissingPlace]
    attribution: list[Credit] = []


class AcknowledgeMany(Model):
    alert_ids: list[int] = Field(min_length=1, max_length=5000)
    note: str = Field("", max_length=500, description="What was seen or done.")


class Acknowledged(Model):
    acknowledged: list[int] = Field(description="The alerts that were open and are acknowledged now.")


class AlertDetail(Alert):
    attribution: list[Credit] = []


class Acknowledgement(Model):
    note: str = Field("", max_length=500, description="What was seen or done.")


class SeriesRule(Model):
    rule: str = Field(examples=["pm10_1d_warning"])
    cls: Literal["system", "data", "values", "hazard"] = Field(alias="class")
    level: Literal["info", "warning", "alarm"]
    alerts: bool = Field(description="False: a line on the chart only (a limit of level info).")
    value: float
    unit: str | None = None
    label: str = Field(description="In the caller's language.", examples=["information threshold"])
    compared: str = Field(
        description="What the threshold is compared with, in the caller's language.", examples=["the mean of a day"]
    )
    basis: str
    basis_url: str | None = None

    model_config = {**Model.model_config, "populate_by_name": True}


class SeriesRules(Model):
    series_id: int
    items: list[SeriesRule]
