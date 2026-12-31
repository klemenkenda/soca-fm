"""Values: the latest per entity, the values of a series over time."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import Credit, Model

Resolution = Literal["auto", "raw", "1h", "1d"]
Used = Literal["raw", "1h", "1d"]
Remark = Literal["below_detection", "fewer_than", "above_range"]
REMARK = (
    "The value is a limit, not a measurement. below_detection: less than `value`, the least the method can tell. "
    "fewer_than: counted, some were found, but fewer than `value`. above_range: more than `value`."
)


class LatestItem(Model):
    entity_id: int
    name: str
    type: str
    country: str | None = Field(None, description="Two letters, of a place known to be abroad.", examples=["AT"])
    lon: float | None = None
    lat: float | None = None
    series_id: int
    series_name: str | None = Field(
        None, description="The series' own name, where the quantity leaves open what the value is of: which fuel."
    )
    series_name_sl: str | None = None
    ts: dt.datetime
    value: float | None = Field(None, description="Null when the value is flagged as invalid.")
    remark: Remark | None = Field(None, description=REMARK)
    unit: str | None = None
    official: bool
    age_s: float = Field(description="Seconds between the value's time and the making of this answer.")
    alert_level: Literal["info", "warning", "alarm"] | None = Field(
        None, description="The highest level of the alerts open on the series."
    )


class LatestPage(Model):
    quantity: str
    items: list[LatestItem]
    truncated: bool = Field(False, description="More entities than one answer carries: narrow the bbox.")
    attribution: list[Credit] = []


class Columns(Model):
    ts: list[dt.datetime] = Field(description="Times in UTC; with a resolution the start of each bucket.")
    value: list[float | None] = Field(description="The values; with a resolution the mean of each bucket.")
    min: list[float | None] | None = Field(None, description="With a resolution only.")
    max: list[float | None] | None = Field(None, description="With a resolution only.")
    remarks: dict[Remark, list[int]] | None = Field(
        None, description=f"Of values as stored: the positions in `value` that have a remark. {REMARK}"
    )


class SeriesData(Columns):
    """Columns, not rows: `ts[i]` goes with `value[i]`."""

    series_id: int
    unit: str | None = None
    start: dt.datetime = Field(description="Inclusive.")
    end: dt.datetime = Field(description="Exclusive.")
    resolution: Used = Field(description="What was used: the values as stored, or buckets of an hour or a day.")
    attribution: list[Credit] = []


class DaysSeries(Model):
    key: str
    series_id: int
    entity_id: int | None = Field(None, description="Where it is measured, at `/entities/{entity_id}`.")
    unit: str | None = None
    values: list[float | None] = Field(description="One per day from `first` on; None where there is no value.")


class SeriesDays(Model):
    """Whole series by the day, short enough to be read at once: for pictures that go through all years."""

    first: dt.date = Field(description="The day of the first value of every series here.")
    series: list[DaysSeries]
    attribution: list[Credit] = []


class DataSeries(Columns):
    series_id: int
    unit: str | None = None


class QueryData(Model):
    start: dt.datetime
    end: dt.datetime
    resolution: Used
    series: list[DataSeries]
    attribution: list[Credit] = []


class DataQuery(BaseModel):
    """Several series over one range, in one call."""

    model_config = ConfigDict(extra="forbid")

    series: list[int] = Field(min_length=1, max_length=50, description="Series ids.", examples=[[412, 413]])
    start: dt.datetime | None = Field(None, description="Inclusive. Default: seven days before `end`.")
    end: dt.datetime | None = Field(None, description="Exclusive. Default: now.")
    resolution: Resolution = "auto"
    max_points: int = Field(2000, ge=10, le=100_000, description="Per series, for `auto`.")
