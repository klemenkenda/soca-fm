"""The series behind a portal's dashboard of the water under a city: which there are, not their values."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.auth.access import Access
from soca_fm.store.existing import existing

from .registry import _POINT, in_towns

Row = dict[str, Any]
DEPTH, ARCHIVE = "groundwater_level_rel_surface", "groundwater_level"


def series(conn: psycopg.Connection[Any], access: Access, towns: list[int]) -> list[Row]:
    """The levels of wells with the archive above the sea, the flow of the rivers and the official rain of whole days,
    in these municipalities, with the newest value of each."""
    query = f"""
        SELECT s.series_id, s.source_id, s.entity_id, e.name, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, q.code AS quantity, s.unit,
               e.attrs->>'water_body' AS water, e.attrs->>'origin' AS origin, l.ts, l.value
          FROM series s JOIN series_latest l ON l.series_id = s.series_id JOIN quantity q ON q.quantity_id = s.quantity_id
          JOIN entity e ON e.entity_id = s.entity_id AND {existing("e")}
         CROSS JOIN LATERAL (SELECT {_POINT.format(g="e.geom")} AS pt) p
         WHERE s.kind = 'measured' AND l.value IS NOT NULL
           AND ((q.code = %(depth)s AND s.unit = 'cm' AND l.ts > now() - interval '30 days')
                OR (q.code = %(archive)s AND s.unit = 'm' AND s.period = interval '1 day')
                OR (q.code = 'discharge' AND s.official AND l.ts > now() - interval '30 days')
                OR (q.code = 'precipitation' AND s.official AND s.statistic = 'sum' AND s.period = interval '1 day'
                    AND l.ts > now() - interval '7 days'))
           AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
           AND {access.clause("e.access_class", place="e.entity_id")} AND {in_towns("e.geom", access)}
         ORDER BY e.name, s.entity_id, l.ts DESC, s.series_id"""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, {"towns": towns, "depth": DEPTH, "archive": ARCHIVE}).fetchall()


__all__ = ["ARCHIVE", "DEPTH", "series"]
