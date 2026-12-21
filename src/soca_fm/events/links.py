"""Events linked to entities by where they happened (plan 12 step 15, D-073).

- An event with a point in Slovenia and no entity of its own belongs to the municipality it lies in:
  ``event.entity_id`` = that municipality. An event the importer already linked (a 112 intervention
  to the municipality its record names, an alert to its series' place) keeps its link.
- A police accident or a NAP road event also gets the nearest categorised public road within 50 m,
  in ``attrs.road_edge``: ``{"ext_id": <the cadastre's line>, "section": <road section>, "class": <1-13>,
  "m": <metres>}``. The cadastre's line id is kept, not ``road_edge.edge_id``, which changes with every
  import.

- A grid outage belongs to the plant or line of its EIC code, where ``infra.eic`` knows it.

New events are linked as they are written (``stage``, on the importer's staged rows); those written
before are linked by ``python -m soca_fm.events link`` (``backfill``), in pieces of ``CHUNK`` events, so
that the loader never waits long for a row.
"""

from __future__ import annotations

from typing import Any

import psycopg

ROAD_SOURCES = ("police_accidents", "nap")
OUTAGE_SOURCE = "entsoe"
ROAD_M = 50
CHUNK = 50_000
Conn = psycopg.Connection[Any]

_MUNICIPALITY = """
SELECT m.entity_id FROM entity m
 WHERE m.type = 'municipality' AND ST_Intersects(m.geom, {t}.geom)
 ORDER BY m.entity_id LIMIT 1
"""
# 0.001 degrees is 111 m north-south and 77 m east-west here: enough for the index to find 50 m
_ROAD = f"""
SELECT jsonb_build_object('ext_id', r.ext_id, 'section', r.section, 'class', r.class,
                          'm', round(ST_Distance(r.geom::geography, {{t}}.geom::geography)::numeric, 1))
  FROM road_edge r
 WHERE r.public_road AND ST_DWithin(r.geom, {{t}}.geom, 0.001)
   AND ST_DWithin(r.geom::geography, {{t}}.geom::geography, {ROAD_M})
 ORDER BY r.geom <-> {{t}}.geom LIMIT 1
"""

_STAGE_MUNICIPALITY = f"""
UPDATE _event i SET entity_id = x.entity_id
  FROM (SELECT s.ext_id, ({_MUNICIPALITY.format(t="s")}) AS entity_id
          FROM _event s WHERE s.entity_id IS NULL AND GeometryType(s.geom) = 'POINT') x
 WHERE x.ext_id = i.ext_id AND x.entity_id IS NOT NULL
"""
_STAGE_ROAD = f"""
UPDATE _event i SET attrs = coalesce(i.attrs, '{{}}') || jsonb_build_object('road_edge', x.road)
  FROM (SELECT s.ext_id, ({_ROAD.format(t="s")}) AS road FROM _event s WHERE GeometryType(s.geom) = 'POINT') x
 WHERE x.ext_id = i.ext_id AND x.road IS NOT NULL
"""

_BACK_MUNICIPALITY = f"""
UPDATE event e SET entity_id = x.entity_id
  FROM (SELECT s.event_id, ({_MUNICIPALITY.format(t="s")}) AS entity_id
          FROM event s
         WHERE s.event_id >= %(lo)s AND s.event_id < %(hi)s AND s.entity_id IS NULL AND GeometryType(s.geom) = 'POINT'
           {{only}}) x
 WHERE x.event_id = e.event_id AND x.entity_id IS NOT NULL AND e.entity_id IS NULL
"""
_BACK_ROAD = f"""
UPDATE event e SET attrs = e.attrs || jsonb_build_object('road_edge', x.road)
  FROM (SELECT s.event_id, ({_ROAD.format(t="s")}) AS road
          FROM event s
         WHERE s.event_id >= %(lo)s AND s.event_id < %(hi)s AND GeometryType(s.geom) = 'POINT'
           AND s.source_id = ANY(%(road_sources)s) AND NOT s.attrs ? 'road_edge') x
 WHERE x.event_id = e.event_id AND x.road IS NOT NULL
"""


_STAGE_OUTAGE = """
UPDATE _event i SET entity_id = x.entity_id FROM entity_xref x
 WHERE x.scheme = 'eic' AND x.code = i.attrs->>'eic' AND i.entity_id IS NULL
"""
_BACK_OUTAGE = """
UPDATE event e SET entity_id = x.entity_id FROM entity_xref x, source s
 WHERE s.name = %s AND e.source_id = s.source_id AND e.type LIKE 'grid_outage%%'
   AND x.scheme = 'eic' AND x.code = e.attrs->>'eic' AND e.entity_id IS DISTINCT FROM x.entity_id
"""


def stage(conn: Conn, source: str) -> None:
    """Link the importer's staged rows (the temporary table ``_event``) before they are written."""
    conn.execute(_STAGE_MUNICIPALITY)
    if source in ROAD_SOURCES:
        conn.execute(_STAGE_ROAD)
    if source == OUTAGE_SOURCE:
        conn.execute(_STAGE_OUTAGE)


def _source_ids(conn: Conn, names: tuple[str, ...] | list[str]) -> list[int]:
    return [r[0] for r in conn.execute("SELECT source_id FROM source WHERE name = ANY(%s)", [list(names)])]


def backfill(conn: Conn, sources: list[str] | None = None, chunk: int = CHUNK) -> dict[str, Any]:
    """Link the events already written: the municipality where an event has none, the road where a
    police accident or a road event has none. Each piece is its own transaction."""
    only, params = "", {}
    if sources:
        only = "AND s.source_id = ANY(%(only)s)"
        params["only"] = _source_ids(conn, sources)
    road_sources = _source_ids(conn, [s for s in ROAD_SOURCES if not sources or s in sources])
    row = conn.execute("SELECT min(event_id), max(event_id) FROM event").fetchone()
    out = {"municipality": 0, "road": 0, "outage": 0}
    if not row or row[0] is None:
        return out
    lo, top = int(row[0]), int(row[1])
    while lo <= top:
        hi = lo + chunk
        with conn.transaction():
            out["municipality"] += conn.execute(
                _BACK_MUNICIPALITY.format(only=only), {**params, "lo": lo, "hi": hi}
            ).rowcount
            if road_sources:
                out["road"] += conn.execute(_BACK_ROAD, {"lo": lo, "hi": hi, "road_sources": road_sources}).rowcount
        conn.commit()  # the reads above opened a transaction: without this the pieces are savepoints in it
        lo = hi
    if not sources or OUTAGE_SOURCE in sources:
        out["outage"] = conn.execute(_BACK_OUTAGE, [OUTAGE_SOURCE]).rowcount
        conn.commit()
    return out


def check(conn: Conn) -> dict[str, Any]:
    """How many events of each source carry a place, a municipality and (accidents, road events) a road."""
    rows = conn.execute(
        """SELECT so.name, count(*), count(e.geom), count(e.geom) FILTER (WHERE e.entity_id IS NOT NULL),
                  count(*) FILTER (WHERE e.attrs ? 'road_edge')
             FROM event e JOIN source so USING (source_id) GROUP BY 1 ORDER BY 1"""
    ).fetchall()
    return {
        name: {"events": n, "with_place": placed, "placed_and_linked": linked, "with_road": road}
        for name, n, placed, linked, road in rows
    }
