"""The helper on the pages (D-205)."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import Field

from .common import Model


class ChatReady(Model):
    ready: bool
    why: Literal["off", "no_key", "day", "month", "person"] | None = Field(
        None, description="Why no question is taken: a limit for all (day, month), or for this person."
    )
    left_today: int = Field(description="Questions this person has left today.")
    opens_at: dt.datetime | None = None
    model: str | None = Field(None, description="The language model that answers, by the setting of the server.")
    model_name: str | None = Field(None, description="The same as people write it.")
    provider: str | None = Field(None, description="Through whom it is asked.")


class ChatLink(Model):
    path: str = Field(description="A page of this site.", examples=["/entities/12"])
    title: str
    note: str | None = None


class ChatLinks(Model):
    type: Literal["links"]
    items: list[ChatLink]


class ChatLine(Model):
    series_id: int | None = None
    name: str
    unit: str | None = Field(None, description="As the registry writes it.")
    points: list[tuple[str, float | None]] = Field(description="Time (or name of a bar) and value; null is a gap.")
    few_values: list[str] = Field(default_factory=list, description="Bars with too few values to be ranked.")


class ChatChart(Model):
    type: Literal["chart"]
    kind: Literal["line", "bars"]
    series: list[ChatLine]
    category: Literal["hour", "weekday", "month", "year", "each_month", "range"] | None = Field(
        None, description="Of bars: what they stand for; the first of a point is its name."
    )
    from_: str | None = Field(None, alias="from")
    to: str | None = None


class ChatColumn(Model):
    title: str = Field(description="In the language of the page.")
    unit: str | None = None


class ChatTable(Model):
    type: Literal["table"]
    columns: list[ChatColumn]
    rows: list[list[str | float | None]]
    more: int = Field(description="Rows left out.")


class ChatOrigin(Model):
    source: str | None = Field(None, description="Its name in the catalogue.")
    title: str
    publisher: str | None = None
    licence: str | None = None
    licence_url: str | None = None
    quantity: str | None = None
    unit: str | None = None
    from_: str | None = Field(None, alias="from")
    to: str | None = None
    n: int = Field(description="Values used.")
    missing: float | None = Field(None, description="Share of the expected values; null: not known.")


class ChatMethod(Model):
    type: Literal["method"]
    items: list[ChatOrigin]
    how: str = Field(examples=["latest", "summary", "mean_by_month", "total_by_year", "correlation_hours", "events"])
    notes: list[Literal["no_cause"]] = Field(
        default_factory=list, description="no_cause: a correlation shows no cause."
    )


ChatBlock = Annotated[ChatLinks | ChatChart | ChatTable | ChatMethod, Field(discriminator="type")]


class ChatTurn(Model):
    id: int
    question: str
    lang: Literal["en", "sl"]
    state: Literal["queued", "working", "done", "failed"]
    step: Literal["find", "read", "compute", "write"] | None = None
    error: str | None = Field(None, examples=["timeout", "day", "bad_answer", "provider", "withheld"])
    outcome: Literal["answer", "refused", "nothing"] | None = None
    written_by: Literal["model", "server"] | None = None
    why: Literal["hidden", "numbers", "hazard", "only_reads", "off_topic"] | None = Field(
        None,
        description="Why our server wrote the words, or why the question was refused; `hidden` with words of the model: our "
        "server put values in that the model did not see.",
    )
    text: str | None = Field(None, description="Plain text in the language of the question.")
    blocks: list[ChatBlock]
    suggestions: list[str]
    asked_at: dt.datetime
    made_at: dt.datetime | None = None


class ChatTurns(Model):
    items: list[ChatTurn]


class ChatQuestion(Model):
    question: str = Field(min_length=2, max_length=500, description="No personal data: a language model reads it.")
    lang: Literal["en", "sl"] = Field(description="Of the page.")
    page: str | None = Field(None, max_length=200, pattern=r"^/[A-Za-z0-9_/-]*$", description="Path of the page.")
    after: int | None = Field(None, ge=1, description="The question this one goes on from; null begins anew.")


class ChatDeleted(Model):
    deleted: int = Field(description="Questions with their answers.")


class ChatSent(Model):
    text: str | None = Field(None, description="Exactly what left the server for this question; null: nothing did.")
