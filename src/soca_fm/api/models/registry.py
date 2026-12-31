"""Sources, quantities, entities, series."""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import Field

from .common import Credit, Model
from .data import REMARK, Remark

AccessClass = Literal["public", "restricted", "internal"]


# ------------------------------------------------------------------ sources, quantities
class Citation(Model):
    text: str = Field(description="Who made the product and what it is called.")
    doi: str | None = Field(
        None, description="Its DOI; null when its record names none.", examples=["10.24381/ee82e357"]
    )


class Original(Model):
    name: str = Field(description="What the file holds.", examples=["2024"])
    url: str = Field(description="Where we got it.")
    fetched: dt.date = Field(description="The day we got it.")


class Source(Model):
    name: str = Field(description="The identifier of the source.", examples=["arso_live"])
    title: str = Field(examples=["ARSO live measurements"])
    domain: str = Field(examples=["meteo"])
    publisher: str | None = None
    landing_url: str | None = None
    licence: str | None = Field(None, examples=["CC BY 4.0"])
    licence_url: str | None = None
    attribution: str | None = None
    citations: list[Citation] = Field(
        [], description="The products of the source that we hold, as their publishers ask to be cited."
    )
    originals: list[Original] = Field(
        [], description="The publisher's own files that the values are read from, where only those are the original."
    )
    access_class: AccessClass
    n_series: int = Field(description="Series of this source that the caller may see.")
    n_road_sections: int = Field(
        0,
        description="Road sections with single travel times, there only when a car drove over them. They are no series "
        "and are not in `n_series`; their values are in `n_obs`.",
    )
    n_obs: int = Field(0, description="Values in those series and road sections.")
    first_ts: dt.datetime | None = Field(None, description="The earliest value of those series.")
    last_ts: dt.datetime | None = Field(None, description="The latest value of those series.")


class UsedForecast(Model):
    group: str = Field(description="A group of `/forecasts`.", examples=["rivers"])
    title: str
    role: Literal["target", "input", "history"] = Field(
        description="`target`: series of this source are forecast. `input`: the forecast reads it. "
        "`history`: its older values of the same quantity stand in where the target has none, also in the back-tests."
    )


class UsedDashboard(Model):
    slug: str = Field(examples=["rivers"])
    title: str


class Arrival(Model):
    name: str = Field(description="The identifier of the source.", examples=["arso_live"])
    title: str = Field(description="Its name in plain words.", examples=["ARSO, live measurements"])
    brings: str | None = Field(None, description="What it brings, in half a sentence.")
    domain: str = Field(examples=["hydro"])
    publisher: str | None = None
    access_class: AccessClass
    added_at: dt.datetime | None = Field(None, description="When the first data of the source were in the system.")
    fetched_at: dt.datetime | None = Field(
        None, description="When a file of it was last fetched, where the loader keeps that."
    )
    n_series: int = Field(description="Series the caller may see, road sections included.")
    n_events: int = 0
    n_records: int = Field(0, description="Records of a register: buildings, roads, health care providers.")
    first_ts: dt.datetime | None = Field(None, description="The earliest value or event.")
    last_ts: dt.datetime | None = Field(None, description="The latest value or event; it may lie ahead.")
    forecasts: list[UsedForecast] = []
    dashboards: list[UsedDashboard] = []


class Arrivals(Model):
    items: list[Arrival]


class Totals(Model):
    sources: int = Field(description="Sources in the registry, of every class.", examples=[43])
    series: int = Field(description="Series in the registry, of every class.", examples=[83000])
    road_sections: int = Field(
        0, description="Road sections with single travel times: not counted as series.", examples=[156000]
    )
    events: int = Field(0, description="Events: accidents, interventions, lightning, warnings.", examples=[1844000])
    places: int = Field(
        0, description="Places and facilities: stations, settlements, bridges, plants, ...", examples=[31000]
    )
    buildings: int = Field(0, description="Buildings of the cadastre.", examples=[1173376])
    observations: int = Field(description="Values in all those series and road sections.", examples=[1250000000])


class Growth(Model):
    """What came lately, for everybody: counts of all classes, nothing that names a source."""

    observations: list[int] = Field(
        description="Values measured in each of the last spans of 24 hours, the oldest first."
    )
    events: list[int] = Field(description="Events that began in each of them.")


class SourcePage(Model):
    items: list[Source]
    next: str | None = None
    total: Totals | None = Field(
        None, description="All there is, also what the caller may not see: the items are the caller's part of it."
    )


