"""Forecasts: the newest run of one model for a series, and how the model has done on it."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field

from .common import Credit, Model, State, StatusPart


class ForecastStep(Model):
    ts: dt.datetime = Field(description="The time the value is for, labelled as the series' own values are.")
    p10: float | None = None
    p50: float | None = Field(None, description="The forecast: the median.")
    p90: float | None = None


class ForecastStart(Model):
    ts: dt.datetime = Field(description="Start of the newest step that was known when the forecast was issued.")
    behind: int = Field(description="Steps missing between it and the forecast; 0: none.")
    readings: int | None = Field(
        None, description="When only the first readings of that step were out: how many. Null: the step was whole."
    )


class ForecastBeside(Model):
    """A sensor that stands beside a gauge: its own values lead, the gauge fills the hours it did not send."""

    gauge: str | None = Field(None, description="Where the gauge is.")
    filled_hours: int = Field(description="Hours of the start that are the gauge's, with the difference of the two.")
    hours: int = Field(description="Hours that the forecast starts from.")


class ForecastLeftOut(Model):
    issue_time: dt.datetime = Field(description="The newest run, which has no forecast for the series.")
    last_ts: dt.datetime | None = Field(description="The newest value of the series.")
    step: str = Field(examples=["1 days 00:00:00"])
    known: int | None = Field(description="When the record is too short: its whole steps. Null: another reason.")
    needed: int | None = Field(description="How many whole steps a forecast needs.")


class ForecastRun(Model):
    issue_time: dt.datetime = Field(description="When the forecast was issued; it knows nothing later.")
    version: str
    kind: str = Field(examples=["baseline"])
    step: str = Field(examples=["0 days 01:00:00"])
    start: ForecastStart | None = Field(None, description="What the forecast starts from; null for older runs.")
    beside: ForecastBeside | None = Field(None, description="Of a sensor beside a gauge; null for every other series.")
    values: list[ForecastStep]


class ForecastLead(Model):
    lead_bucket: int = Field(description="First hour of the range of lead times.")
    lead: str = Field(examples=["7-24 h"])
    n: int = Field(description="Forecast values compared with what was measured.")
    mae: float | None = Field(description="Mean absolute error of the forecast, in the unit of the series.")
    rmse: float | None = Field(None, description="Root mean square error, in the unit of the series.")
    r2: float | None = Field(None, description="1 - squared error / spread of the measured values: 1 is perfect.")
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
    beside: int | None = Field(
        None, description="When `group` is null: a series of the same quantity at the same place that is forecast."
    )
    forecast: ForecastRun | None = Field(description="The newest run; null when there is none yet.")
    left_out: ForecastLeftOut | None = Field(
        None,
        description="Set when the newest run has no forecast for the series; `forecast` may then be of an older run.",
    )
    evaluation: list[ForecastEvaluation]


class ForecastSkill(Model):
    lead_bucket: int = Field(description="First hour of the range of lead times.")
    skill: float = Field(description="0.4: the error was 40 % smaller than the reference model's.")
    n_series: int


class ForecastError(Model):
    quantity: str | None = None
    unit: str | None = None
    lead_bucket: int = Field(description="First hour of the range of lead times.")
    rmse: float = Field(description="Root mean square error on history, in `unit`: the median over the series.")
    n_series: int


class ForecastGroup(StatusPart):
    title: str
    n_series: int = Field(description="Series of the group the caller may see.")
    model: str = Field(description="The model shown.")
    models: list[str]
    reference: str
    step_s: float = Field(
        description="The time between two values. From a day on, a value is the mean of the step before it."
    )
    horizon_s: float = Field(description="How far ahead it reaches.")
    skill: list[ForecastSkill]
    errors: list[ForecastError] = Field(description="How far off the forecasts usually were, in real units.")


class ForecastGroups(Model):
    items: list[ForecastGroup]


class ForecastAccuracy(Model):
    """How good the model was on history (back-tests), over the first 24 hours of its forecasts; for a group with
    a value a day, over the days 4 to 7."""

    n: int = Field(description="Forecast values compared with what was measured.")
    first: dt.date
    last: dt.date
    mae: float | None = Field(None, description="Mean absolute error, in the unit of the series.")
    rmse: float | None = Field(None, description="Root mean square error, in the unit of the series.")
    r2: float | None = Field(None, description="1 - squared error / spread of the measured values: 1 is perfect.")
    share: float | None = Field(
        None,
        description="mae over the mean of the measured values; null where zero is a convention (levels, temperature).",
    )
    skill: float | None = Field(None, description="1 - mae / mae of the reference model.")


class ForecastSeriesItem(Model):
    series_id: int
    local: bool = Field(False, description="A sensor of somebody in the area that stands beside a gauge of the state.")
    place: str | None = None
    quantity: str | None = None
    name: str | None = Field(None, description="What the series is, in the caller's language.")
    unit: str | None = None
    measured: float | None = None
    measured_at: dt.datetime | None = None
    in_6h: float | None = None
    in_24h: float | None = None
    highest: float | None = Field(None, description="The highest value of the median curve that is still ahead.")
    highest_at: dt.datetime | None = None
    last: float | None = Field(None, description="The last value of the median curve: where it ends.")
    last_at: dt.datetime | None = None
    lon: float | None = None
    lat: float | None = None
    accuracy: ForecastAccuracy | None = Field(None, description="Null: the model was not tried on this series.")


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


class ModelLead(Model):
    model: str
    lead_bucket: int = Field(description="First hour of the range of lead times.")
    n_series: int
    n: int
    first: dt.date
    last: dt.date
    r2: float | None = Field(None, description="The median over the series.")
    skill: float | None = None
    coverage_80: float | None = None


class ModelQuantityLead(ModelLead):
    quantity: str | None = None
    unit: str | None = None
    mae: float | None = Field(None, description="The median over the series, in `unit`.")
    rmse: float | None = None
    share: float | None = Field(None, description="mae over the mean of the measured values.")


class ModelRun(Model):
    issue_time: dt.datetime
    made_at: dt.datetime
    seconds: float | None = Field(None, description="How long the model computed.")
    device: str | None = None
    values: int | None = Field(None, description="Values stored, all quantiles.")


class ModelGroup(Model):
    id: str
    title: str
    shown: bool = Field(description="Whether this model's forecast is the one shown for the group.")
    state: State
    n_series: int
    step_s: float
    horizon_s: float
    context_s: float = Field(description="How much of the past the model is given.")
    season_s: float = Field(description="The main cycle of the group.")
    every_s: float
    weather: list[str] = Field(description="Fields of the weather forecast the model reads.")
    band_widened: bool = Field(description="Whether its band is widened so that it holds what it says.")
    models: list[ModelLead] = Field(description="All models of the group in the back-tests, to compare.")
    quantities: list[ModelQuantityLead] = Field(description="This model by quantity.")
    runs: list[ModelRun]


class ForecastModel(Model):
    name: str
    version: str
    kind: str
    reference: str
    groups: list[ModelGroup]
