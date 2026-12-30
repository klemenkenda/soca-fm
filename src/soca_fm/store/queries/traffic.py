"""Traffic now, from the counters on the roads (D-099): the speed of each direction against its usual one."""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .access import Access

Row = dict[str, Any]

NORMAL_DAYS = 14  # how far back the usual speed is looked for
FEWEST_HOURS = 12  # hours with traffic below which a lane has no usual speed


def counters(conn: psycopg.Connection[Any], access: Access, now: dt.datetime, fresh: dt.timedelta) -> list[Row]:
    """One row per counter and direction measured within ``fresh``: the speed over its lanes weighted by
    the vehicles, the usual speed weighted the same way (so a lane of trucks is compared with itself),
    vehicles per hour, and the highest occupancy of a lane in percent.

    The usual speed of a lane is the 85th percentile of its hourly means over ``NORMAL_DAYS``, of hours in
    which vehicles passed all the time (a counter without vehicles reports 0 km/h). ``speed`` is None where
    no lane with a usual speed had vehicles."""
    query = f"""
        WITH lane AS (
            SELECT s.series_id, s.source_id, s.entity_id, e.name, coalesce(s.meta #>> '{{raw,direction}}', '') AS direction,
                   s.meta #>> '{{raw,road}}' AS road,
                   coalesce((s.meta #>> '{{raw,lon}}')::float, ST_X(e.geom)) AS lon,
                   coalesce((s.meta #>> '{{raw,lat}}')::float, ST_Y(e.geom)) AS lat,
                   l.ts, l.value AS speed, fl.value AS flow, ol.value / 10 AS occupancy
            FROM series s JOIN source so ON so.source_id = s.source_id AND so.name = 'traffic'
            JOIN entity e ON e.entity_id = s.entity_id AND GeometryType(e.geom) = 'POINT'
            JOIN series_latest l ON l.series_id = s.series_id
            JOIN series f ON f.key = replace(s.key, ':speed_kmh', ':veh_per_h')
            JOIN series_latest fl ON fl.series_id = f.series_id AND fl.ts = l.ts
            LEFT JOIN series o ON o.key = replace(s.key, ':speed_kmh', ':occupancy_x10')
            LEFT JOIN series_latest ol ON ol.series_id = o.series_id AND ol.ts = l.ts
            WHERE s.variable = 'speed_kmh' AND l.ts BETWEEN %(since)s AND %(until)s
              AND l.value IS NOT NULL AND fl.value IS NOT NULL
              AND {access.clause("s.access_class", "s.source_id", "s.entity_id")} AND {access.clause("e.access_class", place="e.entity_id")}
        ), usual AS (
            SELECT h.series_id, percentile_cont(0.85) WITHIN GROUP (ORDER BY h.mean) AS speed
            FROM obs_1h h WHERE h.series_id IN (SELECT series_id FROM lane) AND h.ts >= %(from)s AND h.min > 0
            GROUP BY h.series_id HAVING count(*) >= %(hours)s
        )
        SELECT lane.entity_id, lane.source_id, lane.name, lane.direction, min(lane.road) AS road,
               avg(lane.lon) AS lon, avg(lane.lat) AS lat, max(lane.ts) AS ts, count(*) AS lanes,
               sum(lane.flow) AS flow, max(lane.occupancy) AS occupancy,
               sum(lane.flow * lane.speed) FILTER (WHERE known) / nullif(sum(lane.flow) FILTER (WHERE known), 0) AS speed,
               sum(lane.flow * usual.speed) FILTER (WHERE known) / nullif(sum(lane.flow) FILTER (WHERE known), 0) AS usual
        FROM lane LEFT JOIN usual USING (series_id)
        CROSS JOIN LATERAL (SELECT lane.flow > 0 AND lane.speed > 0 AND usual.speed > 0 AS known) k
        GROUP BY lane.entity_id, lane.source_id, lane.name, lane.direction
        ORDER BY lane.entity_id, lane.direction
    """
    values = {
        "since": now - fresh,
        "until": now + dt.timedelta(minutes=30),  # the clock of a feed may be ahead of ours
        "from": now - dt.timedelta(days=NORMAL_DAYS),
        "hours": FEWEST_HOURS,
    }
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, values).fetchall()


__all__ = ["FEWEST_HOURS", "NORMAL_DAYS", "counters"]
