"""What every group of endpoints shares."""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


def inlined(model: type[BaseModel]) -> dict[str, Any]:
    """The JSON Schema of a model with every `$ref` replaced by what it refers to.

    For a schema written into the OpenAPI document by hand (a second media type of an answer): there
    a `$ref` to `#/$defs/...` points at nothing, and generators of clients refuse the document."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                return resolve(defs[ref.removeprefix("#/$defs/")])
            return {key: resolve(value) for key, value in node.items()}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    resolved: dict[str, Any] = resolve(schema)
    return resolved


class Problem(BaseModel):
    """A failure, as RFC 9457 problem JSON (`application/problem+json`)."""

    model_config = ConfigDict(extra="allow")

    type: str = Field("about:blank", examples=["about:blank"])
    title: str = Field(examples=["Not Found"])
    status: int = Field(examples=[404])
    detail: str | None = Field(None, examples=["No such series."])
    instance: str | None = Field(None, examples=["/api/v1/series/0"])


class Credit(Model):
    """A source to name wherever the data of an answer is shown."""

    source: str = Field(examples=["arso_live"])
    title: str = Field(examples=["ARSO live measurements"])
    attribution: str | None = Field(None, examples=["Slovenian Environment Agency (ARSO)"])
    licence: str | None = Field(None, examples=["CC BY 4.0"])
    licence_url: str | None = None


class Mark(Model):
    """A level that the owner of a gauge marks there. ARSO's high-water levels are not among them."""

    name: str = Field(description="As the owner calls it.")
    value: float = Field(description="In the unit of the series.")


class Health(Model):
    status: str = Field(examples=["ok"])


class Ready(Model):
    status: str = Field(description="`ok`, or `unavailable` with status 503.", examples=["ok"])
    database: bool = Field(description="The database answered.")
    schema_revision: str | None = Field(None, description="Revision of the database schema.", examples=["0008"])
    last_loaded: dt.datetime | None = Field(None, description="When the loader last finished a file.")
    loader_lag_s: float | None = Field(None, description="Seconds since then.")
    supervisor_age_s: float | None = Field(
        None,
        description="Seconds since the scheduler of this machine last gave a sign of life; null: never, or it "
        "cannot be told. Given also when the database does not answer.",
    )
    feeds_age_s: dict[str, dict[str, float | None]] = Field(
        default_factory=dict,
        description="Seconds since this machine last stored values of a live feed, by service and feed; null: never. "
        "Only the services the second machine stands by for: it collects what is too old here.",
    )
    feeds_paused: list[str] = Field(
        default_factory=list,
        description="Of these services those that nobody shall collect at the moment.",
    )


State = Literal["ok", "warning", "critical", "off", "unknown"]


class StatusPart(Model):
    """One thing that can fail: a job of the scheduler, a check of the machine, work of the database."""

    id: str = Field(examples=["loader"])
    state: State
    reason: str | None = Field(None, description="What kind of problem.", examples=["late", "stale", "crash", "worse"])
    since: dt.datetime | None = Field(None, description="Since when there is a problem.")
    last: dt.datetime | None = Field(None, description="When it last did its work.")
    every_s: float | None = Field(None, description="How often it is meant to.")
    detail: str | None = Field(None, description="The scheduler's own words; operators only.")


class StatusComponent(Model):
    id: str = Field(examples=["averages"])
    state: State = Field(description="The worst of its parts.")
    stage: Literal["store", "compute", "serve"]
    count: int | None = Field(None, description="Downloads that run now; rules that are switched on.")
    parts: list[StatusPart]


class StatusFeed(StatusPart):
    title: str
    source: str
    only_now: bool = Field(description="The provider shows only current data: what is missed is lost.")


class StatusSource(Model):
    name: str
    title: str
    domain: str | None = None
    state: State = Field(description="`off`: an archive, nothing of it is expected now.")
    live: bool
    n_series: int
    n_obs: int
    first_ts: dt.datetime | None = None
    last_ts: dt.datetime | None = None


class Status(Model):
    time: dt.datetime
    components: list[StatusComponent]
    forecasts: list[StatusPart] = Field(description="The groups of forecasts, by `id` as in `/forecasts`.")
    feeds: list[StatusFeed]
    feeds_hidden: int = Field(description="Live feeds of sources the caller may not see.")
    sources: list[StatusSource]


#: the answers every endpoint may give beside its own
ERRORS: dict[int | str, dict[str, Any]] = {
    422: {"model": Problem, "description": "An argument cannot be used."},
    429: {"model": Problem, "description": "Too many requests; `Retry-After` says when to try again."},
    503: {"model": Problem, "description": "The database is not available."},
}
NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": Problem, "description": "No such thing, or not one the caller may see."}
}
