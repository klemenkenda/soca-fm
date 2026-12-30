"""What happened in municipalities, counted for a portal's dashboard of safety (D-237): interventions of the 112 system,
road accidents of the police, earthquakes, and the people who live there."""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.auth.access import Access

from .registry import in_towns

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
TZ = "Europe/Ljubljana"

# The rest stands together as "other": help with ill people is no kind of its own here, as in a small municipality a
# number of a month could point at somebody (D-025).
KINDS = ("fire", "transport", "natural", "assistance", "hazmat", "rescue", "false_alarm")


def _rows(conn: Conn, query: str, params: Any) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def towns(conn: Conn, access: Access, ids: list[int]) -> list[Row]:
    """The municipalities with their residents: the census of 2021 spread over the buildings, so for the whole only."""
    return _rows(
        conn,
        f"""SELECT m.entity_id, m.name, (SELECT round(sum(b.people))::int FROM building b WHERE b.municipality_id = m.entity_id) AS people
              FROM entity m WHERE m.entity_id = ANY(%(towns)s) AND m.type = 'municipality'
               AND {access.clause("m.access_class", place="m.entity_id")} ORDER BY m.name""",
        {"towns": ids},
    )


def interventions(conn: Conn, access: Access, ids: list[int], by: str) -> list[Row]:
    """Interventions by municipality, kind and ``year`` or ``month``. Of the yearly report only: the live list has the same
    incidents again."""
    return _rows(
        conn,
        f"""SELECT e.entity_id, e.source_id, date_trunc(%(by)s, e.t_start AT TIME ZONE '{TZ}')::date AS start,
                   CASE WHEN replace(e.type, 'intervention_', '') = ANY(%(kinds)s) THEN replace(e.type, 'intervention_', '') ELSE 'other' END AS kind,
                   count(*)::int AS n
              FROM event e JOIN source so ON so.source_id = e.source_id AND so.name = 'sos112'
             WHERE e.entity_id = ANY(%(towns)s) AND starts_with(e.type, 'intervention') AND e.attrs->>'live' IS DISTINCT FROM 'true'
               AND {access.clause("e.access_class", "e.source_id", event="e")} GROUP BY 1, 2, 3, 4 ORDER BY 3, 1, 4""",
        {"towns": ids, "by": by, "kinds": list(KINDS)},
    )


def accidents(conn: Conn, access: Access, ids: list[int]) -> list[Row]:
    """Road accidents of the police by municipality, year and severity."""
    return _rows(
        conn,
        f"""SELECT e.entity_id, e.source_id, extract(year FROM e.t_start AT TIME ZONE '{TZ}')::int AS year, coalesce(e.severity, 0)::int AS severity,
                   count(*)::int AS n
              FROM event e JOIN source so ON so.source_id = e.source_id AND so.name = 'police_accidents'
             WHERE e.entity_id = ANY(%(towns)s) AND e.type = 'traffic_accident'
               AND {access.clause("e.access_class", "e.source_id", event="e")} GROUP BY 1, 2, 3, 4 ORDER BY 3, 1, 4""",
        {"towns": ids},
    )


def earthquakes(conn: Conn, access: Access, ids: list[int], strongest: int) -> list[Row]:
    """The strongest with their epicentre in these municipalities; each with the number of all and the time of the first."""
    return _rows(
        conn,
        f"""SELECT e.event_id, e.source_id, e.t_start, e.magnitude, count(*) OVER ()::int AS n, min(e.t_start) OVER () AS first
              FROM event e JOIN source so ON so.source_id = e.source_id AND so.name = 'seismic'
             WHERE e.type = 'earthquake' AND {access.clause("e.access_class", "e.source_id", event="e")} AND {in_towns("e.geom", access)}
             ORDER BY e.magnitude DESC NULLS LAST, e.t_start DESC LIMIT %(strongest)s""",
        {"towns": ids, "strongest": strongest},
    )


def covers(conn: Conn, access: Access, source: str) -> tuple[dt.date, dt.date] | None:
    """The first and the last day of a report in the whole country: a quiet month in one municipality is no gap in it."""
    row = conn.execute(
        f"""SELECT (min(e.t_start) AT TIME ZONE '{TZ}')::date, (max(e.t_start) AT TIME ZONE '{TZ}')::date
              FROM event e JOIN source so ON so.source_id = e.source_id AND so.name = %s
             WHERE e.attrs->>'live' IS DISTINCT FROM 'true' AND {access.clause("e.access_class", "e.source_id", event="e")}""",
        [source],
    ).fetchone()
    return (row[0], row[1]) if row and row[0] else None


def begun(conn: Conn, access: Access, sources: list[str]) -> dict[str, Any]:
    """Since when the events of these sources are collected: {source: time of the first look that found one}."""
    rows = conn.execute(
        f"""SELECT so.name, min(e.first_seen) FROM event e JOIN source so ON so.source_id = e.source_id
             WHERE so.name = ANY(%s) AND {access.clause("e.access_class", "e.source_id", event="e")} GROUP BY 1""",
        [sources],
    ).fetchall()
    return {str(name): first for name, first in rows}


__all__ = ["KINDS", "accidents", "begun", "covers", "earthquakes", "interventions", "towns"]
