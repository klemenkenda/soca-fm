"""The indicators that are worked out when they are asked for (``soca_fm/indicators/indicators.csv``).

Each function takes the caller's ``Access`` and gives ``value`` (the headline), ``of`` (what it is out of, or None),
``items`` (the places or sources behind it, the most important first) and ``sources`` (the ids of the sources used).
An item: ``name``, ``value``, and what of these it has: ``of``, ``level`` (info, warning, alarm), ``detail``,
``share`` (0..1, for a bar), ``series_id``, ``entity_id``, ``source_id``, ``lon``, ``lat``, ``ts``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import psycopg
from psycopg.rows import dict_row

from . import system
from .access import Access
from .registry import _POINT

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
TZ = "Europe/Ljubljana"
PM10_LIMIT = 50.0  # ug/m3, the mean of a day
PM10_DAYS = 35  # days a year that may be above it
LAG_MIN = 15  # minutes without a loaded file that are normal
HOURS = 18  # of a day, for its mean to count
LEVEL_OF_STATE = (None, "warning", "warning", "alarm")  # as the rules high_water_1..3


def _rows(conn: Conn, query: str, params: Row | None = None) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def _answer(value: float | None, items: list[Row], of: float | None = None) -> Row:
    return {"value": value, "of": of, "items": items, "sources": {i["source_id"] for i in items if i.get("source_id")}}


# ------------------------------------------------------------------ alerts
def _seen(access: Access) -> str:
    """Of an alert ``a`` with its series ``s`` and entity ``e``: as in ``alerts.alerts``."""
    seen = (
        f"(a.series_id IS NULL OR {access.clause('s.access_class', 's.source_id', 's.entity_id')}) "
        f"AND (a.entity_id IS NULL OR {access.clause('e.access_class', place='e.entity_id')})"
    )
    return seen if access.has_scope("ops") else f"{seen} AND a.class = 'hazard'"


_ALERTS = """
FROM alert a JOIN rule r USING (rule_id) LEFT JOIN series s USING (series_id) LEFT JOIN quantity q USING (quantity_id)
LEFT JOIN source so ON so.source_id = s.source_id LEFT JOIN entity e ON e.entity_id = a.entity_id
"""


def _alerts(conn: Conn, access: Access, columns: str, where: str, rest: str) -> list[Row]:
    """Of the alerts that are open and that the caller may see."""
    query = f"SELECT {columns} {_ALERTS} WHERE a.state <> 'closed' AND {_seen(access)} AND {where} {rest}"
    return _rows(conn, query)


_MEASURED = "a.class = 'hazard' AND r.kind <> 'forecast_exceedance'"
_ONE = "a.title AS name, 1 AS value, a.level, a.series_id, a.entity_id, s.source_id, a.opened_at AS ts"
_WORST = "CASE WHEN bool_or(a.level = 'alarm') THEN 'alarm' ELSE 'warning' END AS level"


def open_alarms(conn: Conn, access: Access) -> Row:
    rows = _alerts(conn, access, _ONE, f"{_MEASURED} AND a.level = 'alarm'", "ORDER BY a.opened_at DESC")
    return _answer(len(rows), rows)


def open_warnings(conn: Conn, access: Access) -> Row:
    rows = _alerts(conn, access, _ONE, f"{_MEASURED} AND a.level = 'warning'", "ORDER BY a.opened_at DESC")
    return _answer(len(rows), rows)


def stations_above_threshold(conn: Conn, access: Access) -> Row:
    rows = _alerts(
        conn,
        access,
        f"q.name_en, q.name_sl, count(DISTINCT a.entity_id) AS value, array_agg(DISTINCT s.source_id) AS ids, {_WORST}",
        f"{_MEASURED} AND a.level IN ('warning', 'alarm') AND a.entity_id IS NOT NULL AND a.series_id IS NOT NULL",
        "GROUP BY 1, 2 ORDER BY 3 DESC, 1",
    )
    sources = {n for r in rows for n in r.pop("ids")}
    return {"value": sum(r["value"] for r in rows), "of": None, "items": rows, "sources": sources}


def data_alerts(conn: Conn, access: Access) -> Row:
    rows = _alerts(
        conn,
        access,
        "coalesce(so.name, '') AS name, r.label_en AS detail_en, r.label_sl AS detail_sl, count(*) AS value, "
        f"{_WORST}, s.source_id, max(a.opened_at) AS ts",
        "a.class IN ('data', 'values')",
        "GROUP BY 1, 2, 3, 6 ORDER BY 4 DESC, 1, 2",
    )
    return _answer(sum(r["value"] for r in rows), rows)


def system_alerts(conn: Conn, access: Access) -> Row:
    order = "ORDER BY a.level = 'alarm' DESC, a.opened_at DESC"
    rows = _alerts(conn, access, _ONE, "a.class = 'system'", order)
    return _answer(len(rows), rows)


# ------------------------------------------------------------------ rivers
def river_state(conn: Conn, access: Access) -> Row:
    rows = _rows(
        conn,
        f"""
        SELECT x.*, (SELECT count(*) FROM jsonb_array_elements_text(x.high) h WHERE x.reading > h::float8) AS value,
               x.reading / nullif((x.high->>0)::float8, 0) AS share
        FROM (
            SELECT e.name, s.series_id, e.entity_id, s.source_id, s.unit, l.ts, l.value AS reading,
                   ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, coalesce(s.meta->'high_water', s.meta->'raw'->'high_water') AS high
            FROM series s JOIN series_latest l USING (series_id) JOIN entity e USING (entity_id)
            JOIN quantity q USING (quantity_id) LEFT JOIN flag f ON f.flag_id = l.flag
            CROSS JOIN LATERAL (SELECT {_POINT.format(g="e.geom")} AS pt) p
            WHERE q.code IN ('discharge', 'water_level') AND s.official AND l.value IS NOT NULL
              AND NOT coalesce(f.masks, false) AND l.ts > now() - interval '6 hours'
              AND {access.clause("s.access_class", "s.source_id", "s.entity_id")} AND {access.clause("e.access_class", place="e.entity_id")}
        ) x
        WHERE jsonb_typeof(x.high) = 'array' AND jsonb_array_length(x.high) = 3
        ORDER BY value DESC, share DESC NULLS LAST, name
        """,
    )
    for r in rows:
        r["of"], r["level"] = 3, LEVEL_OF_STATE[r["value"]]
        del r["high"]
    return _answer(sum(r["value"] > 0 for r in rows), rows, len(rows))


# ------------------------------------------------------------------ air
def aq_exceedance_days(conn: Conn, access: Access) -> Row:
    """The hours of a station may come from two sources (the current feed and the archive): an hour is their mean."""
    rows = _rows(
        conn,
        f"""
        WITH hour AS (
            SELECT s.entity_id, o.ts - CASE s.time_label WHEN 'period_end' THEN interval '1 hour' ELSE interval '0' END AS h,
                   avg(o.value) AS v, array_agg(DISTINCT s.source_id) AS ids
            FROM series s JOIN quantity q USING (quantity_id) JOIN entity e USING (entity_id) JOIN obs o USING (series_id)
            LEFT JOIN flag f ON f.flag_id = o.flag
            WHERE q.code = 'pm10' AND s.official AND s.kind = 'measured' AND s.period = interval '1 hour'
              AND o.ts >= date_trunc('year', now() AT TIME ZONE '{TZ}') AT TIME ZONE '{TZ}' AND o.value IS NOT NULL
              AND NOT coalesce(f.masks, false)
              AND {access.clause("s.access_class", "s.source_id", "s.entity_id")} AND {access.clause("e.access_class", place="e.entity_id")}
            GROUP BY 1, 2
        ), day AS (
            SELECT entity_id, (h AT TIME ZONE '{TZ}')::date AS d, avg(v) AS v FROM hour
            WHERE h >= date_trunc('year', now() AT TIME ZONE '{TZ}') AT TIME ZONE '{TZ}'
            GROUP BY 1, 2 HAVING count(*) >= {HOURS}
        )
        SELECT e.name, e.entity_id, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, t.value, t.of, t.ts, t.value / {PM10_DAYS}.0::float8 AS share,
               CASE WHEN t.value > {PM10_DAYS} THEN 'alarm' END AS level,
               (SELECT array_agg(DISTINCT i) FROM hour, unnest(ids) i WHERE hour.entity_id = e.entity_id) AS ids
        FROM (SELECT entity_id, count(*) FILTER (WHERE v > {PM10_LIMIT}) AS value, count(*) AS of,
                     max(d)::timestamp AT TIME ZONE 'UTC' AS ts FROM day GROUP BY 1) t
        JOIN entity e USING (entity_id) CROSS JOIN LATERAL (SELECT {_POINT.format(g="e.geom")} AS pt) p
        ORDER BY t.value DESC, e.name
        """,
    )
    sources = {n for r in rows for n in r.pop("ids")}
    over = sum(r["value"] > PM10_DAYS for r in rows)
    return {"value": over, "of": len(rows), "items": rows, "sources": sources}


# ------------------------------------------------------------------ what arrives
def _live(conn: Conn, access: Access) -> list[Row]:
    """The series of the sources that the rules of kind ``stale`` watch, with the age of the newest value and the age
    from which it is late: by the pace of the series, as the rules judge it (``rules.engine``). A well that is read
    once a day says so in ``meta.silent_after_h``."""
    return _rows(
        conn,
        f"""
        SELECT x.*, x.age > x.late AS silent FROM (
            SELECT s.series_id, s.key, s.source_id, so.name AS source, e.name AS place, e.entity_id, q.name_en, q.name_sl, l.ts,
                   now() - l.ts - CASE WHEN s.time_label IN ('period_start', 'local_day')
                                       THEN coalesce(s.period, interval '0') ELSE interval '0' END AS age,
                   greatest((r.params->>'value')::float8 * coalesce(s.period, interval '0'),
                            (r.params->>'max_age')::interval,
                            coalesce((s.meta->>'silent_after_h')::float8, 0) * interval '1 hour') AS late
            FROM rule r JOIN source so ON r.selector->'sources' ? so.name JOIN series s ON s.source_id = so.source_id
            JOIN series_latest l USING (series_id) LEFT JOIN entity e USING (entity_id) LEFT JOIN quantity q USING (quantity_id)
            WHERE r.kind = 'stale' AND r.enabled AND s.kind = 'measured' AND l.ts > now() - interval '30 days'
              AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
              AND (e.entity_id IS NULL OR {access.clause("e.access_class", place="e.entity_id")})
        ) x
        """,
    )


def feed_health(conn: Conn, access: Access) -> Row:
    rows = _live(conn, access)
    items = []
    for name in sorted({r["source"] for r in rows}):
        own = [r for r in rows if r["source"] == name]
        good = sum(not r["silent"] for r in own)
        items.append({"name": name, "source_id": own[0]["source_id"], "value": 100 * good / len(own), "share": good / len(own),
                      "detail": f"{good} / {len(own)}", "ts": max(r["ts"] for r in own)})  # fmt: skip
    items.sort(key=lambda i: i["value"])
    return _answer(100 * sum(not r["silent"] for r in rows) / len(rows) if rows else None, items, 100)


def silent_series(conn: Conn, access: Access) -> Row:
    late = sorted((r for r in _live(conn, access) if r["silent"]), key=lambda r: r["ts"])
    items = [
        {"name": r["place"] or r["key"], "detail_en": r["name_en"], "detail_sl": r["name_sl"], "series_id": r["series_id"],
         "entity_id": r["entity_id"], "source_id": r["source_id"], "value": r["age"].total_seconds() / 3600, "ts": r["ts"]}
        for r in late
    ]  # fmt: skip
    return _answer(items[0]["value"] if items else 0, items)


def loader_lag(conn: Conn, access: Access) -> Row:
    state = system.loader_state(conn)
    minutes = None if state["lag_s"] is None else state["lag_s"] / 60
    return {**_answer(minutes, []), "level": "warning" if minutes is not None and minutes > LAG_MIN else None}


def rows_loaded(conn: Conn, access: Access) -> Row:
    rows = _rows(
        conn,
        f"""
        SELECT so.name, so.source_id, coalesce(sum(i.rows_loaded), 0)::bigint AS value, max(i.loaded_at) AS ts,
               CASE WHEN count(*) FILTER (WHERE i.status = 'failed') > 0 THEN 'warning' END AS level,
               count(*) FILTER (WHERE i.status = 'failed') || ' / ' || count(*) AS detail
        FROM ingest_file i JOIN source so USING (source_id)
        WHERE i.loaded_at > now() - interval '24 hours' AND {access.clause("so.access_class", "so.source_id")}
        GROUP BY 1, 2 ORDER BY 3 DESC, 1
        """,
    )
    return _answer(sum(r["value"] for r in rows), rows)


VALUES: dict[str, Callable[[Conn, Access], Row]] = {
    f.__name__: f
    for f in (
        open_alarms, open_warnings, stations_above_threshold, river_state, aq_exceedance_days, feed_health, data_alerts,
        silent_series, system_alerts, loader_lag, rows_loaded,
    )
}  # fmt: skip
