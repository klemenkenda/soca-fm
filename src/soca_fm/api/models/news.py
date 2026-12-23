"""News for people who are logged in (D-190)."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field

from .common import Model


class NewsItem(Model):
    news_id: int
    title: str
    text: str = Field(description="One or two sentences; text only.")
    link: str = Field(description="An address within the site.", examples=["/dashboards/rivers"])
    kind: Literal["dashboard", "source", "fix", "feature"] = Field(description="What the message is about.")
    sent_at: dt.datetime
    unread: bool


class News(Model):
    unread: int = Field(description="How many the caller has not read; only of those they may see.")
    items: list[NewsItem] = Field(description="The newest 30, newest first.")


class NewsSeen(Model):
    news_id: int = Field(
        ge=1, le=2_147_483_647, description="Read up to this message. Never goes back, nor beyond the newest."
    )
