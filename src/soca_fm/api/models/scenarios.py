"""Scenarios, their runs and results (plan 14, docs/SCENARIOS.md)."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, ClassVar, Literal

from pydantic import AwareDatetime, Field, model_validator

from soca_fm.scenarios.closure import RoadClosureSpec
from soca_fm.scenarios.exposure import ExposureSpec

from .common import Credit, Model

Spec = ExposureSpec | RoadClosureSpec  # no field is in both
SPECS = {"exposure": ExposureSpec, "road_closure": RoadClosureSpec}
Claim = Literal["count", "computed", "could", "statistical"]
RunStatus = Literal["queued", "running", "done", "failed", "cancelled"]


class ScenarioIndicator(Model):
    code: str = Field(examples=["people_in_area"])
    name: str
    unit: str = Field(examples=["persons"])
    claim: Claim = Field(
        description="What stands behind the number: `count` things of a register inside a shape, `computed` worked out "
        "on a network, `could` follows over stated links, `statistical` the answer of a fitted model."
    )
    additive: bool = Field(description="Whether its rows may be added up.")


class ScenarioKind(Model):
    code: str = Field(examples=["exposure"])
    version: str
    name: str
    claim: Claim
    experimental: bool = Field(description="Not yet checked against a past event; to be said wherever it is shown.")
    indicators: list[ScenarioIndicator]
    spec_schema: dict[str, Any] = Field(description="JSON Schema of `spec`.")


class ScenarioKinds(Model):
    items: list[ScenarioKind]


class ScenarioNew(Model):
    type: Literal["exposure", "road_closure"]
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(None, max_length=2000)
    spec: Spec = Field(description="The assumptions, after the `spec_schema` of the type.")

    @model_validator(mode="after")
    def _fits(self) -> ScenarioNew:
        if not isinstance(self.spec, SPECS[self.type]):
            raise ValueError(f"these are not the assumptions of the type {self.type}")
        return self


class ScenarioRoad(Model):
    kind: Literal["section", "bridge", "tunnel"]
    section: str | None = Field(None, description="For `closed`: `{kind: section, section}`.", examples=["1028"])
    entity_id: int | None = Field(None, description="For `closed`: `{kind: entity, entity_id}`.")
    name: str | None = None
    road: str = Field(description="The class of the road.", examples=["regional road I"])
    km: float
    municipality: str | None = Field(None, description="The one it lies in; of a section the one it begins in.")


class ScenarioRoads(Model):
    items: list[ScenarioRoad]
    attribution: list[Credit] = []


class BreakEffect(Model):
    """Residents to the nearest ten; null: fewer than ten."""

    none: int | None = Field(description="Without a way on public roads in Slovenia.")
    longer: int | None = Field(description="With a way at least `limit_min` minutes longer.")
    at: dict[str, int | None] = Field(description="The same for other limits, in minutes.")
    minutes: int | None = Field(None, description="Half of those with a longer way have at least this much more.")


class BreakSettlement(Model):
    entity_id: int
    name: str
    people: int


class RoadBreak(Model):
    rank: int
    name: str = Field(description="The section of the road.")
    sections: list[str]
    class_: int = Field(alias="class")
    km: float = Field(description="Length of the closed place, from junction to junction.")
    people: int = Field(description="Residents to the nearest ten; the lists are ordered by it.")
    here: BreakEffect
    other: dict[str, BreakEffect] = Field(description="The same break in the other reading.")
    because: list[str] = Field(
        description="Sections in `winter_roads` that make the difference: any one of them open would take back at "
        "least half of what the winter adds."
    )
    settlements: list[BreakSettlement] = Field(description="Those with the most residents concerned.")
    perhaps: list[Literal["abroad", "forest_road"]] = Field(description="Where most of them might have a way.")
    facilities_apart: list[str] = Field(description="Facilities that the break itself takes off the network.")
    shaky: bool = Field(description="With all speeds a tenth higher less than half of the residents remain.")
    geometry: dict[str, Any] | None = Field(None, description="GeoJSON geometry.")


class WinterRoad(Model):
    section: str
    name: str
    chains: bool = Field(description="Open with snow chains on some days; counted as closed.")


class RoadBreaks(Model):
    ABOUT: ClassVar[tuple[str, ...]] = (
        "limit_min", "places", "places_left_out", "readings", "winter_roads", "winter_unmatched", "speeds_kmh",
        "registers",
    )  # fmt: skip

    computed_at: dt.datetime
    reading: Literal["summer", "winter"]
    facility: Literal["hospital", "fire_station"]
    none: list[RoadBreak] = Field(
        description="Breaks that leave residents without a way, the worst place of a section."
    )
    longer: list[RoadBreak] = Field(description="Breaks that make the way longer, the worst place of a section.")
    limit_min: float
    places: int = Field(description="How many places were closed, one at a time.")
    places_left_out: int = Field(description="Of roads with two carriageways, where the other one was not found.")
    readings: list[str] = Field(description="Without winter closures in the road events there is no winter reading.")
    winter_roads: list[WinterRoad]
    winter_unmatched: list[str] = Field(description="Winter closures that fit no state road, by the name of the event.")
    speeds_kmh: dict[str, float]
    registers: list[dict[str, Any]]
    no_way_before: int | None = Field(description="Residents without a known way already before any break.")
    attribution: list[Credit] = []


class ScenarioItem(Model):
    scenario_id: int
    type: str
    title: str
    description: str | None = None
    owner: str
    access_class: Literal["public", "restricted", "internal"]
    created_at: dt.datetime


class ScenarioListed(ScenarioItem):
    last_run_id: int | None = None
    last_run_status: RunStatus | None = None
    last_run_finished_at: dt.datetime | None = None


class ScenarioPage(Model):
    items: list[ScenarioListed]
    next: str | None = None
    may_create: bool = Field(description="Whether the caller may save and run scenarios.")


class ScenarioRunItem(Model):
    scenario_run_id: int
    scenario_id: int
    status: RunStatus
    base_time: dt.datetime = Field(description="The state of the world the run starts from.")
    started_at: dt.datetime | None = None
    finished_at: dt.datetime | None = None
    error: str | None = Field(None, description="Why it failed.")


class Scenario(ScenarioItem):
    spec: Spec
    runs: list[ScenarioRunItem] = Field(description="The newest 20, the newest first.")
    may_run: bool


class ScenarioRunNew(Model):
    base_time: Annotated[AwareDatetime, Field(ge=dt.datetime(2000, 1, 1, tzinfo=dt.UTC))] | None = Field(
        None, description="Not in the future; now when left out. The registers are always those of today."
    )


class ScenarioLimit(Model):
    code: str = Field(examples=["L-NOT-FORECAST"])
    en: str
    sl: str


class ScenarioTotal(Model):
    indicator: str
    unit: str
    claim: Claim
    value: float | None = Field(description="Null when it may not be told; then `below` is given.")
    below: int | None = Field(None, description="Show as 'fewer than' this number.")


class ScenarioMethod(Model):
    type: str
    version: str
    code_commit: str | None = None


class ScenarioExcluded(Model):
    code: str = Field(examples=["asset_without_position"])
    n: int
    type: str | None = Field(None, description="The type of entity.")


class ScenarioSummary(Model):
    """What a result may not be shown without."""

    assumptions: Spec
    base_time: dt.datetime
    method: ScenarioMethod
    claim: Claim
    experimental: bool
    inputs: dict[str, Any] = Field(description="What was read: the files behind the registers, the census year.")
    limits: list[ScenarioLimit] = Field(min_length=1, description="Always to be shown beside the result.")
    headline: list[ScenarioTotal] = Field(description="Totals for a row of tiles, in order.")
    excluded: list[ScenarioExcluded] = Field(description="What could not be placed and was left out.")


class ScenarioRun(ScenarioRunItem):
    type: str
    title: str
    summary: ScenarioSummary | None = Field(None, description="Given once the run is done.")


class ScenarioResultRow(Model):
    indicator: str
    unit: str
    claim: Claim
    entity_id: int | None = Field(None, description="The municipality, settlement or facility the row is about.")
    entity: str | None = Field(None, description="Its name.")
    ts: dt.datetime | None = None
    value: float | None = None
    below: int | None = Field(None, description="Given in place of a value that may not be told.")
    attrs: dict[str, Any] = Field(
        description="`use` of buildings, `class` of roads, `type` and `inside` of facilities; of a longer way the "
        "minutes and kilometres before and after."
    )


class ScenarioResults(Model):
    run: ScenarioRun
    items: list[ScenarioResultRow]
    attribution: list[Credit] = []


class ScenarioDifference(Model):
    indicator: str
    unit: str
    claim: Claim
    a: ScenarioTotal
    b: ScenarioTotal
    difference: float | None = Field(description="b less a; null when one of them may not be told.")


class ScenarioComparison(Model):
    a: ScenarioRun
    b: ScenarioRun
    items: list[ScenarioDifference]
