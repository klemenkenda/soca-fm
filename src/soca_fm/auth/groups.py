"""Groups of people that are granted sources together. A role stays with the person: a group says
what its members may see, not what they may do. Only an admin (or the system) changes them."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from . import audit
from .access import Access
from .errors import Forbidden

Conn = psycopg.Connection[Any]


def _admin(by: Access) -> None:
    if not by.has_role("admin"):
        raise Forbidden("Only an admin may change groups.")


def list_all(conn: Conn, by: Access) -> list[dict[str, Any]]:
    """Every group with its members and the sources they may see through it."""
    _admin(by)
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT g.group_id, g.name, g.description, g.created_at, "
            "  (SELECT coalesce(jsonb_agg(jsonb_build_object('user_id', u.user_id, 'login', u.login, 'name', u.name) "
            "     ORDER BY u.login), '[]') FROM user_group_member m JOIN app_user u USING (user_id) "
            "     WHERE m.group_id = g.group_id) AS members, "
            "  (SELECT coalesce(jsonb_agg(jsonb_build_object('source', s.name, 'access_class', x.access_class) "
            "     ORDER BY s.name), '[]') FROM source_grant x JOIN source s USING (source_id) "
            "     WHERE x.group_id = g.group_id) AS sources "
            "FROM user_group g ORDER BY g.name"
        ).fetchall()


def create(conn: Conn, by: Access, name: str, description: str | None = None) -> int:
    _admin(by)
    if not name.strip():
        raise ValueError("a group needs a name")
    row = conn.execute(
        "INSERT INTO user_group (name, description, created_by) VALUES (%s, %s, %s) RETURNING group_id",
        [name.strip(), (description or "").strip() or None, by.user_id],
    ).fetchone()
    assert row is not None
    audit.write(conn, by, "group.create", f"group:{row[0]}", {"name": name.strip()})
    return int(row[0])


def update(conn: Conn, by: Access, group_id: int, name: str, description: str | None = None) -> None:
    _admin(by)
    if not name.strip():
        raise ValueError("a group needs a name")
    done = conn.execute(
        "UPDATE user_group SET name = %s, description = %s WHERE group_id = %s",
        [name.strip(), (description or "").strip() or None, group_id],
    )
    if done.rowcount == 0:
        raise LookupError(f"no group {group_id}")
    audit.write(conn, by, "group.update", f"group:{group_id}", {"name": name.strip()})


def delete(conn: Conn, by: Access, group_id: int) -> None:
    """The group, its memberships and its grants go; the people stay."""
    _admin(by)
    row = conn.execute("DELETE FROM user_group WHERE group_id = %s RETURNING name", [group_id]).fetchone()
    if row is None:
        raise LookupError(f"no group {group_id}")
    audit.write(conn, by, "group.delete", f"group:{group_id}", {"name": row[0]})


def add(conn: Conn, by: Access, group_id: int, user_id: int) -> None:
    """Put a person into a group; harmless when they are in it already."""
    _admin(by)
    found = conn.execute(
        "SELECT (SELECT count(*) FROM user_group WHERE group_id = %s) + (SELECT count(*) FROM app_user WHERE user_id = %s)",
        [group_id, user_id],
    ).fetchone()
    if not found or found[0] != 2:
        raise LookupError("no such group or account")
    done = conn.execute(
        "INSERT INTO user_group_member (group_id, user_id, added_by) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        [group_id, user_id, by.user_id],
    )
    if done.rowcount:
        audit.write(conn, by, "group.add", f"user:{user_id}", {"group": group_id})


def remove(conn: Conn, by: Access, group_id: int, user_id: int) -> None:
    _admin(by)
    done = conn.execute("DELETE FROM user_group_member WHERE group_id = %s AND user_id = %s", [group_id, user_id])
    if done.rowcount == 0:
        raise LookupError("not a member")
    audit.write(conn, by, "group.remove", f"user:{user_id}", {"group": group_id})