class SourceDetail(Source):
    pass


class CatalogueGroup(Model):
    domain: str = Field(examples=["hydro"])
    quantity: str = Field(description="A quantity code; `-` for series of no quantity.", examples=["discharge"])
    source: str = Field(examples=["arso_hydro"])
    n_series: int
    n_obs: int = Field(description="Values in those series.")


class CatalogueVariable(Model):
    variable: str = Field(description="The provider's variable; `-` where it has none.", examples=["Q"])
    name: str | None = Field(None, description="What it is, in English; null where its series have different names.")
    name_sl: str | None = Field(None, description="The same in Slovenian; null where we have no Slovenian for it.")
    quantity: str = Field(examples=["discharge"])
    unit: str | None = None
    n_series: int
    n_obs: int
    first_ts: dt.datetime | None = None
    last_ts: dt.datetime | None = None


class MapShape(Model):
    entity_id: int
    name: str
    geometry: dict[str, Any] = Field(description="GeoJSON geometry, simplified.")


class MapMunicipality(MapShape):
    residents: int | None = Field(
        None, description="Inhabitants, estimated from the 1 km grid of the Census 2021. null: not known."
    )


class MapBand(Model):
    km: int
    geometry: dict[str, Any]


class MapBase(Model):
    country: dict[str, Any] | None = Field(None, description="The outline of the country, GeoJSON, simplified.")
    municipalities: list[MapMunicipality]
    rivers: list[MapShape] = Field(description="Watercourses longer than 40 km, and those that take their water on.")
    bands: list[MapBand] = Field([], description="Rounded buffers around the country, for a veil that fades outward.")


class MapRoad(Model):
    kind: str = Field(description="`motorway` (with expressways) or `main`.")
    geometry: dict[str, Any] = Field(description="GeoJSON, all roads of the kind in one MultiLineString.")


class MapRoads(Model):
    roads: list[MapRoad]


class GridLine(Model):
    entity_id: int
    name: str
    unnamed: bool = Field(description="The register has no name for it; `name` is only its voltage.")
    between: list[str] = Field(description="Of an unnamed line tied to exactly two substations: their names.")
    voltage_kv: int | None = None
    geometry: dict[str, Any] = Field(description="GeoJSON, simplified.")


class GridPlace(Model):
    entity_id: int
    name: str
    lon: float
    lat: float


class GridPlant(GridPlace):
    plant_kind: str | None = None
    power_mw: float | None = Field(None, description="Empty where no source we hold has it.")
    power_source: str | None = Field(None, description="Whose number `power_mw` is.")


class MapGrid(Model):
    lines: list[GridLine]
    substations: list[GridPlace]
    plants: list[GridPlant] = Field(description="The large ones only.")
    attribution: list[Credit]


class WaterValue(Model):
    day: dt.date
    value: float
    unit: str
    flag: Remark | Literal["not_exact"] | None = Field(
        None,
        description=f"{REMARK} not_exact: of bacteria, fewer or more than `value`; which of the two is not known.",
    )


class WaterCount(Model):
    quantity: str = Field(examples=["water_ecoli"])
    days: int = Field(description="Days with a sample since `since`.")
    above: int | None = Field(None, description="Those of them with a value above the limit; None: it has no limit.")
    last: WaterValue = Field(description="The newest value there is, also from before `since`; the highest of its day.")


class WaterArea(Model):
    entity_id: int
    code: str = Field(description="The number of the supply area in the national monitoring.")
    name: str
    users: int | None = None
    last_sample: dt.date
    counts: list[WaterCount] = Field(description="A row for each quantity with a series here.")
    level: Literal["settlement", "municipality"] | None = Field(None, description="What the point is of.")
    how: str | None = Field(
        None,
        examples=["source", "middle", "municipality", "name"],
        description="Codes; new ones may come. How the place was found: the main settlement served, shown by a source; the middle of the settlements "
        "served; only the municipality is known; the settlement of that name, not checked. None: no place is known.",
    )
    by_source: bool | None = Field(None, description="False: by the name of the area alone, not checked.")
    lat: float | None = Field(None, description="Approximate: of `place`, never of a tap or a water source.")
    lon: float | None = None
    place: str | None = Field(None, description="The settlement or municipality; none for `middle`.")
    municipality: str | None = Field(None, description="None also where the area lies in several.")
    source_url: str | None = None
    source_day: dt.date | None = Field(None, description="The day on which the source was read.")


