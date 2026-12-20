"""The record of who did what (plan 17 E). Rows are only ever added.

    audit.write(conn, access, "token.create", object="token:12", detail={"scopes": ["read"]}, ip=ip)

``detail`` holds identifiers and settings, never request bodies, secrets or personal data beyond
what the action itself names.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import psycopg
from psycopg.types.json import Jsonb

from . import secret

if TYPE_CHECKING:
    from .access import Access

Conn = psycopg.Connection[Any]


def write(
    conn: Conn,
    who: Access | int | None,
    action: str,
    object: str | None = None,
    detail: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    """One row. ``who``: an Access, a user id, or None for nobody (a refused login, the command line)."""
    user_id = who if isinstance(who, int) or who is None else who.user_id
    conn.execute(
        "INSERT INTO audit_log (user_id, action, object, detail, ip) VALUES (%s, %s, %s, %s, %s)",
        [user_id, action, object, Jsonb(detail) if detail is not None else None, secret.address(ip)],
    )
