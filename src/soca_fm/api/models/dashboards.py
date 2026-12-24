"""A dashboard is a document: where its widgets stand, what each shows, and its filters (plan 15 part D).

The document is checked here on every save, so that what is stored can always be drawn. The web
application takes its types, and the editor its choices, from the same schema (docs/openapi.json).
A widget says what to show, never values: they are fetched for whoever looks, as that person may see them.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .common import Model

COLUMNS = 12
WIDGETS_MAX = 40

Period = Literal["1d", "7d", "30d", "1y"]
Code = Annotated[str, StringConstraints(pattern=r"^(\$quantity|[a-z][a-z0-9_]{0,63})$")]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9](?:[a-z0-9-]{0,58}[a-z0-9])?$")]
WidgetId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9]{0,15}$")]


class Widget(Model):
    title_en: str | None = Field(
        None, max_length=120, description="Its own title; without one the widget names itself."
    )
    title_sl: str | None = Field(None, max_length=120)


class MapWidget(Widget):
    """The newest value of a quantity at every place."""

    type: Literal["map"]
    quantity: Code = Field(description="A quantity code, or `$quantity`: the dashboard's filter.")


class TimeseriesWidget(Widget):
    """A series over the dashboard's period, with its thresholds."""

    type: Literal["timeseries"]
    series: int = Field(ge=1)
    period: Period | None = Field(None, description="Its own period; without one that of the dashboard.")


class StatWidget(Widget):
    """One number: the newest value of a series, or a count of open alerts."""

    type: Literal["stat"]
    series: int | None = Field(None, ge=1)
    count: Literal["open_alarms", "open_warnings"] | None = None

    @model_validator(mode="after")
    def _one_of_them(self) -> StatWidget:
        if (self.series is None) == (self.count is None):
            raise ValueError("a stat shows either a series or a count")
        return self


class AlertListWidget(Widget):
    """The open alerts on hazards."""

    type: Literal["alert_list"]
    min_level: Literal["info", "warning", "alarm"] = "warning"
    top: int = Field(10, ge=1, le=50)


class OfficialWarningsWidget(Widget):
    """ARSO's official warnings, in force and announced."""

    type: Literal["official_warnings"]


class IndicatorWidget(Widget):
    """An indicator with a written definition: its number, the places behind it as rows, or both; or on a map."""

    type: Literal["indicator"]
    code: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    view: Literal["number", "rows", "both", "map"] = "both"
    top: int = Field(10, ge=1, le=50)


class RankingWidget(Widget):
    """The places with the highest (or lowest) newest value of a quantity."""

    type: Literal["ranking"]
    quantity: Code
    order: Literal["highest", "lowest"] = "highest"
    top: int = Field(10, ge=1, le=50)


class TableWidget(Widget):
    """The newest events."""

    type: Literal["table"]
    source: Literal["events"] = "events"
    top: int = Field(10, ge=1, le=50)


class BarWidget(Widget):
    """Events of the last days counted by type or by day."""

    type: Literal["bar"]
    by: Literal["type", "day"] = "type"
    days: int = Field(7, ge=1, le=31)


class HeatCalendarWidget(Widget):
    """The daily means of a series over the last year, a cell a day."""

    type: Literal["heat_calendar"]
    series: int = Field(ge=1)


class ExposureMapWidget(Widget):
    """Municipalities coloured by what lies in the hazard the reader chose; for admins the single buildings of one."""

    type: Literal["exposure_map"]


class ExposureSummaryWidget(Widget):
    """Buildings, estimated residents and critical facilities in the hazard, in the country or the chosen municipality."""

    type: Literal["exposure_summary"]


class ExposureRankingWidget(Widget):
    """The municipalities with the most in the hazard, by the measure the reader chose."""

    type: Literal["exposure_ranking"]
    top: int = Field(15, ge=1, le=50)


class ExposureBuildingsWidget(Widget):
    """The single buildings of the chosen municipality in the hazard; the API gives them to admins only."""

    type: Literal["exposure_buildings"]
    top: int = Field(50, ge=1, le=200)


class BuoyWidget(Widget):
    """The oceanographic buoy Vida: the drawing of the sea at the buoy, or one of the pictures that go with it."""

    type: Literal["buoy"]
    view: Literal["scene", "currents", "year", "layers", "rose", "storms"] = "scene"