class MapWaterAreas(Model):
    since: int = Field(description="The year from which days are counted.")
    sampled_since: int = Field(description="Areas without a sample since the beginning of this year are left out.")
    items: list[WaterArea] = Field(description="With and without a place.")
    attribution: list[Credit]


class MapGroup(Model):
    kind: str = Field(
        description="measured, forecast, model, satellite, statistic, derived, metadata or reading (single readings)."
    )
    source: str
    n: int
    domain: str | None = Field(
        None, description="Where it is not that of the source: `meteo` for a weather station of a source of waters."
    )


class MapSite(Model):
    entity_id: int
    name: str
    type: str
    lon: float | None = None
    lat: float | None = None
    n_series: int
    last_ts: dt.datetime | None = Field(None, description="The newest end of its series (forecasts at most 3 h ahead).")
    groups: list[MapGroup]


class MapSites(Model):
    sites: list[MapSite] = Field(description="Places with a position.")
    unplaced: list[MapSite] = Field(description="Places without one, road stretches left out.")


class Catalogue(Model):
    groups: list[CatalogueGroup] = Field(
        description="The series the caller sees, counted by domain, quantity and source, that match `q`."
    )
    variables: list[CatalogueVariable] | None = Field(
        None, description="With `source`: its variables, the most series first, at most 200."
    )
    n_variables: int | None = Field(None, description="With `source`: all its variables that match.")


class Quantity(Model):
    code: str = Field(examples=["air_temperature"])
    name: str | None = Field(None, description="In the language asked for.", examples=["Air temperature"])
    unit: str = Field(description="The canonical unit.", examples=["Cel"])
    setting: str | None = Field(None, examples=["air"])
    valid_min: float | None = Field(None, description="The plausible range for Slovenia.")
    valid_max: float | None = None


class QuantityPage(Model):
    items: list[Quantity]
    next: str | None = None


# ------------------------------------------------------------------ entities
PlantKind = Literal["solar", "wind", "hydro", "pumped", "thermal", "nuclear", "biomass", "biogas", "waste", "other"]


class Entity(Model):
    entity_id: int
    type: str = Field(examples=["station"])
    name: str
    lon: float | None = Field(None, description="Of the point, or of a point on the line or in the area.")
    lat: float | None = None
    geom_quality: Literal["exact", "approximate", "settlement", "unknown"]
    elevation_m: float | None = None
    parent_id: int | None = None
    plant_kind: PlantKind | None = Field(
        None, description="Of a power plant: what makes the electricity; `other` also when it is not known."
    )
    power_mw: float | None = Field(None, description="Of a power plant: its power, where a source we hold has it.")


class PlantKindCount(Model):
    code: PlantKind
    n: int
    n_placed: int


class EntityType(Model):
    code: str = Field(examples=["fire_station"])
    name: str | None = Field(None, description="In the caller's language.", examples=["Fire station"])
    geom_kind: str = Field(description="What it is on a map: point, line or polygon.")
    critical: bool = Field(description="Counted as a critical place in the exposure to hazards.")
    n: int = Field(
        description="Entities of this type that the caller sees; 0 also when there are some that they may not see."
    )
    n_placed: int = Field(description="Those of them that have a place on the map.")
    sources: list[str] = Field([], description="The registers they were made from (see `attribution`).")
    kinds: list[PlantKindCount] = Field([], description="Of the two types of power plants: how many of each kind.")


class MapNetwork(Model):
    layer: Literal["roads", "rivers", "floods"] = Field(description="A layer of `/tiles/{layer}/...`.")
    sources: list[str] = []


class EntityTypeList(Model):
    items: list[EntityType]
    networks: list[MapNetwork] = Field([], description="Tile layers that are not entities, with who to credit.")
    attribution: list[Credit] = []


class EntityPage(Model):
    items: list[Entity]
    next: str | None = None
    attribution: list[Credit] = []


class Feature(Model):
    type: Literal["Feature"] = "Feature"
    id: int
    geometry: dict[str, Any] | None
    properties: dict[str, Any]


class FeatureCollection(Model):
    """GeoJSON (RFC 7946), with the page's `next` beside the features."""

    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[Feature]
    next: str | None = None
    truncated: bool = Field(False, description="There are more entities than one answer carries: use the tiles.")
    attribution: list[Credit] = []


class Xref(Model):
    scheme: str = Field(examples=["arso_hydro"])
    code: str


