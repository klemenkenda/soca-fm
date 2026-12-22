"""Alerts (plan 11): what the rules opened, newest first.

Every function takes the caller's ``Access``. A caller sees an alert when

- it may see the series and the entity the alert is about (an alert on a restricted series is as
  restricted as its values), and
- the alert is a hazard, or the caller holds the scope ``ops``: system, data and values alerts are
  matters of operation (a feed that went silent, a sensor out of range) and stay with the operators.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .access import Access

Conn = psycopg.Connection[Any]
Row = dict[str, Any]

LEVELS = ("info", "warning", "alarm")

_COLUMNS = """
a.alert_id, a.class, a.level, a.state, r.kind, r.code AS rule, r.label_en, r.label_sl, r.basis, r.basis_url,
a.series_id, a.entity_id, a.subject, a.title, a.text, a.opened_at, a.closed_at, a.peak_value, a.peak_ts,
a.last_value, a.last_ts, a.evidence, a.ack_at,
q.code AS quantity, q.name_en AS quantity_en, q.name_sl AS quantity_sl, coalesce(q.unit, s.unit) AS unit,
s.source_id, e.name AS place, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat
"""
_FROM = """
FROM alert a JOIN rule r ON r.rule_id = a.rule_id
LEFT JOIN series s ON s.series_id = a.series_id
LEFT JOIN quantity q ON q.quantity_id = s.quantity_id
LEFT JOIN entity e ON e.entity_id = a.entity_id
LEFT JOIN LATERAL (SELECT CASE WHEN GeometryType(e.geom) = 'POINT' THEN e.geom ELSE ST_PointOnSurface(e.geom) END AS pt) p
       ON true
