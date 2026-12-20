"""Sessions of people who logged in: an opaque random id in a cookie, the rest in the database.

A session ends after 12 hours without a request, after 7 days in any case, at logout, and when
its account is disabled. Each login makes a new id. The session does not know or care which
provider the person came through.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg

from . import secret

Conn = psycopg.Connection[Any]

IDLE = dt.timedelta(hours=12)
ABSOLUTE = dt.timedelta(days=7)
TOUCH = dt.timedelta(minutes=1)  # last_seen is written at most this often


def start(
    conn: Conn, user_id: int, identity_id: int | None, ip: str | None = None, user_agent: str | None = None
) -> str:
    """A new session; returns the id for the cookie. Also sweeps what has expired."""
    conn.execute("DELETE FROM user_session WHERE expires_at < now() OR last_seen < now() - %s", [IDLE])
    sid = secret.new()
    conn.execute(
        "INSERT INTO user_session (id_hash, user_id, identity_id, expires_at, ip, user_agent) "
        "VALUES (%s, %s, %s, now() + %s, %s, %s)",
        [secret.digest(sid), user_id, identity_id, ABSOLUTE, secret.address(ip), (user_agent or "")[:300] or None],
    )
    return sid


def user_of(conn: Conn, sid: str) -> tuple[int, str, bool] | None:
    """(account, hash of the id, whether a second factor was given in it) of a live session, and note
    that it was used; None when it is not live."""
    id_hash = secret.digest(sid)
    row = conn.execute(
        "SELECT s.user_id, s.last_seen < now() - %s, s.second_factor IS NOT NULL FROM user_session s JOIN app_user u USING (user_id) "
        "WHERE s.id_hash = %s AND s.expires_at > now() AND s.last_seen > now() - %s AND u.enabled",
        [TOUCH, id_hash, IDLE],
    ).fetchone()
    if row is None:
        return None
    if row[1]:
        conn.execute("UPDATE user_session SET last_seen = now() WHERE id_hash = %s", [id_hash])
    return int(row[0]), id_hash, bool(row[2])


def end(conn: Conn, id_hash: str) -> None:
    """Logout. ``id_hash`` is ``Access.session``."""
    conn.execute("DELETE FROM user_session WHERE id_hash = %s", [id_hash])


def end_all(conn: Conn, user_id: int | None = None) -> int:
    """End every session of one account, or of everybody (the incident procedure)."""
    if user_id is None:
        return conn.execute("DELETE FROM user_session").rowcount
    return conn.execute("DELETE FROM user_session WHERE user_id = %s", [user_id]).rowcount