class RelationTo(Model):
    type: str = Field(examples=["upstream_of"])
    direction: Literal["out", "in"] = Field(description="`out`: from this entity to the other.")
    entity_id: int
    name: str
    entity_type: str
    weight: float | None = None
    plant_kind: PlantKind | None = Field(None, description="Of a power plant, as in `Entity`.")


class Series(Model):
    series_id: int
    key: str = Field(description="The stable text identifier.", examples=["arso_live:1234:t"])
    source: str
    entity_id: int | None = None
    quantity: str | None = Field(None, examples=["air_temperature"])
    variable: str | None = Field(None, description="The provider's own name of the variable.")
    name: str | None = Field(
        None,
        description="What the series is, in English: it tells apart series of one place and quantity.",
        examples=["Production of hydro plants on the transmission grid"],
    )
    name_sl: str | None = Field(None, description="The same in Slovenian; null where we have no Slovenian for it.")
    unit: str | None = None
    statistic: str = Field(examples=["instant"])
    period_s: float | None = Field(None, description="Seconds between values; null: irregular.")
    time_label: Literal["instant", "period_start", "period_end", "local_day"]
    time_source: Literal["feed", "fetch"]
    kind: str = Field(examples=["measured"])
    official: bool
    access_class: AccessClass
    first_ts: dt.datetime | None = None
    last_ts: dt.datetime | None = None
    n_obs: int | None = None
    place: str | None = Field(None, description="The name of its place, when the caller may see the place.")
    on_map: bool | None = Field(None, description="Whether its place has a position, so that a map can show it.")


class Latest(Model):
    ts: dt.datetime
    value: float | None = Field(None, description="Null when the value is flagged as invalid.")
    remark: Remark | None = Field(None, description=REMARK)
    prev_ts: dt.datetime | None = None
    prev_value: float | None = None


class SeriesWithLatest(Series):
    latest: Latest | None = None


class SeriesPage(Model):
    items: list[Series]
    next: str | None = None
    attribution: list[Credit] = []


class SeriesLatest(Model):
    items: list[SeriesWithLatest]
    attribution: list[Credit] = []


class SeriesDetail(SeriesWithLatest):
    meta: dict[str, Any] = Field({}, description="What the provider says beside the values; public series only.")
    attribution: list[Credit] = []


class WaterImages(Model):
    n: int = Field(description="How many satellite images the calculation was fitted on.")
    first: dt.date
    last: dt.date


class WaterNow(Model):
    """The area of a lake that comes and goes: calculated from the level of its gauge, not measured."""

    level_cm: float | None = Field(None, description="The newest level of the gauge.")
    ts: dt.datetime | None = Field(None, description="Its time.")
    area_m2: float | None = Field(None, description="The area at that level.")
    low_m2: float | None = Field(None, description="The lower end of the range that held 9 of 10 errors.")
    high_m2: float | None = Field(None, description="Its upper end.")
    why_not: Literal["no_level", "old", "too_high"] | None = Field(
        None, description="Why there is no area: no level, one older than 6 hours, or one above `top_cm`."
    )
    outline: dict[str, Any] | None = Field(
        None, description="GeoJSON of the water at that level, calculated too; none below `outline_from_cm`."
    )
    outline_from_cm: float = Field(description="Below this level the lake is scattered water and gets no outline.")
    top_cm: float = Field(description="The highest level at which the lake was seen from space.")
    largest_m2: float = Field(description="The largest extent seen.")
    images: WaterImages
    attribution: list[Credit] = []


Range = tuple[float, float, float]


class WaterAhead(Model):
    """What is expected of the lake on a day to come: low, middle and high (5, 50 and 95 %)."""

    day: dt.date
    level_cm: Range
    area_m2: tuple[float | None, float | None, float | None] = Field(
        description="With the error of the curve in it; None above `top_cm`."
    )


class WaterCourse(Model):
    """What the lake did in an earlier year from a similar level at this time of the year: not a forecast."""

    year: int
    level_cm: list[float | None] = Field(
        description="One per day, from the day after `issued_at` on, or after today without one."
    )


class WaterForecast(Model):
    issued_at: dt.datetime | None = Field(None, description="None: there is no forecast of the last 36 hours.")
    rain_from: dt.datetime | None = Field(None, description="The run of the weather model whose rain was used.")
    rain_days: int = Field(
        7, description="After so many days ahead rain is hardly foreseen: the later days are much less certain."
    )
    days: list[WaterAhead] = Field(
        description="From the day after `issued_at` on: nine, or fewer when the rain was late."
    )
    past: list[WaterCourse] = []


