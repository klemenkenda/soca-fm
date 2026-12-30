"""The series behind a portal's dashboard of traffic and bicycles: which there are, not their values."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.auth.access import Access
from soca_fm.store.existing import existing

from .registry import _POINT, in_towns

Conn = psycopg.Connection[Any]
Row = dict[str, Any]

BIKES = ("bikes_available", "docks_free")
PARKS = ("vacant_spaces",)
WEATHER = ("road_surface_temperature", "water_film_thickness", "visibility", "air_temperature", "wind_speed")


def _rows(conn: Conn, query: str, params: Any) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def lanes(conn: Conn, access: Access, towns: list[int]) -> list[Row]:
    """The counts and speeds of the lanes of traffic counters in these municipalities that sent something in the last
    week, with the newest value. ``lane`` is the same for the two of a lane."""
    return _rows(
        conn,
        f"""SELECT s.series_id, s.source_id, s.entity_id, e.name, coalesce(s.meta #>> '{{raw,direction}}', '') AS direction,
                   s.meta #>> '{{raw,road}}' AS road, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat,
                   s.variable, regexp_replace(s.key, ':[^:]*$', '') AS lane, l.ts, l.value
              FROM series s JOIN source so ON so.source_id = s.source_id AND so.name = 'traffic'
              JOIN entity e ON e.entity_id = s.entity_id AND {existing("e")} JOIN series_latest l ON l.series_id = s.series_id
             CROSS JOIN LATERAL (SELECT {_POINT.format(g="e.geom")} AS pt) p
             WHERE s.variable IN ('veh_per_h', 'speed_kmh') AND l.ts > now() - interval '7 days'
               AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
               AND {access.clause("e.access_class", place="e.entity_id")} AND {in_towns("e.geom", access)}
             ORDER BY e.name, s.entity_id, direction, s.series_id""",
        {"towns": towns},
    )


def newest(conn: Conn, access: Access, towns: list[int], codes: tuple[str, ...], kind: str, hours: int) -> list[Row]:
    """The newest value of these quantities at places of a kind (``bike_station``, ``car_park``), or at the stations of road
    weather (``road``), not older than ``hours``. A value with a masking flag is None: a station out of order."""
    of = {"road": "so.name = 'nap'", "car_park": "e.type = 'car_park'"}.get(kind, "e.type = 'bike_station'")
    return _rows(
        conn,
        f"""SELECT s.series_id, s.source_id, s.entity_id, e.name, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, q.code AS quantity,
                   s.unit, l.ts, CASE WHEN f.masks THEN NULL ELSE o.value END AS value, (e.attrs->>'docks')::float8 AS docks,
                   (s.meta #>> '{{raw,capacity}}')::float8 AS capacity, s.first_ts
              FROM series s JOIN source so ON so.source_id = s.source_id JOIN quantity q ON q.quantity_id = s.quantity_id
              JOIN entity e ON e.entity_id = s.entity_id AND {existing("e")} JOIN series_latest l ON l.series_id = s.series_id
              JOIN obs o ON o.series_id = l.series_id AND o.ts = l.ts LEFT JOIN flag f ON f.flag_id = o.flag
             CROSS JOIN LATERAL (SELECT {_POINT.format(g="e.geom")} AS pt) p
             WHERE q.code = ANY(%(codes)s) AND {of} AND s.kind = 'measured' AND s.variable <> 'maximumWindSpeed'
               AND l.ts > now() - make_interval(hours => %(hours)s) AND o.ts > now() - make_interval(hours => %(hours)s)
               AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
               AND {access.clause("e.access_class", place="e.entity_id")} AND {in_towns("e.geom", access)}
             ORDER BY e.name, s.entity_id, q.code, l.ts DESC""",
        {"codes": list(codes), "towns": towns, "hours": hours},
    )


__all__ = ["BIKES", "PARKS", "WEATHER", "lanes", "newest"]
