"""The series proposed for training a forecasting model, and what goes beside them (D-207). Lengths are in years."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field

from .common import Credit, Model

Theme = Literal["water", "weather", "air", "radiation", "energy", "mobility", "earth", "society", "other"]
State = Literal["whole", "short", "train", "left"]
# open: may be passed on; inside: only learnt from here, never exported to others
Terms = Literal["open", "inside", "no"]
# on the ground, whatever measures it, or from space
Origin = Literal["measured", "satellite"]


class TrainingSplit(Model):
    """Three parts in time, the same for all series; each begins the day after the one before it ends."""

    id: str
    train_until: dt.date
    validation_until: dt.date
    test_until: dt.date


class TrainingEnough(Model):
    """Years of values."""

    train_h: float = Field(description="Of hourly series.")
    train_d: float = Field(description="Of daily series.")
    validation: float
    test: float
    train_w: float = Field(description="Of weekly series, which are those of satellites.")
    validation_w: float
    test_w: float


class TrainingRule(Model):
    floor_h: float = Field(description="Hourly series with a shorter usable stretch are left out.")
    floor_d: float = Field(description="The same for daily series.")
    floor_w: float = Field(description="The same for weekly series.")
    share: float = Field(description="How much of the usable stretch has to be there, in %.")
    share_w: float = Field(description="The same for weekly series: clouds hide much.")
    max_gap_days: float = Field(description="A longer gap ends the usable stretch of an hourly series.")
    max_gap_days_d: float = Field(description="The same for daily series.")
    max_gap_days_w: float = Field(description="The same for weekly series.")
    enough: TrainingEnough = Field(description="What a series needs in these parts to count as `whole`.")


class TrainingCounts(Model):
    whole: int = Field(description="Enough in all three parts.")
    short: int = Field(description="Usable, but not enough for all three parts.")
    train: int = Field(description="Long, but ended before the test.")
    left: int = Field(description="Cannot be used.")
    context: int = Field(description="Of the usable ones, those with others beside them.")
    values: int = Field(description="Values of the usable ones.")


class TrainingStep(Model):
    step_s: int
    series: int
    values: int
    whole: dict[str, int] = Field(description="By division of time: how many would have enough in all three parts.")


class TrainingLicence(Model):
    code: Terms
    series: int


class TrainingSoon(Model):
    """Series of one step that are still too young."""

    step_s: int
    series: int
    by: dt.date = Field(description="The day by which nine of ten of them are long enough, if they go on.")


class TrainingDomain(TrainingCounts):
    domain: Theme
    first: dt.date | None
    last: dt.date | None
    steps: list[TrainingStep]
    licences: list[TrainingLicence]
    years: list[int] = Field(description="Usable series with values in each year, from `first_year` on.")
    soon: list[TrainingSoon]


class TrainingReasonCount(Model):
    code: str
    series: int


class TrainingQuantity(Model):
    code: str
    series: int


class TrainingOrigin(Model):
    """Usable series of one origin. The two are never one sum: a week from space is no station."""

    code: Origin
    series: int
    values: int


class TrainingSource(Model):
    code: str
    name_en: str
    name_sl: str
    series: int


class TrainingExport(Model):
    """The files with the values, which only the server can write: the open series, and `inside` with the others that
    the caller may see, both of the origin that was asked for. `command` is null if none of them is open."""

    values: int
    bytes: int
    command: str | None
    inside_series: int = Field(description="Usable series that may not be passed on; 0 for who may not see them.")
    inside_command: str | None
    satellite_series: int = Field(description="Usable series from satellites, which are written only when asked for.")
    satellite_command: str | None = Field(
        description="Writes the measured series and those from satellites, as far as the caller sees them."
    )


class TrainingData(Model):
    computed_at: dt.datetime
    splits: list[TrainingSplit]
    split: str = Field(description="The one that is used here.")
    origin: Origin = Field(description="What everything here counts, but for `origins`.")
    origins: list[TrainingOrigin] = Field(description="Both, whatever was asked for.")
    rule: TrainingRule
    first_year: int
    last_year: int
    totals: TrainingCounts
    domains: list[TrainingDomain]
    reasons: list[TrainingReasonCount]
    quantities: list[TrainingQuantity]
    sources: list[TrainingSource] = Field(description="Of the usable series, those with the most first.")
    export: TrainingExport
    attribution: list[Credit] = []


class TrainingReason(Model):
    code: str
    n: float | None
    of: float | None
    of_series: int | None = Field(None, description="Of a copy: the series that is kept.")


class TrainingParts(Model):
    """Years of values in each part: gaps do not count."""

    train: float
    validation: float
    test: float


class TrainingSeries(Model):
    id: str
    series_id: int | None = Field(description="Null for what is computed, such as the calendar.")
    name: str
    place: str | None
    quantity: str
    unit: str | None
    step_s: int
    domain: Theme
    origin: Origin | None = Field(description="Null for what is computed, such as the calendar.")
    source: str | None
    source_title: str
    licence: Terms
    licence_title: str
    export: bool
    state: State
    reason: TrainingReason | None
    first: dt.date | None
    last: dt.date | None
    usable_years: float = Field(description="The longest stretch without a big gap.")
    usable_first: dt.date | None
    usable_last: dt.date | None
    stretches: list[list[dt.date]] = Field(
        description="All stretches above the floor, each as its first and last day; values and parts count them all."
    )
    parts: TrainingParts
    values: int
    share: float = Field(description="How much of the usable stretch is there, in %.")
    context: int = Field(description="How many series stand beside it.")
    years: list[float | None] = Field(
        description="How full each year is, in %, from `first_year` on; null before the first and after the last value."
    )


class TrainingSeriesPage(Model):
    total: int
    next_cursor: str | None
    items: list[TrainingSeries]


class TrainingBeside(TrainingSeries):
    known: Literal["past", "ahead"] = Field(description="Known only up to now, or in advance.")
    why: Literal["upstream", "same_place", "near", "catchment_rain", "calendar", "weather_issued", "day_ahead"]


class TrainingTarget(Model):
    target: TrainingSeries
    beside: list[TrainingBeside]


class TrainingContextPage(Model):
    total: int
    next_cursor: str | None
    items: list[TrainingTarget]
