"""What every group of endpoints shares."""

from __future__ import annotations

import datetime as dt
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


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


class Health(Model):
    status: str = Field(examples=["ok"])


class Ready(Model):
    status: str = Field(description="`ok`, or `unavailable` with status 503.", examples=["ok"])
    database: bool = Field(description="The database answered.")
    schema_revision: str | None = Field(None, description="Revision of the database schema.", examples=["0008"])
    last_loaded: dt.datetime | None = Field(None, description="When the loader last finished a file.")
    loader_lag_s: float | None = Field(None, description="Seconds since then.")


#: the answers every endpoint may give beside its own
ERRORS: dict[int | str, dict[str, Any]] = {
    422: {"model": Problem, "description": "An argument cannot be used."},
    429: {"model": Problem, "description": "Too many requests; `Retry-After` says when to try again."},
    503: {"model": Problem, "description": "The database is not available."},
}
NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": Problem, "description": "No such thing, or not one the caller may see."}
}
