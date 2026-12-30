"""What the store holds of the property market (``gurs_etn``), by the calendar year."""

from __future__ import annotations

from typing import Any

import psycopg

from .access import Access

Conn = psycopg.Connection[Any]


def of_december(conn: Conn, access: Access, prefix: str, what: list[str]) -> list[tuple[Any, ...]]:
    """(entity, its type, its name, source, what, the series' metadata, {year: the value of December}) of every
    series ``<prefix><place>:<what>``, also of one without any value. A month is named by its first day, midnight UTC."""
    return conn.execute(
        f"""SELECT e.entity_id, e.type, e.name, s.source_id, split_part(s.key, ':', 3), s.meta, coalesce(d.years, '{{}}')
              FROM series s JOIN entity e USING (entity_id)
              LEFT JOIN LATERAL (
                   SELECT jsonb_object_agg(extract(year FROM o.ts AT TIME ZONE 'UTC')::int, o.value) AS years
                     FROM obs o LEFT JOIN flag f ON f.flag_id = o.flag
                    WHERE o.series_id = s.series_id AND o.value IS NOT NULL AND NOT coalesce(f.masks, false)
                      AND extract(month FROM o.ts AT TIME ZONE 'UTC') = 12) d ON true
             WHERE starts_with(s.key, %s) AND split_part(s.key, ':', 3) = ANY(%s)
               AND {access.clause("s.access_class", "s.source_id", "s.entity_id")} AND {access.clause("e.access_class", place="e.entity_id")}""",
        [prefix, what],
    ).fetchall()
