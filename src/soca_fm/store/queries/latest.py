"""The newest value of one quantity at every entity that measures it: the map's main question.

One statement over ``series_latest``, which the loader keeps: nothing is computed from ``obs``.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.store.existing import existing

from .access import Access
from .registry import _POINT, Box

LEVELS = ("info", "warning", "alarm")  # alert levels, the mildest first
LATEST_MAX = 20_000  # entities in one answer


def latest(
    conn: psycopg.Connection[Any],
    access: Access,
    quantity_id: int,
    *,
    bbox: Box | None = None,
    type: str | None = None,
    limit: int = LATEST_MAX,
) -> list[dict[str, Any]]:
    """One row per entity: its newest value of the quantity, from an official series if it has one,
    and the highest level of the alerts open on that series (``alert_level``, None without one).
    Of two series of the same time the mean goes before the maximum: the wind, not its gust.
    A value whose flag masks is left out; its time stays."""
    where = [
        "s.quantity_id = %(quantity)s",
        access.clause("s.access_class", "s.source_id"),
        access.clause("e.access_class"),
        existing("e"),
    ]
    params: dict[str, Any] = {"quantity": quantity_id, "limit": limit, "levels": list(LEVELS)}
    if bbox is not None:
        where.append("e.geom && ST_MakeEnvelope(%(w)s, %(s)s, %(e)s, %(n)s, 4326)")
        params.update(zip("wsen", bbox, strict=True))
    if type is not None:
        where.append("e.type = %(type)s")
        params["type"] = type
    query = f"""
        SELECT t.*, (%(levels)s::text[])[(SELECT max(array_position(%(levels)s::text[], a.level)) FROM alert a
                                         WHERE a.series_id = t.series_id AND a.state <> 'closed')] AS alert_level
        FROM (
            SELECT DISTINCT ON (e.entity_id)
                   e.entity_id, e.name, e.type, e.attrs->>'country' AS country, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat,
                   s.series_id, s.source_id, s.unit, s.official, l.ts,
                   CASE WHEN f.masks THEN NULL ELSE l.value END AS value
            FROM series s JOIN series_latest l ON l.series_id = s.series_id
            JOIN entity e ON e.entity_id = s.entity_id
            LEFT JOIN flag f ON f.flag_id = l.flag
            CROSS JOIN LATERAL (SELECT {_POINT.format(g="e.geom")} AS pt) p
            WHERE {" AND ".join(where)}
            ORDER BY e.entity_id, s.official DESC, l.ts DESC, s.statistic = 'max', s.series_id
        ) t
        ORDER BY t.entity_id LIMIT %(limit)s
    """
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


__all__ = ["LATEST_MAX", "LEVELS", "latest"]
