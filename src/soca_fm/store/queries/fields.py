"""Station values for the fields of the map (``soca_fm.fields``)."""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .access import Access

Row = dict[str, Any]

_WHERE = "q.code = %(quantity)s AND s.kind = 'measured' AND so.name = ANY(%(sources)s)"
_STATIONS = """
FROM series s JOIN source so ON so.source_id = s.source_id JOIN quantity q ON q.quantity_id = s.quantity_id
JOIN entity e ON e.entity_id = s.entity_id AND GeometryType(e.geom) = 'POINT'
"""


def newest(
    conn: psycopg.Connection[Any], access: Access, quantity: str, sources: list[str], since: dt.datetime
) -> list[Row]:
    """The newest value of each station measured at or after ``since``."""
    query = f"""
        SELECT DISTINCT ON (e.entity_id) s.source_id, ST_X(e.geom) AS lon, ST_Y(e.geom) AS lat, l.ts, l.value
        {_STATIONS} JOIN series_latest l ON l.series_id = s.series_id LEFT JOIN flag f ON f.flag_id = l.flag
        WHERE {_WHERE} AND {access.clause("s.access_class", "s.source_id", "s.entity_id")} AND {access.clause("e.access_class", place="e.entity_id")}
              AND l.ts >= %(since)s AND l.value IS NOT NULL AND f.masks IS NOT TRUE
        ORDER BY e.entity_id, l.ts DESC, s.series_id
    """
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, {"quantity": quantity, "sources": sources, "since": since}).fetchall()


def means(
    conn: psycopg.Connection[Any], access: Access, quantity: str, sources: list[str], since: dt.datetime, fewest: int
) -> list[Row]:
    """The mean since ``since`` of each station with at least ``fewest`` values, from its best covered series."""
    query = f"""
        SELECT DISTINCT ON (t.entity_id) t.* FROM (
            SELECT e.entity_id, s.source_id, ST_X(e.geom) AS lon, ST_Y(e.geom) AS lat,
                   max(o.ts) AS ts, avg(o.value) AS value, count(*) AS n
            {_STATIONS} JOIN obs o ON o.series_id = s.series_id LEFT JOIN flag f ON f.flag_id = o.flag
            WHERE {_WHERE} AND {access.clause("s.access_class", "s.source_id", "s.entity_id")} AND {access.clause("e.access_class", place="e.entity_id")}
              AND s.last_ts >= %(since)s AND o.ts >= %(since)s AND o.value IS NOT NULL
              AND f.masks IS NOT TRUE
            GROUP BY e.entity_id, s.series_id, s.source_id, e.geom HAVING count(*) >= %(fewest)s
        ) t ORDER BY t.entity_id, t.n DESC
    """
    values = {"quantity": quantity, "sources": sources, "since": since, "fewest": fewest}
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, values).fetchall()


__all__ = ["means", "newest"]
