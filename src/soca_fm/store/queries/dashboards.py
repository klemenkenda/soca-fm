"""Dashboards (plan 15 part D): stored documents and their last versions.

A dashboard has a class like an entity: who may not see it learns nothing of it. What its widgets
show is fetched for each reader by itself; the document holds no values.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .access import Access

Conn = psycopg.Connection[Any]
Row = dict[str, Any]

KEPT = 20  # versions of a dashboard

_COLUMNS = "d.slug, d.title_en, d.title_sl, d.access_class, d.version, d.updated_at, d.spec->>'category' AS category"


class Changed(Exception):
    """Somebody saved in the meantime: the version edited is not the newest."""


def dashboards(conn: Conn, access: Access) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            f"SELECT {_COLUMNS}, d.spec FROM dashboard d WHERE {access.clause('d.access_class')} ORDER BY d.slug"
        ).fetchall()


def quantities(conn: Conn, access: Access, series: list[int]) -> dict[int, str]:
    """What each of ``series`` measures, of those that ``access`` may see."""
    rows = conn.execute(
        "SELECT s.series_id, q.code FROM series s JOIN quantity q USING (quantity_id) JOIN source so USING (source_id) "
        f"WHERE s.series_id = ANY(%s) AND {access.clause('s.access_class', 's.source_id', 's.entity_id')} "
        f"AND {access.clause('so.access_class')}",
        [series],
    ).fetchall()
    return {int(r[0]): str(r[1]) for r in rows}


def series_number(conn: Conn, access: Access, key: str) -> int | None:
    """The ``series_id`` of a key, for a definition file that names its series by key."""
    row = conn.execute(
        f"SELECT s.series_id FROM series s WHERE s.key = %s AND {access.clause('s.access_class')}", [key]
    ).fetchone()
    return int(row[0]) if row else None


def hidden_from(conn: Conn, access: Access, series: list[int]) -> list[int]:
    """Those of ``series`` that ``access`` may not see, by the class of the series or of its source, and those that
    do not exist. For a dashboard for everybody it is asked with the access of nobody in particular."""
    seen = conn.execute(
        "SELECT s.series_id FROM series s JOIN source so USING (source_id) WHERE s.series_id = ANY(%s) "
        f"AND {access.clause('s.access_class', 's.source_id', 's.entity_id')} AND {access.clause('so.access_class')}",
        [series],
    ).fetchall()
    return sorted(set(series) - {int(r[0]) for r in seen})


def dashboard(conn: Conn, access: Access, slug: str) -> Row | None:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            f"SELECT {_COLUMNS}, d.spec FROM dashboard d WHERE d.slug = %s AND {access.clause('d.access_class')}",
            [slug],
        ).fetchone()


def versions(conn: Conn, access: Access, slug: str) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT v.version, v.saved_at, v.saved_by, v.title_en, v.title_sl, v.spec "
            "FROM dashboard_version v JOIN dashboard d USING (dashboard_id) "
            f"WHERE d.slug = %s AND {access.clause('d.access_class')} ORDER BY v.version DESC",
            [slug],
        ).fetchall()


def save(
    conn: Conn,
    access: Access,
    slug: str,
    *,
    title_en: str,
    title_sl: str,
    access_class: str,
    spec: dict[str, Any],
    edited: int,
    who: str | None,
) -> int:
    """A new dashboard (``edited`` 0) or the next version of one the caller sees. Its number."""
    values = {"slug": slug, "en": title_en, "sl": title_sl, "cls": access_class, "spec": Jsonb(spec), "who": who}
    if edited == 0:
        row = conn.execute(
            "INSERT INTO dashboard (slug, title_en, title_sl, access_class, spec, updated_by) "
            "VALUES (%(slug)s, %(en)s, %(sl)s, %(cls)s, %(spec)s, %(who)s) "
            "ON CONFLICT (slug) DO NOTHING RETURNING dashboard_id, version",
            values,
        ).fetchone()
    else:
        row = conn.execute(
            "UPDATE dashboard d SET title_en = %(en)s, title_sl = %(sl)s, access_class = %(cls)s, spec = %(spec)s, "
            "updated_by = %(who)s, updated_at = now(), version = d.version + 1 "
            f"WHERE d.slug = %(slug)s AND d.version = %(edited)s AND {access.clause('d.access_class')} "
            "RETURNING d.dashboard_id, d.version",
            {**values, "edited": edited},
        ).fetchone()
    if row is None:
        raise Changed(slug)
    dashboard_id, version = row
    conn.execute(
        "INSERT INTO dashboard_version (dashboard_id, version, title_en, title_sl, spec, saved_by) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        [dashboard_id, version, title_en, title_sl, Jsonb(spec), who],
    )
    conn.execute(
        "DELETE FROM dashboard_version WHERE dashboard_id = %s AND version <= %s", [dashboard_id, version - KEPT]
    )
    return int(version)
