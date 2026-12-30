"""Events (plan 10): things that happened at a time and a place, newest first.

Every function takes the caller's ``Access``: an event carries the class of its source, so a
caller sees the restricted events (112 interventions, NAP road events) only of the sources granted
to them.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .access import Access
from .registry import Box, in_towns

Conn = psycopg.Connection[Any]
Row = dict[str, Any]

_COLUMNS = """
e.event_id, e.type, so.name AS source, e.source_id, e.ext_id, e.t_start, e.t_end,
ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, e.geom_quality, e.entity_id, e.severity, e.magnitude, e.attrs,
e.first_seen, e.last_seen
"""
_POINT = "CASE WHEN GeometryType(e.geom) = 'POINT' THEN e.geom ELSE ST_PointOnSurface(e.geom) END"
_FROM = f"FROM event e JOIN source so ON so.source_id = e.source_id CROSS JOIN LATERAL (SELECT {_POINT} AS pt) p"


def _rows(conn: Conn, query: str, params: dict[str, Any]) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def types(conn: Conn) -> list[Row]:
    """The vocabulary of event types, parents before their children. It has no class."""
    return _rows(
        conn,
        "SELECT code, parent, name_en, name_sl, severity_scale FROM event_type ORDER BY coalesce(parent, code), parent IS NOT NULL, code",
        {},
    )


def with_children(conn: Conn, codes: list[str]) -> list[str] | None:
    """The types named and the types below them; None when one of them is not a type."""
    rows = conn.execute(
        "SELECT code, parent FROM event_type WHERE code = ANY(%(c)s) OR parent = ANY(%(c)s)", {"c": codes}
    ).fetchall()
    found = {code for code, _ in rows}
    return sorted(found) if found >= set(codes) else None


LASTING = ("road_event", "roadworks", "grid_outage", "power_cut", "official_warning")  # with the types below them
INTERVENTION_FOR = dt.timedelta(hours=6)  # nobody says when an intervention ends: as long as the board shows it
SEEN = dt.timedelta(days=1)  # without an end ahead, a thing goes on only while its source still lists it

# Going on at ``now``: its end is ahead; or it has none, or a planned one that is past, and is still listed.
_NOW = """e.t_start <= %(now)s AND CASE
  WHEN e.type = ANY(%(lasting)s) THEN e.t_end > %(now)s
    OR (e.last_seen > %(seen)s AND (e.attrs @> '{"open": true}' OR (e.t_end IS NULL AND NOT e.attrs @> '{"open": false}')))
  WHEN e.type = ANY(%(brief)s) THEN e.t_end IS NULL AND e.t_start > %(brief_since)s
  ELSE false END"""
# The same as a list of its own, made before anything is sorted. In one statement with the order and the limit, a caller
# who may see little of it made the planner walk through all events by their start.
_LIVE = f"""WITH live AS MATERIALIZED (
  SELECT e.* FROM event e WHERE e.type = ANY(%(lasting)s) AND {_NOW}
  UNION ALL
  SELECT e.* FROM event e WHERE e.type = ANY(%(brief)s) AND e.t_start > %(brief_since)s AND {_NOW})"""
# A row of the 112 live list that is another one's double. The report has the same incidents under other ids and fills up
# over about a week, so a row counts until its incident is there: the same start and municipality. Its kind may differ, and
# then the report's holds, which may be help to ill people. The live list itself repeats an incident with a corrected
# start: the same time of report and municipality; then the row seen last counts. The hours around only bound the search:
# such a correction was at most 19 minutes so far. "+ 0" keeps the index of the entity out: it would read all the events
# that a town ever had, for every row.
_LIVE_ROW = """starts_with({0}.type, 'intervention') AND {0}.attrs @> '{{"live": true}}'"""
_INCIDENT = f"""{_LIVE_ROW.format("e")} AND EXISTS (
  SELECT 1 FROM event o WHERE o.source_id = e.source_id AND {_LIVE_ROW.format("o")}
    AND o.t_start BETWEEN e.t_start - interval '3 hours' AND e.t_start + interval '3 hours'
    AND (o.event_id = e.event_id OR (o.attrs->>'reported' = e.attrs->>'reported' AND o.entity_id + 0 = e.entity_id))"""
_REPORTED = """EXISTS (
      SELECT 1 FROM event r WHERE r.source_id = o.source_id AND r.t_start = o.t_start AND r.entity_id = o.entity_id
        AND starts_with(r.type, 'intervention') AND NOT r.attrs @> '{"live": true}'"""
_DOUBLE = f"({_INCIDENT} AND ((o.last_seen, o.event_id) > (e.last_seen, e.event_id) OR {_REPORTED}))))"
# A row of the live list under another kind, of an incident that the report calls help to ill people: it has no place on
# any map, whoever asks.
_ILL = f"({_INCIDENT} AND {_REPORTED} AND r.type = 'intervention_medical')))"
_PHASE = {"coming": "e.t_start > %(now)s", "over": f"e.t_start <= %(now)s AND ({_NOW}) IS NOT TRUE"}


def events(
    conn: Conn,
    access: Access,
    *,
    types: list[str] | None = None,
    start: dt.datetime | None = None,
    end: dt.datetime | None = None,
    ends_after: dt.datetime | None = None,
    bbox: Box | None = None,
    source: str | None = None,
    entity: int | None = None,
    municipalities: list[int] | None = None,
    min_severity: int | None = None,
    open: bool | None = None,
    phase: str | None = None,
    now: dt.datetime | None = None,
    before: tuple[dt.datetime, int] | None = None,
    limit: int = 100,
    geometry: bool = False,
    once: bool = False,
) -> list[Row]:
    """Events that began in ``[start, end)``, newest first. ``types``: exactly these codes (see
    ``with_children``). ``ends_after``: only those with an end, and that later than this. ``open``: only those a polled feed still lists (or no longer lists).
    ``phase``: "now", "coming" or "over", as seen at ``now``; what is coming is in the order of its start, the nearest first.
    ``before``: the (start, id) of the last event of the page before. ``geometry``: also the
    geometry as GeoJSON text. ``municipalities``: in one of them, by the event's own place; one without a place by the
    municipality it names, or by where the thing lies that it is tied to. ``once``: an intervention that the live list and
    the report have comes from the report only."""
    where = [access.clause("e.access_class", "e.source_id", event="e")]
    params: dict[str, Any] = {"limit": limit}
    if types is not None:
        where.append("e.type = ANY(%(types)s)")
        params["types"] = types
    if start is not None:
        where.append("e.t_start >= %(start)s")
        params["start"] = start
    if end is not None:
        where.append("e.t_start < %(end)s")
        params["end"] = end
    if ends_after is not None:
        where.append("e.t_end > %(ends_after)s")
        params["ends_after"] = ends_after
    if bbox is not None:
        where.append("e.geom && ST_MakeEnvelope(%(w)s, %(s)s, %(e)s, %(n)s, 4326)")
        params.update(zip("wsen", bbox, strict=True))
    if source is not None:
        where.append("so.name = %(source)s")
        params["source"] = source
    if entity is not None:
        where.append("e.entity_id = %(entity)s")
        params["entity"] = entity
    if municipalities is not None:
        where.append(_in_towns(access))
        params["towns"] = municipalities
    if min_severity is not None:
        where.append("e.severity >= %(min_severity)s")
        params["min_severity"] = min_severity
    if open is not None:
        where.append("""e.attrs @> '{"open": true}'""" if open else """e.attrs @> '{"open": false}'""")
    if once:
        where.append(f"NOT {_DOUBLE}")
    down = phase != "coming"
    if phase is not None:
        at = now or dt.datetime.now(dt.UTC)
        roots = "SELECT array_agg(code) FROM event_type WHERE coalesce(parent, code) = ANY(%s)"
        lasting, brief = (conn.execute(roots, [r]).fetchone()[0] or [] for r in (list(LASTING), ["intervention"]))  # type: ignore[index]
        if phase != "now":
            where.append(f"({_PHASE[phase]})")
        params |= {
            "now": at,
            "seen": at - SEEN,
            "lasting": lasting,
            "brief": brief,
            "brief_since": at - INTERVENTION_FOR,
        }
    if before is not None:
        where.append(f"(e.t_start, e.event_id) {'<' if down else '>'} (%(before_t)s, %(before_id)s)")
        params["before_t"], params["before_id"] = before
    live = phase == "now"
    query = f"""
        {_LIVE if live else ""}
        SELECT {_COLUMNS}{", ST_AsGeoJSON(e.geom, 6) AS geometry" if geometry else ""}
        {_FROM.replace("FROM event e", "FROM live e") if live else _FROM}
        WHERE {" AND ".join(where)}
        ORDER BY e.t_start {"DESC" if down else "ASC"}, e.event_id {"DESC" if down else "ASC"} LIMIT %(limit)s
    """
    return _rows(conn, query, params)


def event(conn: Conn, access: Access, event_id: int) -> Row | None:
    """One event with its geometry, or None: not there, or not for this caller."""
    found = _rows(
        conn,
        f"""
        SELECT {_COLUMNS}, ST_AsGeoJSON(e.geom, 6) AS geometry {_FROM}
        WHERE e.event_id = %(id)s AND {access.clause("e.access_class", "e.source_id", event="e")}
        """,
        {"id": event_id},
    )
    return found[0] if found else None


CELL_DEG = 0.05  # the grid of the density map: about 4 km by 5.5 km in Slovenia


def _in_towns(access: Access) -> str:
    """The condition that an event ``e`` is in one of the municipalities ``%(towns)s``: by its own place; one without a
    place by the municipality it names, or by where the thing lies that it is tied to. An official warning is for a whole
    region: it counts where the region holds the middle of a municipality, not where it only touches one."""
    middle = (
        "(NOT starts_with(e.type, 'warning_') OR ST_Dimension(e.geom) < 2 OR EXISTS (SELECT 1 FROM entity w "
        "WHERE w.entity_id = ANY(%(towns)s) AND w.type = 'municipality' "
        f"AND {access.clause('w.access_class', place='w.entity_id')} AND ST_Covers(e.geom, ST_Centroid(w.geom))))"
    )
    return (
        f"(({in_towns('e.geom', access)} AND {middle}) OR (e.geom IS NULL AND (e.entity_id = ANY(%(towns)s) OR e.entity_id IN "
        f"(SELECT x.entity_id FROM entity x WHERE x.type <> 'municipality' AND {access.clause('x.access_class', place='x.entity_id')} "
        f"AND {in_towns('x.geom', access)}))))"
    )


def by_source(conn: Conn, access: Access, municipalities: list[int], start: dt.datetime, now: dt.datetime) -> list[Row]:
    """Per source and type the events in these municipalities that began in ``[start, now]``: how many, and the last."""
    return _rows(
        conn,
        f"""SELECT e.source_id, y.name_en, y.name_sl, count(*)::int AS n, max(e.t_start) AS last_ts
              FROM event e JOIN event_type y ON y.code = e.type
             WHERE {access.clause("e.access_class", "e.source_id", event="e")} AND e.t_start BETWEEN %(start)s AND %(now)s
               AND {_in_towns(access)} GROUP BY 1, 2, 3 ORDER BY 1, n DESC, 2""",
        {"towns": municipalities, "start": start, "now": now},
    )


def summary(
    conn: Conn,
    access: Access,
    *,
    start: dt.datetime,
    end: dt.datetime,
    municipalities: list[int] | None = None,
    once: bool = False,
) -> dict[str, Any]:
    """How many events began in ``[start, end)``: per type and hour, and per type and cell of a
    ``CELL_DEG`` grid (the cell's south-west corner). Polygons count at a point on their surface. With the sources they are from.
    ``municipalities``: only those in one of them. ``once``: as in ``events``."""
    clause = access.clause("e.access_class", "e.source_id", event="e")
    if municipalities is not None:
        clause += f" AND {_in_towns(access)}"
    if once:
        clause += f" AND NOT {_DOUBLE}"
    params = {"towns": municipalities, "start": start, "end": end, "cell": CELL_DEG}
    by_hour = _rows(
        conn,
        f"""
        SELECT e.type, date_trunc('hour', e.t_start) AS hour, count(*) AS n,
               max(e.magnitude) FILTER (WHERE e.type = 'earthquake') AS magnitude,
               array_agg(DISTINCT e.source_id) AS sources
        FROM event e
        WHERE {clause} AND e.t_start >= %(start)s AND e.t_start < %(end)s
        GROUP BY 1, 2 ORDER BY 2, 1
        """,
        params,
    )
    cells = _rows(
        conn,
        f"""
        SELECT e.type, floor(ST_X(p.pt) / %(cell)s) * %(cell)s AS lon, floor(ST_Y(p.pt) / %(cell)s) * %(cell)s AS lat,
               count(*) AS n, max(e.magnitude) FILTER (WHERE e.type = 'earthquake') AS magnitude
        FROM event e CROSS JOIN LATERAL (SELECT {_POINT} AS pt) p
        WHERE {clause} AND e.t_start >= %(start)s AND e.t_start < %(end)s AND e.geom IS NOT NULL
          AND NOT {_ILL}
        GROUP BY 1, 2, 3
        """,
        params,
    )
    sources = {s for row in by_hour for s in row.pop("sources")}
    return {"by_hour": by_hour, "cells": cells, "sources": sources}


def counts(
    conn: Conn, access: Access, *, types: list[str] | None, start: dt.datetime, end: dt.datetime, within: int | None
) -> list[Row]:
    """How many events began in ``[start, end)``: per type, source and day in Slovenia. ``types``: exactly these.
    ``within``: only those that touch the geometry of this entity, if the caller sees it."""
    where = [access.clause("e.access_class", "e.source_id", event="e"), "e.t_start >= %(start)s", "e.t_start < %(end)s"]
    if types is not None:
        where.append("e.type = ANY(%(types)s)")
    if within is not None:
        where.append(
            "ST_Intersects(e.geom, (SELECT o.geom FROM entity o "
            f"WHERE o.entity_id = %(within)s AND {access.clause('o.access_class')}))"
        )
    return _rows(
        conn,
        f"""SELECT e.type, e.source_id, (e.t_start AT TIME ZONE 'Europe/Ljubljana')::date AS day, count(*) AS n
            FROM event e WHERE {" AND ".join(where)} GROUP BY 1, 2, 3 ORDER BY 3, 1, 2""",
        {"types": types, "start": start, "end": end, "within": within},
    )


DENSITY_DEG = 0.025  # cells of the map over longer periods: about 2 km by 2.8 km
AREA = (12.8, 45.0, 17.2, 47.2)  # Slovenia and its surroundings; an earthquake file reaches farther


def newest(conn: Conn, access: Access, types: list[str]) -> dt.datetime | None:
    """When the newest event of these types began: the police publish their accidents months later."""
    clause = access.clause("e.access_class", "e.source_id", event="e")
    row = conn.execute(
        f"SELECT max(e.t_start) FROM event e WHERE {clause} AND e.type = ANY(%(types)s) AND e.t_start <= now()",
        {"types": types},
    ).fetchone()
    return row[0] if row else None


def density(
    conn: Conn,
    access: Access,
    *,
    types: list[str],
    start: dt.datetime | None,
    end: dt.datetime,
    min_severity: int | None = None,
    municipalities: list[int] | None = None,
    once: bool = False,
) -> dict[str, Any]:
    """Events of these types in ``[start, end]`` per cell of a ``DENSITY_DEG`` grid around Slovenia, how
    many there were in all, how many of them have no place, and the sources they are from.
    ``municipalities``: only those in one of them. ``once``: as in ``events``."""
    where = [
        access.clause("e.access_class", "e.source_id", event="e"),
        "e.type = ANY(%(types)s)",
        "e.t_start <= %(end)s",
    ]
    if start is not None:
        where.append("e.t_start > %(start)s")
    if min_severity is not None:
        where.append("e.severity >= %(min_severity)s")
    if municipalities is not None:
        where.append(_in_towns(access))
    if once:
        where.append(f"NOT {_DOUBLE}")
    w, s, e, n = AREA
    params = {
        "towns": municipalities,
        "types": types, "start": start, "end": end, "min_severity": min_severity, "cell": DENSITY_DEG,
        "w": w, "s": s, "e": e, "n": n,
    }  # fmt: skip
    rows = _rows(
        conn,
        f"""
        SELECT floor(ST_X(p.pt) / %(cell)s)::int AS x, floor(ST_Y(p.pt) / %(cell)s)::int AS y, e.source_id,
               count(*) AS n, min(e.t_start) AS first,
               max(e.magnitude) FILTER (WHERE e.type = 'earthquake') AS magnitude
        FROM event e CROSS JOIN LATERAL (SELECT CASE WHEN e.geom IS NOT NULL AND NOT {_ILL} THEN {_POINT} END AS pt) p
        WHERE {" AND ".join(where)}
          AND (e.geom IS NULL OR e.geom && ST_MakeEnvelope(%(w)s, %(s)s, %(e)s, %(n)s, 4326))
        GROUP BY 1, 2, 3
        """,
        params,
    )
    cells: dict[tuple[int, int], int] = {}
    strongest: dict[tuple[int, int], float] = {}
    for r in rows:
        if r["x"] is not None:
            cells[r["x"], r["y"]] = cells.get((r["x"], r["y"]), 0) + r["n"]
            if r["magnitude"] is not None:
                strongest[r["x"], r["y"]] = max(strongest.get((r["x"], r["y"]), -9.0), r["magnitude"])
    return {
        "n": sum(r["n"] for r in rows),
        "unplaced": sum(r["n"] for r in rows if r["x"] is None),
        "first": min((r["first"] for r in rows), default=None),
        "sources": {r["source_id"] for r in rows},
        "cells": [
            {
                "lon": round(x * DENSITY_DEG, 3),
                "lat": round(y * DENSITY_DEG, 3),
                "n": c,
                "magnitude": strongest.get((x, y)),
            }
            for (x, y), c in sorted(cells.items())
        ],
    }


__all__ = [
    "AREA",
    "CELL_DEG",
    "DENSITY_DEG",
    "density",
    "event",
    "events",
    "newest",
    "summary",
    "types",
    "with_children",
]
