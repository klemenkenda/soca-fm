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
from .registry import in_towns

Conn = psycopg.Connection[Any]
Row = dict[str, Any]

LEVELS = ("info", "warning", "alarm")

_COLUMNS = """
a.alert_id, a.class, a.level, a.state, r.kind, r.code AS rule, r.label_en, r.label_sl, r.basis, r.basis_url,
a.series_id, a.entity_id, a.subject, a.title, a.text, a.opened_at, a.closed_at, a.peak_value, a.peak_ts,
a.last_value, a.last_ts, a.evidence, a.ack_at,
q.code AS quantity, q.name_en AS quantity_en, q.name_sl AS quantity_sl, coalesce(q.unit, s.unit) AS unit,
NULLIF(NULLIF(s.meta ->> 'name', s.variable), s.statistic) AS series_name,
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
    municipalities: list[int] | None = None,
    on_data: bool = False,
) -> list[Row]:
    """Alerts that opened in ``[start, end)``, newest first. ``state``: ``open`` (open or
    acknowledged), ``closed`` or ``all``. ``before``: (opened_at, id) of the last one of the page
    before. ``expected``: the warnings from forecasts instead of the alerts on what was measured.
    ``municipalities``: at a place in one of them. ``on_data``: the alerts of the rules on data too, though the caller
    is no operator; only for a portal's own municipality, once it is known that the caller may open it. What the caller may not see is left out."""
    where = [
        _SEEN.format(
            series=access.clause("s.access_class", "s.source_id", "s.entity_id"),
            entity=access.clause("e.access_class", place="e.entity_id"),
            hazard="" if on_data or access.has_scope("ops") else " AND a.class = 'hazard'",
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
    if municipalities is not None:
        where.append(in_towns("e.geom", access))
        params["towns"] = municipalities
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


def seen(conn: Conn, access: Access, alert_ids: list[int]) -> set[int]:
    """Those of the alerts that the caller may see."""
    clause = _SEEN.format(
        series=access.clause("s.access_class", "s.source_id", "s.entity_id"),
        entity=access.clause("e.access_class", place="e.entity_id"),
        hazard="" if access.has_scope("ops") else " AND a.class = 'hazard'",
    )
    rows = _rows(conn, f"SELECT a.alert_id {_FROM} WHERE a.alert_id = ANY(%(ids)s) AND {clause}", {"ids": alert_ids})
    return {r["alert_id"] for r in rows}


def alert(conn: Conn, access: Access, alert_id: int) -> Row | None:
    """One alert, if the caller may see it; with ``escalated_from_at``, the opening time of the
    alert it rose from (for CAP's ``references``), when the caller may see that one too."""
    seen = _SEEN.format(
        series=access.clause("s.access_class", "s.source_id", "s.entity_id"),
        entity=access.clause("e.access_class", place="e.entity_id"),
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


MOST = 5000  # every open alert on missing data there can be: a group must not stop at a page
CROWD = 5  # from this many silent stations of one source and kind they are one line: the fault is there
_ALIVE = dt.timedelta(days=7)  # a station without a value for longer has ended (``rules.evaluate.FORGET``)


def _cause(row: Row) -> str:
    return "gap" if row["kind"] == "gap" else "silent"


def missing(conn: Conn, access: Access) -> tuple[list[Row], list[Row]]:
    """The open alerts on missing data (class ``data``) as one group per station and cause, and above them one per
    source that lost many stations. Alerts are kept per series (D-198): this only puts them together for reading.

    (sources, places). A place: ``entity_id``, ``place``, ``kind``, ``source``, ``cause`` (silent, gap), ``whole``
    (nothing of this source comes from the station any more), ``last_value_at``, ``opened_at``, ``level``, ``state``,
    ``back`` (measurements that came back while others are still missing) and ``alerts``, the rows. A source:
    ``source``, ``kind``, ``silent`` of ``stations``, ``first_at`` and ``last_at`` (last values), ``level``, ``state``,
    ``alerts`` (its own, when the rules speak of the source as a whole) and ``places``, which are not in the second
    list as well."""
    rows = alerts(conn, access, classes=["data"], limit=MOST)
    names = dict(conn.execute("SELECT source_id, name FROM source").fetchall())
    by: dict[tuple[str, str], list[Row]] = {}
    own: dict[str, list[Row]] = {}
    for r in rows:
        if r["subject"].startswith("source:"):
            own.setdefault(r["subject"].split(":", 1)[1], []).append(r)
        else:
            by.setdefault((f"{r['entity_id'] or r['subject']}|{r['source_id']}", _cause(r)), []).append(r)
    ids = sorted({r["entity_id"] for r in rows if r["entity_id"]})
    seen = f"{access.clause('s.access_class', 's.source_id', 's.entity_id')} AND {access.clause('e.access_class', place='e.entity_id')}"
    newest = {
        (r["entity_id"], r["source_id"]): r
        for r in _rows(
            conn,
            f"""SELECT s.entity_id, s.source_id, max(l.ts) AS ts, min(e.attrs->>'kind') AS kind
                  FROM series s JOIN series_latest l USING (series_id) JOIN entity e USING (entity_id)
                 WHERE s.entity_id = ANY(%(ids)s) AND s.kind = 'measured' AND {seen} GROUP BY 1, 2""",
            {"ids": ids},
        )
    }
    ended = _rows(
        conn,
        f"""SELECT a.entity_id, s.source_id, r.kind, a.series_id, max(a.closed_at) AS closed_at
              FROM alert a JOIN rule r USING (rule_id) JOIN series s USING (series_id) JOIN entity e ON e.entity_id = a.entity_id
             WHERE a.class = 'data' AND a.state = 'closed' AND a.entity_id = ANY(%(ids)s) AND {seen} GROUP BY 1, 2, 3, 4""",
        {"ids": ids},
    )
    places = []
    for (_, cause), group in by.items():
        first = group[0]
        station = newest.get((first["entity_id"], first["source_id"]), {})
        said = [(r["evidence"] or {}).get("last_value_at") for r in group]
        last = max((dt.datetime.fromisoformat(t) for t in said if t), default=None)
        opened = min(r["opened_at"] for r in group)
        open_now = {r["series_id"] for r in group}
        back = {
            r["series_id"]
            for r in ended
            if (r["entity_id"], r["source_id"]) == (first["entity_id"], first["source_id"])
            and _cause(r) == cause and r["closed_at"] >= opened and r["series_id"] not in open_now
        }  # fmt: skip
        whole = cause == "silent" and last is not None and station.get("ts") is not None and station["ts"] <= last
        heard = [r["state"] == "acknowledged" for r in group]
        places.append(
            {
                "entity_id": first["entity_id"],
                "place": first["place"],
                "lon": first["lon"],
                "lat": first["lat"],
                "kind": station.get("kind"),
                "source": names.get(first["source_id"]),
                "cause": cause,
                "whole": whole,
                "last_value_at": last,
                "opened_at": opened,
                "level": max((r["level"] for r in group), key=LEVELS.index),
                # of a station that is silent as a whole one more measurement is nothing new
                "state": "acknowledged" if (any(heard) if whole else all(heard)) else "open",
                "back": len(back),
                "alerts": group,
            }
        )
    places.sort(key=lambda p: (p["opened_at"], p["place"] or ""), reverse=True)
    counts = {
        (r["source"], r["kind"]): r["n"]
        for r in _rows(
            conn,
            f"""SELECT o.name AS source, e.attrs->>'kind' AS kind, count(DISTINCT e.entity_id) AS n
                  FROM series s JOIN source o USING (source_id) JOIN series_latest l USING (series_id) JOIN entity e USING (entity_id)
                 WHERE o.name = ANY(%(names)s) AND s.kind = 'measured' AND l.ts > now() - %(alive)s AND {seen} GROUP BY 1, 2""",
            {"names": sorted({p["source"] for p in places if p["source"]} | own.keys()), "alive": _ALIVE},
        )
    }
    sources: list[Row] = []
    taken: set[int] = set()

    def line(source: str, kind: str | None, members: list[Row], alerts_: list[Row]) -> None:
        silent = [p for p in members if p["whole"]]
        lasts = [p["last_value_at"] for p in silent]
        n = sum(n for (s, k), n in counts.items() if s == source and (alerts_ or k == kind))
        parts = [*members, *alerts_]
        taken.update(id(p) for p in members)
        sources.append(
            {
                "source": source,
                "kind": kind,
                "silent": len(silent),
                "stations": max(n, len(silent)),
                "first_at": min(lasts, default=None),
                "last_at": max(lasts, default=None),
                "opened_at": min(p["opened_at"] for p in parts),
                "level": max((p["level"] for p in parts), key=LEVELS.index),
                "state": "acknowledged" if all(p["state"] == "acknowledged" for p in parts) else "open",
                "alerts": alerts_,
                "places": members,
            }
        )

    for source, said_ in own.items():
        line(source, None, [p for p in places if p["source"] == source], said_)
    crowds: dict[tuple[str, str | None], list[Row]] = {}
    for p in places:
        if id(p) not in taken and p["whole"] and p["source"]:
            crowds.setdefault((p["source"], p["kind"]), []).append(p)
    for (source, kind), members in crowds.items():
        if len(members) >= CROWD:
            line(source, kind, members, [])
    return sources, [p for p in places if id(p) not in taken]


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
    clause = access.clause("s.access_class", "s.source_id", "s.entity_id")
    return bool(_rows(conn, f"SELECT 1 FROM series s WHERE s.series_id = %(id)s AND {clause}", {"id": series_id}))