class WaterHistory(Model):
    """The level of the lake's gauge day by day, and the curve that makes areas of it."""

    entity_id: int | None = Field(None, description="The lake itself, at `/entities/{entity_id}`.")
    first: dt.date = Field(description="The day of the first item of `levels`; the others follow day by day.")
    levels: list[int | None] = Field(description="Mean level of the day in cm; None where there is none.")
    ts: dt.datetime | None = Field(None, description="The time of the newest reading.")
    level_cm: float | None = Field(None, description="The newest reading.")
    curve: list[tuple[int, int, int, int]] = Field(
        description="Rows of level in cm, area, lower and upper end of its range in ha; straight lines between them."
    )
    outline_from_cm: float = Field(description="Below this level the lake is scattered water.")
    top_cm: float = Field(description="The highest level at which the lake was seen from space; no area above it.")
    largest_m2: float
    images: WaterImages
    forecast: WaterForecast | None = Field(None, description="None while nobody makes one, or when it is old.")
    attribution: list[Credit] = []


class EntityDetail(Entity):
    valid_from: dt.date | None = None
    valid_to: dt.date | None = None
    access_class: AccessClass
    power_source: str | None = Field(None, description="Whose number `power_mw` is.", examples=["OpenStreetMap"])
    attrs: dict[str, Any] = {}
    geometry: dict[str, Any] | None = Field(None, description="GeoJSON geometry.")
    xrefs: list[Xref] = Field([], description="The entity under its providers' identifiers.")
    relations: list[RelationTo] = []
    series: list[SeriesWithLatest] = Field([], description="Its series, each with the latest value.")
    attribution: list[Credit] = []


class Node(Model):
    entity_id: int
    type: str
    name: str
    lon: float | None = None
    lat: float | None = None
    depth: int = Field(description="Steps from the entity asked for.")


class Edge(Model):
    src_id: int
    dst_id: int
    type: str
    weight: float | None = None


class Neighbourhood(Model):
    nodes: list[Node]
    edges: list[Edge]
    truncated: bool = False


class MapFieldItem(Model):
    id: str = Field(examples=["air_temperature"])
    unit: str
    periods: list[str] = Field(description="The first is the one to start with.")


class MapFieldList(Model):
    items: list[MapFieldItem]


class MapField(Model):
    """A quantity on a grid. `values` is base64 of one byte a cell, row by row from the north-west:
    0 for no value, 1 to 255 for `min` to `max`. The rows are evenly spaced in web Mercator."""

    id: str
    period: str
    unit: str
    bounds: list[list[float]] = Field(description="South-west and north-east corner, each latitude and longitude.")
    nx: int
    ny: int
    min: float
    max: float
    values: str
    stations: int | None = Field(None, description="Stations it was estimated from.")
    lowest: float | None = Field(None, description="The lowest value measured at one of them.")
    highest: float | None = None
    time: dt.datetime | None = Field(None, description="The newest measurement in it.")
    mean: float | None = Field(None, description="Of a climate average: the mean of the country.")
    change: float | None = Field(None, description="Of a climate average: from 1961-1990 to 2015-2024.")
    attribution: list[Credit] = []


class TrafficCounter(Model):
    entity_id: int
    name: str
    direction: str = Field(description="As the operator names it; empty where it does not.")
    road: str | None = None
    lon: float
    lat: float
    ts: dt.datetime
    lanes: int
    flow: float = Field(description="Vehicles an hour, over all lanes.")
    occupancy: float | None = Field(None, description="Percent of the time a vehicle is above the fullest lane's loop.")
    speed: float | None = Field(
        None, description="Mean speed now, km/h; null without vehicles or without a usual speed."
    )
    usual: float | None = Field(None, description="Usual speed of the same lanes in free traffic, km/h.")
    pace: Literal["free", "slower", "slow", "standing", "unknown"] = Field(
        description="Speed against the usual one: from 90 %, 75 %, 50 %, below. Unknown: too few vehicles to say."
    )


class TrafficJam(Model):
    event_id: int
    lon: float
    lat: float
    start: dt.datetime
    road: str | None = None
    text_en: str | None = None
    text_sl: str | None = None


class MapTraffic(Model):
    counters: list[TrafficCounter]
    jams: list[TrafficJam] = Field(description="Jams reported by the road operators and still open.")
    time: dt.datetime | None = Field(None, description="The newest count in it.")
    attribution: list[Credit] = []
