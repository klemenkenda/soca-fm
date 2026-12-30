"""The travel time of high water between gauges (``infra/travel_times.py``, D-235)."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.store.existing import existing

from .access import Access
from .registry import places_in_towns

SOURCES = ("arso_hydro", "arso_live")  # whose gauges they are: who may see these may see what is reckoned from them


def travel_times(
    conn: psycopg.Connection[Any], access: Access, municipalities: list[int] | None = None
) -> list[dict[str, Any]]:
    """The pairs of gauges that the caller may see and whose flow they may see at both ends, in order along the rivers.
    ``municipalities``: only the pairs whose lower gauge lies in one of them."""
    towns = f"AND {places_in_towns('b', access)}" if municipalities is not None else ""
    a, b, s = (
        access.clause("a.access_class", place="a.entity_id"),
        access.clause("b.access_class", place="b.entity_id"),
        access.clause("s.access_class", "s.source_id", "s.entity_id"),
    )
    sees = (
        "EXISTS (SELECT FROM series s JOIN source c USING (source_id) JOIN quantity q USING (quantity_id) "
        f"WHERE s.entity_id = {{}} AND c.name = ANY(%(sources)s) AND q.code = 'discharge' AND {s})"
    )
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            f"""SELECT t.*, a.name AS from_name, b.name AS to_name
                  FROM river_travel t JOIN entity a ON a.entity_id = t.from_id JOIN entity b ON b.entity_id = t.to_id
                 WHERE {a} AND {b} AND {existing("a")} AND {existing("b")} {towns} AND {sees.format("t.from_id")} AND {sees.format("t.to_id")} ORDER BY t.place""",
            {"sources": list(SOURCES), "towns": municipalities},
        ).fetchall()


def newest(conn: psycopg.Connection[Any], access: Access, gauges: list[int]) -> dict[int, list[dict[str, Any]]]:
    """{gauge: its newest flow and level}, without values that a flag takes out."""
    found: dict[int, list[dict[str, Any]]] = {}
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            f"""SELECT DISTINCT ON (s.entity_id, q.code) s.entity_id, q.code AS quantity, s.series_id, l.value, s.unit, l.ts
                  FROM series s JOIN source c USING (source_id) JOIN quantity q USING (quantity_id)
                  JOIN series_latest l USING (series_id) LEFT JOIN flag f ON f.flag_id = l.flag
                 WHERE s.entity_id = ANY(%(ids)s) AND c.name = ANY(%(sources)s) AND q.code IN ('discharge', 'water_level')
                   AND s.kind = 'measured' AND (s.period IS NULL OR s.period <= interval '1 hour')
                   AND l.value IS NOT NULL AND f.masks IS NOT TRUE AND l.ts <= now() + interval '1 hour'
                   AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
                 ORDER BY s.entity_id, q.code, l.ts DESC""",
            {"ids": gauges, "sources": list(SOURCES)},
        ).fetchall()
    for r in rows:
        found.setdefault(r.pop("entity_id"), []).append(r)
    return found


def source_ids(conn: psycopg.Connection[Any], access: Access) -> list[int]:
    rows = conn.execute(
        f"SELECT so.source_id FROM source so WHERE so.name = ANY(%s) AND {access.clause('so.access_class', 'so.source_id')}",
        [list(SOURCES)],
    ).fetchall()
    return [int(r[0]) for r in rows]
