"""What the store holds of the property market (``gurs_etn``), by the calendar year."""

from __future__ import annotations

from typing import Any

import psycopg

from .access import Access

Conn = psycopg.Connection[Any]


def by_year(conn: Conn, access: Access, prefix: str) -> list[tuple[int, int, str, int, int, float, float]]:
    """(entity, source, what, year, months with a value, their sum, the value of December or None) of every series
    whose key begins with ``prefix``. A month is named by its first day, midnight UTC."""
    return conn.execute(
        f"""SELECT s.entity_id, s.source_id, split_part(s.key, ':', 3) AS what,
                   extract(year FROM o.ts AT TIME ZONE 'UTC')::int AS year, count(*)::int AS months, sum(o.value) AS total,
                   max(o.value) FILTER (WHERE extract(month FROM o.ts AT TIME ZONE 'UTC') = 12) AS december
              FROM series s JOIN obs o USING (series_id) LEFT JOIN flag f ON f.flag_id = o.flag
             WHERE starts_with(s.key, %s) AND s.entity_id IS NOT NULL AND o.value IS NOT NULL
               AND NOT coalesce(f.masks, false) AND {access.clause("s.access_class", "s.source_id")}
             GROUP BY 1, 2, 3, 4 ORDER BY 4""",
        [prefix],
    ).fetchall()


def named(conn: Conn, access: Access, entities: list[int]) -> dict[int, tuple[str, str]]:
    """{entity: (type, name)} of those the caller sees."""
    rows = conn.execute(
        f"SELECT entity_id, type, name FROM entity e WHERE entity_id = ANY(%s) AND {access.clause('e.access_class')}",
        [entities],
    ).fetchall()
    return {int(i): (kind, name) for i, kind, name in rows}
