"""One-time links that let an invited person bind a Google or GitHub account to their account here, or
choose a password for it.

The link carries 32 random bytes; the database holds their SHA-256. It works once, for seven days,
and only for the account it was made for. It is shown once, to the admin who made it.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg

from . import audit, secret
from .access import Access
from .errors import Forbidden

Conn = psycopg.Connection[Any]

VALID = dt.timedelta(days=7)


def create(conn: Conn, by: Access, user_id: int, valid: dt.timedelta = VALID) -> str:
    """A fresh invitation for an enabled account; earlier unused ones of that account stop working."""
    if not by.has_role("admin"):
        raise Forbidden("Only an admin may invite.")
    row = conn.execute("SELECT enabled FROM app_user WHERE user_id = %s", [user_id]).fetchone()
    if row is None or not row[0]:
        raise LookupError(f"no enabled account {user_id}")
    conn.execute("DELETE FROM invitation WHERE user_id = %s AND used_at IS NULL", [user_id])
    token = secret.new()
    conn.execute(
        "INSERT INTO invitation (token_hash, user_id, created_by, expires_at) VALUES (%s, %s, %s, now() + %s)",
        [secret.digest(token), user_id, by.user_id, valid],
    )
    audit.write(conn, by, "invitation.create", f"user:{user_id}")
    return token


def usable(conn: Conn, token_hash: str) -> int | None:
    """The account an invitation is for, if it can still be used."""
    row = conn.execute(
        "SELECT i.user_id FROM invitation i JOIN app_user u USING (user_id) "
        "WHERE i.token_hash = %s AND i.used_at IS NULL AND i.expires_at > now() AND u.enabled",
        [token_hash],
    ).fetchone()
    return int(row[0]) if row else None


def spend(conn: Conn, token_hash: str) -> int | None:
    """Use an invitation up. Returns its account, or None when it was spent, expired or never existed.

    One statement, so that of two logins with the same link only one gets through.
    """
    row = conn.execute(
        "UPDATE invitation i SET used_at = now() FROM app_user u "
        "WHERE u.user_id = i.user_id AND u.enabled AND i.token_hash = %s "
        "  AND i.used_at IS NULL AND i.expires_at > now() RETURNING i.user_id",
        [token_hash],
    ).fetchone()
    return int(row[0]) if row else None
