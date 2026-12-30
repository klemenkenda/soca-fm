"""Strong wind at one station, over all its years."""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .access import Access

Conn = psycopg.Connection[Any]


def strong(
    conn: Conn, access: Access, gust: int, direction: int, least: float, from_deg: float, to_deg: float
) -> list[tuple[dt.datetime, float]]:
    """The gusts of at least ``least`` while the wind came from between two directions, in the order of time."""
    seen = access.clause("s.access_class", "s.source_id", "s.entity_id")
    rows = conn.execute(
        f"""SELECT g.ts, g.value FROM obs g JOIN obs d ON d.ts = g.ts
              LEFT JOIN flag fg ON fg.flag_id = g.flag LEFT JOIN flag fd ON fd.flag_id = d.flag
             WHERE g.series_id = %(gust)s AND d.series_id = %(direction)s
               AND g.value >= %(least)s AND d.value BETWEEN %(from)s AND %(to)s
               AND NOT coalesce(fg.masks, false) AND NOT coalesce(fd.masks, false)
               AND (SELECT count(*) FROM series s WHERE s.series_id IN (%(gust)s, %(direction)s) AND {seen}) = 2
             ORDER BY g.ts""",
        {"gust": gust, "direction": direction, "least": least, "from": from_deg, "to": to_deg},
    ).fetchall()
    return [(r[0], float(r[1])) for r in rows]


def usual(conn: Conn, access: Access, series: int) -> dict[str, Any] | None:
    """The first and last time of a series, its middle value and where 8 of 10 lie; None when there is no value."""
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            f"""SELECT min(o.ts) AS first, max(o.ts) AS last,
                       percentile_cont(0.1) WITHIN GROUP (ORDER BY o.value) AS low,
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY o.value) AS middle,
                       percentile_cont(0.9) WITHIN GROUP (ORDER BY o.value) AS high
                  FROM obs o JOIN series s USING (series_id) LEFT JOIN flag f ON f.flag_id = o.flag
                 WHERE o.series_id = %s AND o.value IS NOT NULL AND NOT coalesce(f.masks, false)
                   AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}""",
            [series],
        ).fetchone()
    return row if row and row["first"] is not None else None
