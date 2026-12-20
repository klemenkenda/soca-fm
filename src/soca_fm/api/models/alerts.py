"""Alerts: what the rules found, and the thresholds a chart draws."""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import Field

from .common import Credit, Model


class Alert(Model):
    alert_id: int
    cls: Literal["system", "data", "hazard"] = Field(
        alias="class", description="hazard is for everybody; system and data for operators."
    )
    level: Literal["info", "warning", "alarm"]
    state: Literal["open", "acknowledged", "closed"]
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
    unit: str | None = None
    opened_at: dt.datetime = Field(description="When the values first passed the rule: the time of the data.")
    closed_at: dt.datetime | None = None
    peak_value: float | None = None
    peak_ts: dt.datetime | None = None
    last_value: float | None = None
    last_ts: dt.datetime | None = None
    threshold: float | None = None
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


class AlertDetail(Alert):
    attribution: list[Credit] = []


class Acknowledgement(Model):
    note: str = Field("", max_length=500, description="What was seen or done.")


class SeriesRule(Model):
    rule: str = Field(examples=["pm10_1d_warning"])
    cls: Literal["system", "data", "hazard"] = Field(alias="class")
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
