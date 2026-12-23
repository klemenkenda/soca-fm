"""Accounts, their identities and their grants. Only an admin (or the system) changes them.

An account is made by an admin for a named person of a named institution; nobody registers
themselves (D-033). Every change is written to the audit log in the same transaction.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm import admins_only

from . import audit
from .access import CLASSES, ROLES, Access
from .errors import Forbidden

Conn = psycopg.Connection[Any]

_COLUMNS = "user_id, login, name, email, org, role, data_class, enabled, created_at, last_login"
_HAS = (  # for a query over ``app_user u``
    "u.password_hash IS NOT NULL AS has_password, u.totp_confirmed IS NOT NULL AS has_second_factor, "
    "(SELECT coalesce(jsonb_agg(jsonb_build_object('group_id', g.group_id, 'name', g.name) ORDER BY g.name), '[]') "
    " FROM user_group_member m JOIN user_group g USING (group_id) WHERE m.user_id = u.user_id) AS groups "
)
_CHANGEABLE = ("name", "email", "org", "role", "data_class", "enabled")


def _admin(by: Access) -> None:
    if not by.has_role("admin"):
        raise Forbidden("Only an admin may change accounts.")


def _check(role: str | None, data_class: str | None) -> None:
    if role is not None and role not in ROLES:
        raise ValueError(f"not a role: {role!r}")
    if data_class is not None and data_class not in CLASSES:
        raise ValueError(f"not a data class: {data_class!r}")


def create(
    conn: Conn,
    by: Access,
    login: str,
    name: str,
    org: str,
    role: str = "viewer",
    email: str | None = None,
    data_class: str = "public",
) -> int:
    """A new account without any way to log in yet: that comes with an invitation. Returns its id."""
    _admin(by)
    _check(role, data_class)
    login = login.strip()
    if not login or not name.strip() or not org.strip():
        raise ValueError("an account needs a login, the person's name and the institution")
    row = conn.execute(
        "INSERT INTO app_user (login, name, email, org, role, data_class, created_by) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING user_id",
        [login, name.strip(), email, org.strip(), role, data_class, by.user_id],
    ).fetchone()
    assert row is not None
    audit.write(conn, by, "user.create", f"user:{row[0]}", {"login": login, "role": role, "org": org.strip()})
    return int(row[0])


def get(conn: Conn, user_id: int) -> dict[str, Any] | None:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(f"SELECT {_COLUMNS} FROM app_user WHERE user_id = %s", [user_id]).fetchone()


def by_login(conn: Conn, login: str) -> dict[str, Any] | None:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(f"SELECT {_COLUMNS} FROM app_user WHERE login = %s", [login]).fetchone()


def list_all(conn: Conn, by: Access) -> list[dict[str, Any]]:
    """Every account with its identities' providers, for the admin page and the six-monthly review."""
    _admin(by)
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            f"SELECT {_COLUMNS}, "
            "  (SELECT coalesce(array_agg(i.provider ORDER BY i.provider), '{}') FROM user_identity i "
            "    WHERE i.user_id = u.user_id) AS providers, "
            f"{_HAS} FROM app_user u ORDER BY login"
        ).fetchall()


def own(conn: Conn, access: Access) -> dict[str, Any]:
    """The caller's own account, for the account page."""
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            f"SELECT {_COLUMNS}, "
            "  (SELECT coalesce(array_agg(i.provider ORDER BY i.provider), '{}') FROM user_identity i "
            "    WHERE i.user_id = u.user_id) AS providers, "
            f"{_HAS} FROM app_user u WHERE user_id = %s",
            [access.user_id],
        ).fetchone()
    if row is None:
        raise LookupError("no account")
    return row


def stale(conn: Conn, by: Access, days: int = 90) -> list[dict[str, Any]]:
    """Enabled accounts nobody logged into for ``days`` days, or ever: for the six-monthly review."""
    _admin(by)
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            f"SELECT {_COLUMNS} FROM app_user WHERE enabled "
            "AND coalesce(last_login, created_at) < now() - make_interval(days => %s) ORDER BY login",
            [days],
        ).fetchall()


