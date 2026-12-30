"""The series behind a portal's dashboard of air and noise: which there are, not their values."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.auth.access import Access
from soca_fm.store.existing import existing

from .registry import _POINT, in_towns

Conn = psycopg.Connection[Any]
Row = dict[str, Any]

FRESH = "now() - interval '30 days'"  # a place that sent nothing for longer is not on the dashboard
QUANTITIES = ("pm10", "pm2_5", "wind_speed", "noise_level", "no2", "o3")
HEIGHTS_KM = 25  # official thermometers up to so far from the municipality's middle tell of an inversion

_SERIES = f"""
    SELECT s.series_id, s.entity_id, s.source_id, e.name, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, q.code AS quantity,
           s.variable, s.unit, s.official, s.time_label,
           (so.access_class <> 'public' OR s.access_class <> 'public') AS closed,
           coalesce(extract(epoch FROM s.period), 0)::float8 AS period_s, l.ts AS last_ts
      FROM series s JOIN series_latest l ON l.series_id = s.series_id JOIN entity e ON e.entity_id = s.entity_id AND {existing("e")}
      JOIN source so ON so.source_id = s.source_id JOIN quantity q ON q.quantity_id = s.quantity_id
     CROSS JOIN LATERAL (SELECT {_POINT.format(g="e.geom")} AS pt) p"""


def _rows(conn: Conn, query: str, params: Any) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def series(conn: Conn, access: Access, towns: list[int]) -> list[Row]:
    """Dust, gases, wind and noise at places in these municipalities with a value of the last 30 days."""
    seen = (
        f"s.kind = 'measured' AND {access.clause('s.access_class', 's.source_id', 's.entity_id')} "
        f"AND {access.clause('e.access_class', place='e.entity_id')}"
    )
    return _rows(
        conn,
        f"""{_SERIES} WHERE q.code = ANY(%(codes)s) AND s.statistic IN ('mean', 'instant') AND l.ts > {FRESH} AND {seen}
              AND {in_towns("e.geom", access)} ORDER BY e.name, s.series_id""",
        {"codes": list(QUANTITIES), "towns": towns},
    )


def inside(conn: Conn, access: Access, entities: list[int], town: int) -> set[int]:
    """Those of the places that lie in the municipality."""
    rows = conn.execute(
        f"""SELECT e.entity_id FROM entity e WHERE e.entity_id = ANY(%(ids)s) AND {existing("e")}
               AND {access.clause("e.access_class", place="e.entity_id")} AND {in_towns("e.geom", access)}""",
        {"ids": entities, "towns": [town]},
    ).fetchall()
    return {int(r[0]) for r in rows}


_MIDDLE = "(SELECT ST_Centroid(t.geom) FROM entity t WHERE t.entity_id = %(town)s AND t.type = 'municipality')"


def official(conn: Conn, access: Access, town: int) -> list[Row]:
    """The dust series of the official station nearest to the middle of the municipality: those of now and its archive."""
    seen = (
        f"s.kind = 'measured' AND {access.clause('s.access_class', 's.source_id', 's.entity_id')} "
        f"AND {access.clause('e.access_class', place='e.entity_id')}"
    )
    return _rows(
        conn,
        f"""WITH near AS (
              SELECT e.entity_id FROM entity e JOIN series s ON s.entity_id = e.entity_id AND {existing("e")}
                JOIN quantity q ON q.quantity_id = s.quantity_id JOIN series_latest l ON l.series_id = s.series_id
               WHERE q.code IN ('pm10', 'pm2_5') AND s.official AND l.ts > now() - interval '7 days' AND {seen}
               ORDER BY e.geom <-> {_MIDDLE}, e.entity_id LIMIT 1)
            {_SERIES} WHERE e.entity_id IN (SELECT entity_id FROM near) AND q.code IN ('pm10', 'pm2_5') AND s.official
               AND {seen} ORDER BY s.series_id""",
        {"town": town},
    )


def thermometers(conn: Conn, access: Access, town: int) -> list[Row]:
    """Official air temperatures of now around the municipality, at stations whose height is known, the lowest first."""
    seen = (
        f"s.kind = 'measured' AND {access.clause('s.access_class', 's.source_id', 's.entity_id')} "
        f"AND {access.clause('e.access_class', place='e.entity_id')}"
    )
    rows = _rows(
        conn,
        f"""SELECT DISTINCT ON (x.entity_id) x.*, h.elevation_m FROM ({_SERIES}
              WHERE q.code = 'air_temperature' AND s.official AND s.statistic = 'instant' AND l.ts > now() - interval '1 day'
                AND e.elevation_m IS NOT NULL AND {seen}
                AND ST_DWithin(p.pt::geography, {_MIDDLE}::geography, %(reach)s)) x
              JOIN entity h ON h.entity_id = x.entity_id AND {existing("h")} ORDER BY x.entity_id, x.last_ts DESC, x.series_id""",
        {"town": town, "reach": HEIGHTS_KM * 1000},
    )
    return sorted(rows, key=lambda r: (r["elevation_m"], r["entity_id"]))


__all__ = ["HEIGHTS_KM", "inside", "official", "series", "thermometers"]
