"""Scenarios, their runs and results (plan 14). A run and its rows are seen by who may see the scenario.

A scenario is not changed after it was saved: other assumptions are another scenario, so what a run
says about its assumptions stays true.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .access import Access

Conn = psycopg.Connection[Any]
Row = dict[str, Any]

# results of a run hold sums over everything the registers have, so none is for less than this class
ACCESS_CLASS = "internal"
RUNS_KEPT_IN_DETAIL = 20

_SCENARIO = "s.scenario_id, s.type, s.title, s.description, s.owner, s.access_class, s.created_at"
_RUN = "r.scenario_run_id, r.scenario_id, r.status, r.base_time, r.started_at, r.finished_at, r.error"


def scenarios(conn: Conn, access: Access, *, limit: int, after: int = 0) -> list[Row]:
    """The newest first, each with its newest run. ``after``: the last id of the page before."""
    query = f"""SELECT {_SCENARIO}, r.scenario_run_id AS last_run_id, r.status AS last_run_status,
                       r.finished_at AS last_run_finished_at
                  FROM scenario s
                  LEFT JOIN LATERAL (SELECT * FROM scenario_run x WHERE x.scenario_id = s.scenario_id
                                      ORDER BY x.scenario_run_id DESC LIMIT 1) r ON true
                 WHERE {access.clause("s.access_class")} AND (%(after)s = 0 OR s.scenario_id < %(after)s)
                 ORDER BY s.scenario_id DESC LIMIT %(limit)s"""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, {"after": after, "limit": limit}).fetchall()


def scenario(conn: Conn, access: Access, scenario_id: int) -> Row | None:
    """One scenario with its assumptions and its newest runs."""
    with conn.cursor(row_factory=dict_row) as cur:
        found = cur.execute(
            f"SELECT {_SCENARIO}, s.spec FROM scenario s WHERE s.scenario_id = %s AND {access.clause('s.access_class')}",
            [scenario_id],
        ).fetchone()
        if found is None:
            return None
        runs = cur.execute(
            f"SELECT {_RUN} FROM scenario_run r WHERE r.scenario_id = %s ORDER BY r.scenario_run_id DESC LIMIT %s",
            [scenario_id, RUNS_KEPT_IN_DETAIL],
        ).fetchall()
    return {**found, "runs": runs}


def create(
    conn: Conn, *, type_: str, title: str, description: str | None, spec: dict[str, Any], owner: str
) -> int:  # fmt: skip
    row = conn.execute(
        "INSERT INTO scenario (type, title, description, spec, owner, access_class) VALUES (%s, %s, %s, %s, %s, %s) "
        "RETURNING scenario_id",
        [type_, title, description, Jsonb(spec), owner, ACCESS_CLASS],
    ).fetchone()
    assert row is not None
    return int(row[0])


def run(conn: Conn, access: Access, run_id: int) -> Row | None:
    """One run with its summary: assumptions, limits, totals."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            f"SELECT {_RUN}, r.summary, s.type, s.title FROM scenario_run r JOIN scenario s USING (scenario_id) "
            f"WHERE r.scenario_run_id = %s AND {access.clause('s.access_class')}",
            [run_id],
        ).fetchone()


def results(
    conn: Conn, access: Access, run_id: int, *, indicator: str | None = None, with_geometry: bool = False
) -> list[Row]:
    """The rows of a run, with the name of the municipality or facility each is about."""
    shape = ", ST_AsGeoJSON(x.geom, 6)::json AS geometry" if with_geometry else ""
    only = " AND x.geom IS NOT NULL" if with_geometry else ""
    query = f"""SELECT x.indicator, x.entity_id, e.name AS entity, x.ts, x.value, x.attrs{shape}
                  FROM scenario_result x
                  JOIN scenario_run r USING (scenario_run_id) JOIN scenario s USING (scenario_id)
                  LEFT JOIN entity e ON e.entity_id = x.entity_id AND {access.clause("e.access_class", place="e.entity_id")}
                 WHERE x.scenario_run_id = %(run)s AND {access.clause("s.access_class")}{only}
                   AND (%(indicator)s::text IS NULL OR x.indicator = %(indicator)s)
                 ORDER BY x.indicator, x.entity_id, x.attrs::text"""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, {"run": run_id, "indicator": indicator}).fetchall()


def source_ids(conn: Conn, access: Access, names: list[str]) -> list[int]:
    """The sources a run was made from, to credit them."""
    rows = conn.execute(
        f"SELECT so.source_id FROM source so WHERE so.name = ANY(%s) AND {access.clause('so.access_class', 'so.source_id')}",
        [names],
    ).fetchall()
    return [int(r[0]) for r in rows]


def sees_all(conn: Conn, access: Access, names: list[str]) -> bool:
    """Whether the caller may see every one of these sources."""
    row = conn.execute("SELECT count(*) FROM source WHERE name = ANY(%s)", [names]).fetchone()
    return row is not None and len(source_ids(conn, access, names)) == row[0]


def road_breaks(conn: Conn, reading: str, facility: str) -> tuple[Row, list[Row]] | None:
    """(the last computation, its rows); None while there is none. For ``ACCESS_CLASS`` only."""
    with conn.cursor(row_factory=dict_row) as cur:
        run = cur.execute(
            "SELECT run_id, computed_at, inputs FROM road_break_run ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
        if run is None:
            return None
        rows = cur.execute(
            "SELECT list, rank, name, km, people, attrs, ST_AsGeoJSON(geom, 5)::json AS geometry FROM road_break "
            "WHERE run_id = %s AND reading = %s AND facility = %s ORDER BY list, rank",
            [run["run_id"], reading, facility],
        ).fetchall()
    return run, rows
