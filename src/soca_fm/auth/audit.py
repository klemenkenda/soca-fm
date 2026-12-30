"""The record of who did what (plan 17 E). Rows are only ever added.

    audit.write(conn, access, "token.create", object="token:12", detail={"scopes": ["read"]}, ip=ip)

``detail`` holds identifiers and settings, never request bodies, secrets or personal data beyond
what the action itself names.
"""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING, Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import secret
from .errors import Forbidden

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


def recent(
    conn: Conn,
    by: Access,
    *,
    limit: int = 200,
    before: dt.datetime | None = None,
    action: str | None = None,
    user_id: int | None = None,
) -> list[dict[str, Any]]:
    """The newest rows first, for an admin. ``action``: this action or, with a dot at the end, all
    that begin so (``login.``). ``before``: rows older than this, for the next page."""
    if not by.has_role("admin"):
        raise Forbidden("Only an admin reads the audit log.")
    where: list[str] = ["TRUE"]
    params: dict[str, Any] = {"limit": limit}
    if before is not None:
        where.append("a.at < %(before)s")
        params["before"] = before
    if action:
        where.append("starts_with(a.action, %(action)s)" if action.endswith(".") else "a.action = %(action)s")
        params["action"] = action
    if user_id is not None:
        where.append("a.user_id = %(user_id)s")
        params["user_id"] = user_id
    query = (
        "SELECT a.at, a.user_id, u.login, a.action, a.object, a.detail, host(a.ip) AS ip "
        "FROM audit_log a LEFT JOIN app_user u ON u.user_id = a.user_id "
        f"WHERE {' AND '.join(where)} ORDER BY a.at DESC LIMIT %(limit)s"
    )
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


# what a week of the log is read for: actions that should be rare
WATCHED = ("login.refused", "second_factor.refused", "password.refused", "token.new_ip")
CHANGES = (
    "user.create",
    "user.update",
    "grant.give",
    "grant.take",
    "group.create",
    "group.delete",
    "group.add",
    "group.remove",
    "org.set",
    "org.remove",
    "password.set",
    "second_factor.reset",
    "second_factor.off",
    "token.create",
)


def digest(conn: Conn, by: Access, days: int = 7) -> dict[str, Any]:
    """What was unusual in the last ``days`` days (plan 17 step 29): refusals by address and by
    account, tokens used from new addresses, and every change of accounts, grants and tokens.
    For an admin; plan 11 sends it to the team as a system alert once there is a channel."""
    if not by.has_role("admin"):
        raise Forbidden("Only an admin reads the audit log.")
    since = "a.at > now() - make_interval(days => %(days)s)"
    with conn.cursor(row_factory=dict_row) as cur:
        counts = cur.execute(
            f"SELECT a.action, count(*) AS n FROM audit_log a WHERE {since} GROUP BY 1 ORDER BY 1", {"days": days}
        ).fetchall()
        refused = cur.execute(
            f"SELECT a.action, host(a.ip) AS ip, u.login, count(*) AS n, max(a.at) AS last "
            f"FROM audit_log a LEFT JOIN app_user u ON u.user_id = a.user_id "
            f"WHERE {since} AND a.action = ANY(%(watched)s) GROUP BY 1, 2, 3 ORDER BY n DESC, last DESC LIMIT 20",
            {"days": days, "watched": list(WATCHED)},
        ).fetchall()
        changes = cur.execute(
            f"SELECT a.at, u.login, a.action, a.object, a.detail FROM audit_log a "
            f"LEFT JOIN app_user u ON u.user_id = a.user_id "
            f"WHERE {since} AND a.action = ANY(%(changes)s) ORDER BY a.at DESC LIMIT 200",
            {"days": days, "changes": list(CHANGES)},
        ).fetchall()
    return {"days": days, "counts": {r["action"]: r["n"] for r in counts}, "refused": refused, "changes": changes}
