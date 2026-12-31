"""The newest value of one quantity at every entity that measures it: the map's main question.

One statement over ``series_latest``, which the loader keeps. Only for a series that reaches into the future (tomorrow's
price, a day-ahead forecast) the value of now is looked up in ``obs``.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.registry.doubtful import NOT_COMPARED
from soca_fm.store.existing import existing

from .access import Access
from .registry import _POINT, RECENT, Box, measuring_in_towns

LEVELS = ("info", "warning", "alarm")  # alert levels, the mildest first
LATEST_MAX = 20_000  # entities in one answer
AHEAD = "interval '1 hour'"  # a time stamp may be the end of its period; further ahead it is not of now
# the series of the quantity first, each looked up by its number. Without that order the planner, which expects one place
# in a municipality, went through the newest values of all series once more for every place there
_SERIES = """
    SELECT s.series_id, s.key, s.source_id, s.entity_id, s.unit, s.official, s.kind, s.statistic FROM series s WHERE {where}
"""
# its newest value that is not of the future
_NOW = f"""series_latest a ON a.series_id = s.series_id CROSS JOIN LATERAL (
    SELECT a.ts, a.value, a.flag WHERE a.ts <= now() + {AHEAD}
    UNION ALL
    SELECT o.ts, o.value, o.flag FROM (
        SELECT ts, value, flag FROM obs WHERE a.ts > now() + {AHEAD} AND series_id = a.series_id AND value IS NOT NULL
           AND ts <= now() AND ts > now() - interval '7 days' ORDER BY ts DESC LIMIT 1) o
    ) l"""


def latest(
    conn: psycopg.Connection[Any],
    access: Access,
    quantity_id: int,
    *,
    bbox: Box | None = None,
    type: str | None = None,
    municipalities: list[int] | None = None,
    limit: int = LATEST_MAX,
) -> list[dict[str, Any]]:
    """One row per entity: its newest value of the quantity, from an official series if it has one,
    and the highest level of the alerts open on that series (``alert_level``, None without one).
    Of two series of the same time the mean goes before the maximum: the wind, not its gust. A forecast stands
    only where nothing was measured in the day before it. Values of the future are not of now.
    Of ``municipalities`` only what has a value of the last two years. Series that are not to be compared with other places are left out (``registry.doubtful``).
    A value whose flag masks is left out; its time stays. ``flag`` is for the caller to put into words."""
    of_quantity = [
        "s.quantity_id = %(quantity)s",
        "s.key <> ALL(%(not_compared)s)",
        access.clause("s.access_class", "s.source_id", "s.entity_id"),
    ]
    where = [
        access.clause("e.access_class", place="e.entity_id"),
        existing("e"),
    ]
    params: dict[str, Any] = {
        "quantity": quantity_id,
        "limit": limit,
        "levels": list(LEVELS),
        "not_compared": list(NOT_COMPARED),
    }
    if bbox is not None:
        where.append("e.geom && ST_MakeEnvelope(%(w)s, %(s)s, %(e)s, %(n)s, 4326)")
        params.update(zip("wsen", bbox, strict=True))
    if type is not None:
        where.append("e.type = %(type)s")
        params["type"] = type
    towns = ""
    if municipalities is not None:
        towns = f", {measuring_in_towns('mine', access)}"
        where += ["e.entity_id IN (SELECT entity_id FROM inside)", f"l.ts >= {RECENT}"]
        params["towns"] = municipalities
    query = f"""
        WITH mine AS MATERIALIZED ({_SERIES.format(where=" AND ".join(of_quantity))}){towns}
        SELECT t.*, (%(levels)s::text[])[(SELECT max(array_position(%(levels)s::text[], a.level)) FROM alert a
                                         WHERE a.series_id = t.series_id AND a.state <> 'closed')] AS alert_level
        FROM (
            SELECT DISTINCT ON (e.entity_id)
                   e.entity_id, e.name, e.type, e.attrs->>'country' AS country, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat,
                   s.series_id, s.source_id, s.unit, s.official, l.ts,
                   CASE WHEN f.masks THEN NULL ELSE l.value END AS value, l.flag
            FROM mine s JOIN {_NOW}
            JOIN entity e ON e.entity_id = s.entity_id
            LEFT JOIN flag f ON f.flag_id = l.flag
            CROSS JOIN LATERAL (SELECT {_POINT.format(g="e.geom")} AS pt) p
            WHERE {" AND ".join(where)}
            ORDER BY e.entity_id, s.official DESC,
                     l.ts - CASE WHEN s.kind = 'forecast' THEN interval '1 day' ELSE interval '0' END DESC, s.statistic = 'max', s.series_id
        ) t
        ORDER BY t.entity_id LIMIT %(limit)s
    """
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


__all__ = ["LATEST_MAX", "LEVELS", "latest"]


def names(conn: psycopg.Connection[Any], access: Access, series: list[int]) -> dict[int, str | None]:
    """{series: its own name}, of those the caller may see."""
    rows = conn.execute(
        "SELECT s.series_id, NULLIF(NULLIF(s.meta ->> 'name', s.variable), s.statistic) FROM series s "
        f"WHERE s.series_id = ANY(%s) AND {access.clause('s.access_class', 's.source_id', 's.entity_id')}",
        [series],
    )
    return {number: name for number, name in rows}
