"""Forecasts: the newest run of one model for a series, and how the model has done on it."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field

from .common import Credit, Model, StatusPart


class ForecastStep(Model):
    ts: dt.datetime = Field(description="The time the value is for, labelled as the series' own values are.")
    p10: float | None = None
    p50: float | None = Field(None, description="The forecast: the median.")
    p90: float | None = None


class ForecastRun(Model):
    issue_time: dt.datetime = Field(description="When the forecast was issued; it knows nothing later.")
    version: str
    kind: str = Field(examples=["baseline"])
    step: str = Field(examples=["0 days 01:00:00"])
    values: list[ForecastStep]


class ForecastLead(Model):
    lead_bucket: int = Field(description="First hour of the range of lead times.")
    lead: str = Field(examples=["7-24 h"])
    n: int = Field(description="Forecast values compared with what was measured.")
    mae: float | None = Field(description="Mean absolute error of the forecast, in the unit of the series.")
    mae_reference: float | None = Field(description="The same for the reference model, on the same forecasts.")
    skill: float | None = Field(description="1 - mae / mae_reference: above 0 is better than the reference.")
    coverage_80: float | None = Field(description="Share of measured values inside the band from p10 to p90.")


class ForecastEvaluation(Model):
    origin: Literal["backtest", "live"] = Field(
        description="backtest: the model tried on history. live: the forecasts as they were issued."
    )
    first: dt.date
    last: dt.date
    days: int = Field(description="Days on which a scored forecast was issued.")
    leads: list[ForecastLead]


class SeriesForecast(Model):
    series_id: int
    group: str | None = Field(description="The group of targets that forecasts the series; null: none does.")
    model: str | None = Field(description="The model shown.")
    models: list[str] = Field(description="The models that forecast the series.")
    reference: str = Field(description="The model every skill is counted against.")
    forecast: ForecastRun | None = Field(description="The newest run; null when there is none yet.")
    evaluation: list[ForecastEvaluation]


class ForecastSkill(Model):
    lead_bucket: int = Field(description="First hour of the range of lead times.")
    skill: float = Field(description="0.4: the error was 40 % smaller than the reference model's.")
    n_series: int


class ForecastGroup(StatusPart):
    title: str
    n_series: int = Field(description="Series of the group the caller may see.")
    model: str = Field(description="The model shown.")
    models: list[str]
    reference: str
    horizon_s: float = Field(description="How far ahead it reaches.")
    skill: list[ForecastSkill]


class ForecastGroups(Model):
    items: list[ForecastGroup]


class ForecastSeriesItem(Model):
    series_id: int
    place: str | None = None
    quantity: str | None = None
    name: str | None = Field(None, description="What the series is, in English.")
    unit: str | None = None
    measured: float | None = None
    measured_at: dt.datetime | None = None
    in_6h: float | None = None
    in_24h: float | None = None
    highest: float | None = Field(None, description="The highest value of the median curve.")
    highest_at: dt.datetime | None = None


class ForecastSeriesList(Model):
    group: str
    model: str
    issue_time: dt.datetime | None = None
    items: list[ForecastSeriesItem]
    attribution: list[Credit] = []


class ForecastCurve(Model):
    series_id: int
    past: list[float | None]
    p10: list[float | None]
    p50: list[float | None]
    p90: list[float | None]


class ForecastCurves(Model):
    group: str
    start: dt.datetime | None = Field(None, description="The beginning of the first value of every list.")
    step_s: int
    items: list[ForecastCurve]
