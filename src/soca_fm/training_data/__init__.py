"""Which series are good enough to train a forecasting model with, and what goes beside them (D-207)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import psycopg

from soca_fm.store.queries.access import Access

Conn = psycopg.Connection[Any]


@dataclass(frozen=True)
class Choice:
    """What the reader chose; None: not chosen. The least lengths are in years."""

    split: str | None = None
    min_h: float | None = None
    min_d: float | None = None
    domain: str | None = None
    quantity: str | None = None
    step: int | None = None
    licence: str | None = None
    state: str | None = None
    reason: str | None = None
    q: str | None = None
    inside: bool = False  # files only: also the series that may not be passed on


def proposal(conn: Conn, access: Access, choice: Choice) -> tuple[dict[str, Any], set[int]]:
    raise NotImplementedError


def series(
    conn: Conn, access: Access, choice: Choice, lang: str, *, sort: str, cursor: str | None, limit: int
) -> tuple[dict[str, Any], set[int]]:
    raise NotImplementedError


def context(
    conn: Conn, access: Access, choice: Choice, lang: str, *, cursor: str | None, limit: int
) -> tuple[dict[str, Any], set[int]]:
    raise NotImplementedError


def as_csv(conn: Conn, access: Access, choice: Choice, lang: str) -> str:
    raise NotImplementedError


def as_card(conn: Conn, access: Access, choice: Choice, lang: str) -> str:
    raise NotImplementedError
