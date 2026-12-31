"""The travel time of high water between gauges (``infra/travel_times.py``, D-235)."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.completeness import BY_HAND
from soca_fm.store.existing import existing

from .access import Access
from .registry import measuring_in_towns, places_in_towns

SOURCES = ("arso_hydro", "arso_live")  # whose gauges they are: who may see these may see what is reckoned from them
LEVELS = (*SOURCES, "hrastnica")  # whose flow and level are told; of the last in means of hours (D-239)
# the archive's means of days are no newest level
_FINE = "(s.period IS NULL OR s.period <= interval '1 hour' OR c.name = 'hrastnica')"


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


def gauges(conn: psycopg.Connection[Any], access: Access, municipalities: list[int]) -> list[dict[str, Any]]:
    """The gauges in these municipalities that sent a flow or a level in the last 30 days, with the river they stand on."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            f"""WITH sending AS MATERIALIZED (
                    SELECT s.entity_id FROM series s JOIN source c USING (source_id) JOIN quantity q USING (quantity_id)
                      JOIN series_latest l USING (series_id)
                     WHERE c.name = ANY(%(sources)s) AND q.code IN ('discharge', 'water_level') AND s.kind = 'measured'
                       AND {_FINE} AND l.ts > now() - interval '30 days'
                       AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
                ), {measuring_in_towns("sending", access)}
                SELECT e.entity_id, e.name, e.attrs->>'water_body' AS river FROM entity e
                 WHERE e.entity_id IN (SELECT entity_id FROM inside) AND e.type = 'monitoring_station' AND {existing("e")}
                   AND {access.clause("e.access_class", place="e.entity_id")} ORDER BY river, e.name, e.entity_id""",
            {"sources": list(LEVELS), "towns": municipalities},
        ).fetchall()


def newest(conn: psycopg.Connection[Any], access: Access, gauges: list[int]) -> dict[int, list[dict[str, Any]]]:
    """{gauge: its newest flow and level, each with its ``source_id``}, without values that a flag takes out."""
    found: dict[int, list[dict[str, Any]]] = {}
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            f"""SELECT DISTINCT ON (s.entity_id, q.code) s.entity_id, q.code AS quantity, s.series_id, l.value, s.unit, l.ts,
                       s.source_id, s.meta->'raw'->'marked_levels' AS marks,
                       c.name <> ALL(%(by_hand)s) AS live
                  FROM series s JOIN source c USING (source_id) JOIN quantity q USING (quantity_id)
                  JOIN series_latest l USING (series_id) LEFT JOIN flag f ON f.flag_id = l.flag
                 WHERE s.entity_id = ANY(%(ids)s) AND c.name = ANY(%(sources)s) AND q.code IN ('discharge', 'water_level')
                   AND s.kind = 'measured' AND {_FINE}
                   AND l.value IS NOT NULL AND f.masks IS NOT TRUE AND l.ts <= now() + interval '1 hour'
                   AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
                 ORDER BY s.entity_id, q.code, l.ts DESC""",
            {"ids": gauges, "sources": list(LEVELS), "by_hand": list(BY_HAND)},
        ).fetchall()
    for r in rows:
        found.setdefault(r.pop("entity_id"), []).append(r)
    return found


HOURS = 9  # how far back "now" reaches
APART_H = 2  # so much older is the value that tells which way the water goes


def lately(conn: psycopg.Connection[Any], access: Access, series: list[int]) -> list[dict[str, Any]]:
    """Of these series, those that the caller may see: the newest value of the last hours and the one before it."""
    value = (
        "SELECT o.ts, o.value FROM obs o LEFT JOIN flag f ON f.flag_id = o.flag WHERE o.series_id = s.series_id "
        "AND o.ts > now() - make_interval(hours => %(hours)s) AND o.ts <= {} AND o.value IS NOT NULL AND f.masks IS NOT TRUE "
        "ORDER BY o.ts DESC LIMIT 1"
    )
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            f"""SELECT s.series_id, s.source_id, n.ts, n.value, b.ts AS before_ts, b.value AS before_value
                  FROM series s LEFT JOIN LATERAL ({value.format("now() + interval '1 hour'")}) n ON TRUE
                  LEFT JOIN LATERAL ({value.format("n.ts - make_interval(hours => %(apart)s)")}) b ON TRUE
                 WHERE s.series_id = ANY(%(ids)s) AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
                 ORDER BY s.series_id""",
            {"ids": series, "hours": HOURS, "apart": APART_H},
        ).fetchall()


def source_ids(conn: psycopg.Connection[Any], access: Access) -> list[int]:
    rows = conn.execute(
        f"SELECT so.source_id FROM source so WHERE so.name = ANY(%s) AND {access.clause('so.access_class', 'so.source_id')}",
        [list(SOURCES)],
    ).fetchall()
    return [int(r[0]) for r in rows]