class LakeWidget(Widget):
    """Lake Cerknica: its floor filling and emptying along the years, or one of the pictures that go with it."""

    type: Literal["lake"]
    view: Literal["scene", "weeks", "sameday", "year", "years"] = "scene"


class SnowWidget(Widget):
    """The snow at Kredarica: growing and melting at the hut since 1955, or one of the pictures that go with it."""

    type: Literal["snow"]
    view: Literal["scene", "winter", "winters", "sameday", "years"] = "scene"


class RiverBedWidget(Widget):
    """The sinking bed of the Mura: how high the water stands at the same flow since 1956, or the numbers behind it."""

    type: Literal["river_bed"]
    view: Literal["scene", "years", "periods"] = "scene"


class RiverTownWidget(Widget):
    """Kostanjevica na Krki on its island and the level of the Krka at Podbočje, or the numbers behind it."""

    type: Literal["river_town"]
    view: Literal["scene", "floods", "months"] = "scene"


class PropertyMarketWidget(Widget):
    """What used flats and houses were sold for, by municipality and year: a map, the years, or a table."""

    type: Literal["property_market"]
    view: Literal["map", "years", "places"] = "map"


class RadiationWidget(Widget):
    """Why natural radiation rises with rain and falls under snow: a scene, or one of the pictures that go with it."""

    type: Literal["radiation"]
    view: Literal["rain", "whatif", "snow", "night", "front", "height"] = "rain"


class BurjaWidget(Widget):
    """The burja at Podnanos: one storm in the valley under Nanos, or one of the pictures that go with it."""

    type: Literal["burja"]
    view: Literal["scene", "force", "year"] = "scene"


class BasinWidget(Widget):
    """The Ljubljana basin under a temperature inversion: a winter as a scene, or the days compared."""

    type: Literal["basin"]
    view: Literal["scene", "why", "days"] = "scene"


class PowerGridWidget(Widget):
    """The electricity of one day on a map of the grid, or the measured flows on lines of 2015 and 2016."""

    type: Literal["power_grid"]
    view: Literal["day", "archive"] = "day"


class SunPriceWidget(Widget):
    """Sun, water and the price of electricity: a day by the hour, or one of the pictures that go with it."""

    type: Literal["sun_price"]
    view: Literal["day", "price", "evening", "imports"] = "day"


class NetworkChargeWidget(Widget):
    """The time blocks of the network charge: a clock of the day, the bill of a household, or what holds and what does not."""

    type: Literal["network_charge"]
    view: Literal["clock", "household", "claims"] = "clock"


class BatteryWidget(Widget):
    """What a battery at the grid earns: a calculator, one day of it, the income by month, or what it stands on."""

    type: Literal["battery"]
    view: Literal["money", "day", "months", "basis"] = "money"


class SourceArrivalsWidget(Widget):
    """The sources of data in the order they came: a line of time to zoom and play, or the table that goes with it."""

    type: Literal["source_arrivals"]
    view: Literal["timeline", "table"] = "timeline"


class TrainingDataWidget(Widget):
    """The series good enough to train a forecasting model with: the proposal by field, each series, or a series with
    what goes beside it."""

    type: Literal["training_data"]
    view: Literal["proposal", "single", "context"] = "proposal"


class TextWidget(Widget):
    """Words: paragraphs, headings, lists, bold and links in Markdown; never HTML."""

    type: Literal["text"]
    md_en: str = Field("", max_length=5000)
    md_sl: str = Field("", max_length=5000)


AnyWidget = Annotated[
    MapWidget
    | TimeseriesWidget
    | StatWidget
    | AlertListWidget
    | OfficialWarningsWidget
    | IndicatorWidget
    | RankingWidget
    | TableWidget
    | BarWidget
    | HeatCalendarWidget
    | ExposureMapWidget
    | ExposureSummaryWidget
    | ExposureRankingWidget
    | ExposureBuildingsWidget
    | BuoyWidget
    | LakeWidget
    | SnowWidget
    | RiverBedWidget
    | RiverTownWidget
    | PropertyMarketWidget
    | RadiationWidget
    | BurjaWidget
    | BasinWidget
    | PowerGridWidget
    | SunPriceWidget
    | NetworkChargeWidget
    | BatteryWidget
    | SourceArrivalsWidget
    | TrainingDataWidget
    | TextWidget,
    Field(discriminator="type"),
]


