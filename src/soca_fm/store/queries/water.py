"""The supply areas of drinking water for the map (D-197)."""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.auth import Access

SOURCE = "drinking_water"


def source_id(conn: psycopg.Connection[Any]) -> int | None:
    row = conn.execute("SELECT source_id FROM source WHERE name = %s", [SOURCE]).fetchone()
    return int(row[0]) if row else None


# ts of a day is its midnight, by the clock in Slovenia or in UTC: half a day on it is that day in both
_DAY = "((o.ts + interval '12 hours') AT TIME ZONE 'UTC')::date"


def areas(
    conn: psycopg.Connection[Any],
    access: Access,
    *,
    limits: dict[str, float | None],
    sampled_since: dt.date,
    since: dt.date,
) -> list[dict[str, Any]]:
    """The areas sampled since a day, with their approximate place and, for each quantity of ``limits``, the days with
    a sample, those above the limit (None without a limit) and the newest value. A value below detection is never
    above; "<4" bacteria are (D-186). Bacteria with "<4" are "fewer_than", with ">100" "above_range". Values
    from before D-199 have 9 for every remark until ``store.loader flags`` has run: of bacteria "not_exact", else below
    detection."""
    query = f"""
        WITH own AS (
          SELECT s.series_id, s.entity_id, q.code AS quantity, q.unit, s.last_ts, (s.meta->'raw'->>'users')::int AS users
            FROM series s JOIN source so USING (source_id) JOIN quantity q USING (quantity_id)
           WHERE so.name = %(source)s AND s.entity_id IS NOT NULL AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
        ), area AS (
          SELECT entity_id, max(last_ts) AS last_ts, max(users) AS users FROM own GROUP BY 1
        ), counted AS (
          SELECT own.series_id, count(*) AS days,
                 count(*) FILTER (WHERE o.value > l.value AND o.flag <> 6 AND (o.flag <> 9 OR l.value = 0)) AS above
            FROM own JOIN unnest(%(quantities)s::text[], %(limits)s::float8[]) AS l(quantity, value) USING (quantity)
            JOIN obs o ON o.series_id = own.series_id
           WHERE {_DAY} >= %(since)s AND o.ts >= %(since)s::date - 1 AND o.value IS NOT NULL AND o.flag <> 4
           GROUP BY 1
        ), told AS (
          SELECT own.entity_id, jsonb_agg(jsonb_build_object(
                   'quantity', own.quantity, 'days', coalesce(c.days, 0),
                   'above', CASE WHEN l.value IS NOT NULL THEN coalesce(c.above, 0) END,
                   'last', jsonb_build_object('day', newest.day, 'value', newest.value, 'unit', own.unit,
                     'flag', CASE newest.flag WHEN 7 THEN 'fewer_than' WHEN 8 THEN 'above_range' WHEN 6 THEN 'below_detection'
                                  WHEN 9 THEN CASE WHEN l.value = 0 THEN 'not_exact' ELSE 'below_detection' END END)
                 ) ORDER BY own.quantity) AS counts
            FROM own JOIN unnest(%(quantities)s::text[], %(limits)s::float8[]) AS l(quantity, value) USING (quantity)
            LEFT JOIN counted c USING (series_id)
            CROSS JOIN LATERAL (SELECT {_DAY} AS day, o.value, o.flag FROM obs o
                                 WHERE o.series_id = own.series_id AND o.value IS NOT NULL AND o.flag <> 4
                                 ORDER BY o.ts DESC LIMIT 1) newest
           GROUP BY 1
        )
        SELECT a.entity_id, x.code, e.name, a.users, {_DAY.replace("o.ts", "a.last_ts")} AS last_sample,
               coalesce(told.counts, '[]') AS counts, p.how, p.by_source,
               CASE WHEN p.how = 'middle' THEN 'settlement' ELSE place.type END AS level, round(ST_Y(p.geom)::numeric, 3)::float8 AS lat, round(ST_X(p.geom)::numeric, 3)::float8 AS lon,
               place.name AS place, town.name AS municipality, p.source_url, p.source_day
          FROM area a JOIN entity e USING (entity_id)
          JOIN entity_xref x ON x.entity_id = a.entity_id AND x.scheme = 'mpv_area'
          LEFT JOIN told ON told.entity_id = a.entity_id
          LEFT JOIN water_place p ON p.entity_id = a.entity_id
          LEFT JOIN entity place ON place.entity_id = p.place_id
          LEFT JOIN entity town ON town.entity_id = p.municipality_id
         WHERE {_DAY.replace("o.ts", "a.last_ts")} >= %(sampled)s
         ORDER BY a.entity_id
    """
    params = {
        "source": SOURCE,
        "quantities": list(limits),
        "limits": [None if v is None else float(v) for v in limits.values()],
        "since": since,
        "sampled": sampled_since,
    }
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()