def update(conn: Conn, by: Access, user_id: int, **changes: Any) -> None:
    """Change name, email, org, role, data_class or enabled. Disabling ends sessions and tokens stop working.

    The last enabled admin can be neither disabled nor given another role.
    """
    _admin(by)
    unknown = set(changes) - set(_CHANGEABLE)
    if unknown:
        raise ValueError(f"cannot change: {sorted(unknown)}")
    _check(changes.get("role"), changes.get("data_class"))
    if not changes:
        return
    row = conn.execute("SELECT role, enabled FROM app_user WHERE user_id = %s FOR UPDATE", [user_id]).fetchone()
    if row is None:
        raise LookupError(f"no account {user_id}")
    loses_admin = (
        row[0] == "admin"
        and row[1]
        and (changes.get("role", "admin") != "admin" or changes.get("enabled", True) is False)
    )
    if loses_admin:
        others = conn.execute(
            "SELECT count(*) FROM app_user WHERE role = 'admin' AND enabled AND user_id <> %s", [user_id]
        ).fetchone()
        if not others or others[0] == 0:
            raise Forbidden("This is the last admin.")
    names = [c for c in _CHANGEABLE if c in changes]
    assignments = ", ".join(f"{c} = %s" for c in names)  # column names from _CHANGEABLE, values as parameters
    conn.execute(f"UPDATE app_user SET {assignments} WHERE user_id = %s", [*(changes[c] for c in names), user_id])
    if changes.get("enabled") is False:
        conn.execute("DELETE FROM user_session WHERE user_id = %s", [user_id])
        conn.execute("DELETE FROM invitation WHERE user_id = %s AND used_at IS NULL", [user_id])
    audit.write(conn, by, "user.update", f"user:{user_id}", {c: changes[c] for c in names if c != "email"})


def identities(conn: Conn, user_id: int) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT identity_id, provider, login_hint, linked_at, last_login FROM user_identity "
            "WHERE user_id = %s ORDER BY linked_at",
            [user_id],
        ).fetchall()


def unlink(conn: Conn, by: Access, identity_id: int) -> None:
    """Take a way to log in from an account; its sessions end."""
    _admin(by)
    row = conn.execute(
        "DELETE FROM user_identity WHERE identity_id = %s RETURNING user_id, provider", [identity_id]
    ).fetchone()
    if row is None:
        raise LookupError(f"no identity {identity_id}")
    audit.write(conn, by, "identity.unlink", f"user:{row[0]}", {"provider": row[1]})


# ---------------------------------------------------------------------- grants of sources
def _source_id(conn: Conn, source: str) -> int:
    row = conn.execute("SELECT source_id FROM source WHERE name = %s", [source]).fetchone()
    if row is None:
        raise LookupError(f"no source {source!r}")
    return int(row[0])


def _holder(user_id: int | None, org: str | None, group_id: int | None) -> tuple[str, int | str]:
    """The column and the value of the one person, institution or group a grant is for."""
    given = [(c, v) for c, v in (("user_id", user_id), ("org", org), ("group_id", group_id)) if v is not None]
    if len(given) != 1:
        raise ValueError("a grant is for one person, one institution or one group")
    return given[0]


def _named(column: str, value: int | str) -> str:
    return f"{column.removesuffix('_id')}:{value}"  # user:12, org:URSZR, group:3


def grant(
    conn: Conn,
    by: Access,
    source: str,
    user_id: int | None = None,
    org: str | None = None,
    access_class: str = "restricted",
    group_id: int | None = None,
) -> None:
    """Let one person, every account of an institution or every member of a group see a source's data
    up to ``access_class``."""
    _admin(by)
    column, value = _holder(user_id, org, group_id)
    if access_class not in ("restricted", "internal"):
        raise ValueError(f"a grant is for restricted or internal data, not {access_class!r}")
    if source in admins_only.NAMES:
        raise ValueError(f"{source} is for admins only: no grant opens it")
    sid = _source_id(conn, source)
    if group_id is not None and not conn.execute("SELECT 1 FROM user_group WHERE group_id = %s", [value]).fetchone():
        raise LookupError(f"no group {group_id}")
    conn.execute(  # ``column`` is one of the three of _holder
        f"INSERT INTO source_grant ({column}, source_id, access_class, granted_by) VALUES (%s, %s, %s, %s) "
        f"ON CONFLICT ({column}, source_id) WHERE {column} IS NOT NULL "
        "DO UPDATE SET access_class = EXCLUDED.access_class, granted_by = EXCLUDED.granted_by, granted_at = now()",
        [value, sid, access_class, by.user_id],
    )
    audit.write(conn, by, "grant.give", _named(column, value), {"source": source, "class": access_class})


def revoke(
    conn: Conn,
    by: Access,
    source: str,
    user_id: int | None = None,
    org: str | None = None,
    group_id: int | None = None,
) -> bool:
    _admin(by)
    column, value = _holder(user_id, org, group_id)
    sid = _source_id(conn, source)
    n = conn.execute(f"DELETE FROM source_grant WHERE {column} = %s AND source_id = %s", [value, sid]).rowcount
    if n:
        audit.write(conn, by, "grant.take", _named(column, value), {"source": source})
    return bool(n)


def grants(conn: Conn, by: Access) -> list[dict[str, Any]]:
    _admin(by)
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT g.grant_id, g.org, g.user_id, u.login, g.group_id, v.name AS group_name, s.name AS source, g.access_class, g.granted_at "
            "FROM source_grant g JOIN source s USING (source_id) LEFT JOIN app_user u ON u.user_id = g.user_id "
            "LEFT JOIN user_group v ON v.group_id = g.group_id ORDER BY s.name, g.org, u.login, v.name"
        ).fetchall()