class Place(Model):
    """Where a widget stands, on a grid of 12 columns."""

    id: WidgetId
    x: int = Field(ge=0, lt=COLUMNS)
    y: int = Field(ge=0, le=500)
    w: int = Field(ge=1, le=COLUMNS)
    h: int = Field(ge=1, le=30)


class DashboardFilters(Model):
    """What a filter starts with; the choice of a reader is in the address."""

    period: Period = "7d"
    quantity: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")] | None = Field(
        None, description="With one, the dashboard has a choice of quantity, for the widgets that say `$quantity`."
    )
    hazard: Literal["flood", "landslide", "wildfire"] | None = Field(
        None, description="With one, the dashboard has a choice of hazard, for the widgets `exposure_…`."
    )


Category = Literal["situation", "environment", "safety", "infrastructure", "system"]


class DashboardSpec(Model):
    category: Category | None = Field(None, description="The group it stands in on the page of dashboards.")
    about_en: str | None = Field(None, max_length=300, description="One sentence: the question it answers.")
    about_sl: str | None = Field(None, max_length=300)
    draft: bool | None = Field(None, description="Nobody of its audience has used it yet; the pages say so.")
    layout: list[Place] = Field(max_length=WIDGETS_MAX)
    filters: DashboardFilters
    widgets: dict[WidgetId, AnyWidget] = Field(max_length=WIDGETS_MAX)

    @model_validator(mode="after")
    def _fits(self) -> DashboardSpec:
        ids = [p.id for p in self.layout]
        if len(set(ids)) != len(ids) or set(ids) != set(self.widgets):
            raise ValueError("every widget has one place in the layout, and every place a widget")
        if any(p.x + p.w > COLUMNS for p in self.layout):
            raise ValueError(f"a widget reaches over the {COLUMNS} columns")
        for i, a in enumerate(self.layout):
            for b in self.layout[i + 1 :]:
                if a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h:
                    raise ValueError(f"{a.id} and {b.id} lie on each other")
        if self.filters.quantity is None and any(
            getattr(w, "quantity", "") == "$quantity" for w in self.widgets.values()
        ):
            raise ValueError("a widget asks for $quantity, and the dashboard has no such filter")
        if self.filters.hazard is None and any(w.type.startswith("exposure_") for w in self.widgets.values()):
            raise ValueError("a widget shows a hazard, and the dashboard has no such filter")
        return self

    def series(self) -> list[int]:
        """The series that its widgets name."""
        return sorted({n for w in self.widgets.values() if (n := getattr(w, "series", None))})


class DashboardItem(Model):
    slug: str = Field(examples=["rivers"])
    title: str = Field(description="In the language asked for, else in the other.")
    title_en: str | None = None
    title_sl: str | None = None
    access_class: Literal["public", "restricted", "internal"]
    version: int
    updated_at: dt.datetime
    category: Category | None = Field(None, description="As in its document; without one it stands under other.")
    may_edit: bool = Field(description="Whether the caller may save a new version.")


class DashboardCard(DashboardItem):
    about: str | None = Field(
        None, description="The question it answers, in the language asked for, else in the other."
    )
    draft: bool = Field(description="Nobody of its audience has used it yet.")
    quantities: list[str] = Field(
        description="The quantity of each widget that shows one, from the top left: what the dashboard is about."
    )


class DashboardList(Model):
    items: list[DashboardCard]
    may_create: bool


class Dashboard(DashboardItem):
    spec: DashboardSpec


class DashboardChange(Model):
    title_en: str = Field(min_length=1, max_length=120)
    title_sl: str = Field(min_length=1, max_length=120)
    access_class: Literal["public", "restricted", "internal"] = Field(
        "internal", description="Who sees that it exists. `public` is an admin's to give."
    )
    version: int = Field(ge=0, description="The version that was edited; 0 for a new dashboard.")
    spec: DashboardSpec


class DashboardVersion(Model):
    version: int
    saved_at: dt.datetime
    saved_by: str | None = None
    title_en: str | None = None
    title_sl: str | None = None
    spec: DashboardSpec


class DashboardVersions(Model):
    items: list[DashboardVersion]