"""
_SEEN = "(a.series_id IS NULL OR {series}) AND (a.entity_id IS NULL OR {entity}){hazard}"


def _rows(conn: Conn, query: str, params: dict[str, Any]) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def alerts(
    conn: Conn,
    access: Access,
    *,
    state: str = "open",
    classes: list[str] | None = None,
    min_level: str | None = None,
    rule: str | None = None,
    series: int | None = None,
    entity: int | None = None,
    start: dt.datetime | None = None,
    end: dt.datetime | None = None,
    before: tuple[dt.datetime, int] | None = None,
    limit: int = 100,
    expected: bool = False,
) -> list[Row]:
    """Alerts that opened in ``[start, end)``, newest first. ``state``: ``open`` (open or
    acknowledged), ``closed`` or ``all``. ``before``: (opened_at, id) of the last one of the page
    before. ``expected``: the warnings from forecasts instead of the alerts on what was measured.
    What the caller may not see is left out."""
    where = [
        _SEEN.format(
            series=access.clause("s.access_class", "s.source_id"),
            entity=access.clause("e.access_class"),
            hazard="" if access.has_scope("ops") else " AND a.class = 'hazard'",
        )
    ]
    where.append(f"r.kind {'=' if expected else '<>'} 'forecast_exceedance'")
    params: dict[str, Any] = {"limit": limit}
    if state == "open":
        where.append("a.state <> 'closed'")
    elif state == "closed":
        where.append("a.state = 'closed'")
    if classes:
        where.append("a.class = ANY(%(classes)s)")
        params["classes"] = classes
    if min_level is not None:
        where.append("a.level = ANY(%(levels)s)")
        params["levels"] = list(LEVELS[LEVELS.index(min_level) :])
    for name, value, column in (
        ("rule", rule, "r.code"),
        ("series", series, "a.series_id"),
        ("entity", entity, "a.entity_id"),
    ):
        if value is not None:
            where.append(f"{column} = %({name})s")
            params[name] = value
    if start is not None:
        where.append("a.opened_at >= %(start)s")
        params["start"] = start
    if end is not None:
        where.append("a.opened_at < %(end)s")
        params["end"] = end
    if before is not None:
        where.append("(a.opened_at, a.alert_id) < (%(b_t)s, %(b_id)s)")
        params["b_t"], params["b_id"] = before
    query = f"SELECT {_COLUMNS} {_FROM} WHERE {' AND '.join(where)} ORDER BY a.opened_at DESC, a.alert_id DESC LIMIT %(limit)s"
    return _rows(conn, query, params)


def alert(conn: Conn, access: Access, alert_id: int) -> Row | None:
    """One alert, if the caller may see it; with ``escalated_from_at``, the opening time of the
    alert it rose from (for CAP's ``references``), when the caller may see that one too."""
    seen = _SEEN.format(
        series=access.clause("s.access_class", "s.source_id"),
        entity=access.clause("e.access_class"),
        hazard="" if access.has_scope("ops") else " AND a.class = 'hazard'",
    )
    rows = _rows(conn, f"SELECT {_COLUMNS} {_FROM} WHERE a.alert_id = %(id)s AND {seen}", {"id": alert_id})
    if not rows:
        return None
    found = rows[0]
    lower = (found["evidence"] or {}).get("escalated_from")
    found["escalated_from_at"] = None
    if lower is not None:
        prior = _rows(conn, f"SELECT a.opened_at {_FROM} WHERE a.alert_id = %(id)s AND {seen}", {"id": int(lower)})
        found["escalated_from_at"] = prior[0]["opened_at"] if prior else None
    return found


# The municipality a place lies in is computed, not stored (plan 12 step 3); its region is its parent.
_MUNICIPALITY = """
LEFT JOIN LATERAL (SELECT u.entity_id, u.name, u.parent_id, u.geom FROM entity u
                    WHERE u.type = 'municipality' AND {seen} AND ST_Intersects(u.geom, ST_PointOnSurface(e.geom))
                    ORDER BY u.entity_id LIMIT 1) m ON true
"""
OUTLINE_DEG = 0.001  # about 100 m: a municipality in some 100 points instead of 2,400


def areas_of(conn: Conn, access: Access, entities: list[int], by: str) -> dict[int, tuple[int, str]]:
    """{entity: (id, name) of the municipality or the region (``by``) it lies in}; a place in none,
    such as one abroad, is left out."""
    municipality = _MUNICIPALITY.format(seen=access.clause("u.access_class"))
    if by == "municipality":
        columns, region = "m.entity_id AS area_id, m.name AS area", ""
    else:
        columns = "r.entity_id AS area_id, r.name AS area"
        region = (
            "LEFT JOIN entity r ON r.entity_id = m.parent_id AND r.type = 'statistical_region' "
            f"AND {access.clause('r.access_class')}"
        )
    query = f"SELECT e.entity_id, {columns} FROM entity e {municipality} {region} WHERE e.entity_id = ANY(%(ids)s)"
    rows = _rows(conn, query, {"ids": entities})
    return {r["entity_id"]: (r["area_id"], r["area"]) for r in rows if r["area_id"] is not None}


def outline(conn: Conn, access: Access, entity: int) -> tuple[str, list[list[list[float]]]] | None:
    """The municipality an entity lies in: its name and its simplified outer rings of [lon, lat]."""
    municipality = _MUNICIPALITY.format(seen=access.clause("u.access_class"))
    rows = _rows(
        conn,
        f"SELECT m.name, ST_AsGeoJSON(ST_SimplifyPreserveTopology(m.geom, {OUTLINE_DEG}), 5) AS shape "
        f"FROM entity e {municipality} WHERE e.entity_id = %(id)s AND m.entity_id IS NOT NULL",
        {"id": entity},
    )
    if not rows:
        return None
    shape = json.loads(rows[0]["shape"])
    polygons = {"Polygon": [shape["coordinates"]], "MultiPolygon": shape["coordinates"]}.get(shape["type"], [])
    return rows[0]["name"], [polygon[0] for polygon in polygons]


def series_seen(conn: Conn, access: Access, series_id: int) -> bool:
    """Whether the caller may see the series."""
    clause = access.clause("s.access_class", "s.source_id")
    return bool(_rows(conn, f"SELECT 1 FROM series s WHERE s.series_id = %(id)s AND {clause}", {"id": series_id}))
