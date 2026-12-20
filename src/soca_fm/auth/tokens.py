"""API tokens for scripts and other systems.

A token is ``soca_`` and 32 random bytes, shown once; the database holds its SHA-256. It has scopes,
an end, can be revoked, and never gives more than its owner may do at the moment it is used.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg
from psycopg.rows import dict_row

from . import audit, secret
from .access import SCOPES, Access, role_scopes
from .errors import AuthError, Forbidden

Conn = psycopg.Connection[Any]

DEFAULT_DAYS = 90
MAX_DAYS = 366
TOUCH = dt.timedelta(minutes=1)


def create(
    conn: Conn, by: Access, label: str, scopes: list[str] | None = None, days: int = DEFAULT_DAYS
) -> tuple[str, int]:
    """A token for the caller's own account: (the token, its number). Needs a session, not a token."""
    if by.user_id is None or by.via != "session":
        raise Forbidden("A token is made by a person who is logged in.")
    if by.pending_role is not None:
        raise Forbidden("Give the second factor first.")
    wanted = frozenset(scopes or ["read"])
    unknown = wanted - set(SCOPES)
    if unknown:
        raise ValueError(f"not a scope: {sorted(unknown)}")
    if not wanted <= role_scopes(by.role):
        raise Forbidden("Your role does not have these scopes.")
    if not 1 <= days <= MAX_DAYS:
        raise ValueError(f"a token lasts 1 to {MAX_DAYS} days")
    token = secret.new(secret.TOKEN_PREFIX)
    row = conn.execute(
        "INSERT INTO api_token (token_hash, user_id, label, scopes, expires_at) "
        "VALUES (%s, %s, %s, %s, now() + %s) RETURNING token_id",
        [secret.digest(token), by.user_id, label.strip()[:100], sorted(wanted), dt.timedelta(days=days)],
    ).fetchone()
    assert row is not None
    audit.write(conn, by, "token.create", f"token:{row[0]}", {"scopes": sorted(wanted), "days": days})
    return token, int(row[0])


def list_own(conn: Conn, by: Access) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT token_id, label, scopes, created_at, expires_at, last_used, revoked_at FROM api_token "
            "WHERE user_id = %s ORDER BY created_at DESC",
            [by.user_id],
        ).fetchall()


def revoke(conn: Conn, by: Access, token_id: int) -> bool:
    """Revoke one's own token; an admin may revoke anybody's."""
    row = conn.execute(
        "UPDATE api_token SET revoked_at = now() WHERE token_id = %s AND revoked_at IS NULL "
        "AND (user_id = %s OR %s) RETURNING token_id",
        [token_id, by.user_id, by.has_role("admin")],
    ).fetchone()
    if row:
        audit.write(conn, by, "token.revoke", f"token:{token_id}")
    return row is not None


def revoke_all(conn: Conn, by: Access) -> int:
    """Every token of everybody (the incident procedure)."""
    if not by.has_role("admin"):
        raise Forbidden("Only an admin may revoke all tokens.")
    n = conn.execute("UPDATE api_token SET revoked_at = now() WHERE revoked_at IS NULL").rowcount
    audit.write(conn, by, "token.revoke_all", detail={"n": n})
    return n


def owner_of(conn: Conn, token: str, ip: str | None = None) -> tuple[int, frozenset[str]]:
    """(account, scopes) of a token that is good now; notes its use. Raises AuthError otherwise."""
    if not token.startswith(secret.TOKEN_PREFIX):
        raise AuthError("Not a valid token.")
    token_hash = secret.digest(token)
    ip = secret.address(ip)
    row = conn.execute(
        "SELECT t.user_id, t.scopes, t.token_id, t.last_ip::text, t.last_used IS NULL OR t.last_used < now() - %s "
        "FROM api_token t JOIN app_user u USING (user_id) "
        "WHERE t.token_hash = %s AND t.revoked_at IS NULL AND u.enabled "
        "  AND (t.expires_at IS NULL OR t.expires_at > now())",
        [TOUCH, token_hash],
    ).fetchone()
    if row is None:
        raise AuthError("Not a valid token.")
    user_id, scopes, token_id, last_ip, stale = row
    new_ip = ip is not None and last_ip is not None and last_ip.split("/")[0] != ip
    if stale or new_ip or (ip is not None and last_ip is None):
        conn.execute(
            "UPDATE api_token SET last_used = now(), last_ip = coalesce(%s, last_ip) WHERE token_hash = %s",
            [ip, token_hash],
        )
    if new_ip:
        audit.write(conn, int(user_id), "token.new_ip", f"token:{token_id}", ip=ip)
    return int(user_id), frozenset(scopes)
