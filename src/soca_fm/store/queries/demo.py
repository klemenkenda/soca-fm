"""One busy day of the past, for the situation board to show as it would have looked (D-165).

Only reading, and only what the store holds: the events that the board draws, from a day before (it looks back that
far), and the gauges whose daily mean lay above a high-water level. Only daily values of the rivers are kept from
before November 2026, so nothing here says at what hour a river passed its level. ARSO's official warnings of those
days are not held, and nothing stands in for them.

Interventions are restricted: whoever may not see them gets no day at all (``days`` is empty, ``day`` is None).
"""

from __future__ import annotations

import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row

from .access import Access
from .indicators import LEVEL_OF_STATE

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
ZONE = ZoneInfo("Europe/Ljubljana")
# the busiest day of 112 in the store by far, the floods; the next has less than half of its interventions
DAYS = (dt.date(2023, 8, 4),)
# What our own model would have said by that day: D-104's replay of ``river_mix`` at 50 %, by the daily mean of the flow.
# Series, the day the forecast was made, the day it expected the level to be passed, how probable, its median, the level.
# The replay is no part of the store. Five more gauges were warned only on 5 August, and 47 of 56 never
WARNED: dict[dt.date, tuple[tuple[str, dt.date, dt.date, float, float, float], ...]] = {
    dt.date(2023, 8, 4): (
        ("arso:hydro:surface:2640:discharge_m3s:daily", dt.date(2023, 8, 3), dt.date(2023, 8, 5), 0.552, 49.7, 47.0),
        ("arso:hydro:surface:2880:discharge_m3s:daily", dt.date(2023, 8, 4), dt.date(2023, 8, 5), 0.543, 37.2, 35.0),
        ("arso:hydro:surface:7110:discharge_m3s:daily", dt.date(2023, 8, 4), dt.date(2023, 8, 6), 0.578, 192.3, 180.0),
        ("arso:hydro:surface:7308:discharge_m3s:daily", dt.date(2023, 8, 4), dt.date(2023, 8, 5), 0.522, 7.2, 7.0),
    )
}
# a forecast of the day itself needs the weather model's run of midnight UTC, which is out about eight hours later
_MORNING = 10 * 60
_LEAST = 100  # fewer interventions than this are not a day to show

_INTERVENTION = "e.type IN (SELECT code FROM event_type WHERE code = 'intervention' OR parent = 'intervention')"
# besides interventions, what the board draws (KIND_OF in web/src/components/board/marks.ts). Not the accidents in the
# records of the police: they come months later, and no board has them on the day
_OTHERS = ("reported_accident", "closure", "earthquake")


def _bounds(day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    start = dt.datetime.combine(day, dt.time(), ZONE)
    return start, dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), ZONE)


def _rows(conn: Conn, query: str, params: dict[str, Any]) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def days(conn: Conn, access: Access) -> list[dt.date]:
    """The days this caller may play: those with interventions that the caller sees."""
    found = []
    for day in DAYS:
        start, end = _bounds(day)
        n = _rows(
            conn,
            f"SELECT count(*) AS n FROM event e WHERE {_INTERVENTION} AND e.t_start >= %(a)s AND e.t_start < %(b)s "
            f"AND {access.clause('e.access_class', 'e.source_id', event='e')}",
            {"a": start, "b": end},
        )[0]["n"]
        if n >= _LEAST:
            found.append(day)
    return found


def day(conn: Conn, access: Access, asked: dt.date) -> tuple[Row, list[int]] | None:
    """The day and the ids of the sources it was made from; None when there is no such day for this caller."""
    if asked not in days(conn, access):
        return None
    start, end = _bounds(asked)
    span = {"a": start, "b": end, "before": start - dt.timedelta(days=1), "day": asked, "others": list(_OTHERS)}
    sources: set[int] = set()

    # by column: thousands of rows with the same few names would be ten times as large
    events: dict[str, list[Any]] = {k: [] for k in ("type", "minute", "entity_id", "lon", "lat", "magnitude")}
    types: list[str] = []
    for r in _rows(
        conn,
        f"""
        SELECT e.type, e.source_id, floor(extract(epoch FROM e.t_start - %(a)s) / 60)::int AS minute, e.entity_id,
               round(ST_X(p.pt)::numeric, 4)::float AS lon, round(ST_Y(p.pt)::numeric, 4)::float AS lat, e.magnitude
          FROM event e CROSS JOIN LATERAL (SELECT ST_PointOnSurface(e.geom) AS pt) p
         WHERE ({_INTERVENTION} OR e.type = ANY(%(others)s)) AND e.t_start >= %(before)s AND e.t_start < %(b)s
           AND {access.clause("e.access_class", "e.source_id", event="e")}
         ORDER BY e.t_start, e.event_id
        """,
        span,
    ):
        sources.add(r.pop("source_id"))
        if r["type"] not in types:
            types.append(r["type"])
        r["type"] = types.index(r["type"])
        for k, column in events.items():
            column.append(r[k])

    # A daily mean above a level says for sure that the level was passed that day; a short peak is missed. The levels
    # are published with the live series of a gauge and hold for its daily means too, as in ``rules.engine.catalogue``.
    gauges: dict[int, Row] = {}
    for r in _rows(
        conn,
        f"""
        WITH high AS (
          SELECT DISTINCT ON (entity_id, quantity_id) entity_id, quantity_id,
                 coalesce(meta->'high_water', meta->'raw'->'high_water') AS levels
            FROM series WHERE jsonb_typeof(coalesce(meta->'high_water', meta->'raw'->'high_water')) = 'array'
           ORDER BY entity_id, quantity_id, series_id)
        SELECT s.entity_id, s.source_id, e.name AS place, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, q.code AS quantity,
               s.unit, o.value, h.levels
          FROM series s JOIN high h USING (entity_id, quantity_id) JOIN quantity q USING (quantity_id)
          JOIN entity e USING (entity_id) CROSS JOIN LATERAL (SELECT ST_PointOnSurface(e.geom) AS pt) p
          JOIN obs o ON o.series_id = s.series_id LEFT JOIN flag f ON f.flag_id = o.flag
         WHERE q.code IN ('discharge', 'water_level') AND s.statistic = 'mean' AND s.period = interval '1 day'
           AND s.time_label = 'local_day' AND s.official AND o.ts = (%(day)s::date::timestamp AT TIME ZONE 'UTC')
           AND NOT coalesce(f.masks, false) AND p.pt IS NOT NULL
           AND {access.clause("s.access_class", "s.source_id", "s.entity_id")} AND {access.clause("e.access_class", place="e.entity_id")}
         ORDER BY s.entity_id, q.code
        """,
        span,
    ):
        levels = [float(v) for v in r.pop("levels") if v is not None]
        passed = sum(r["value"] > v for v in levels)
        if not passed or passed <= gauges.get(r["entity_id"], {"passed": 0})["passed"]:
            continue
        sources.add(r.pop("source_id"))
        gauges[r["entity_id"]] = {
            **r,
            "passed": passed,
            "level": LEVEL_OF_STATE[passed],
            "threshold": levels[passed - 1],
        }

    warned = {w[0]: w[1:] for w in WARNED.get(asked, ())}
    expected: list[Row] = []
    for r in _rows(
        conn,
        f"""
        SELECT s.key, s.entity_id, s.source_id, e.name AS place, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, q.code AS quantity,
               s.unit
          FROM series s JOIN quantity q USING (quantity_id) JOIN entity e USING (entity_id)
         CROSS JOIN LATERAL (SELECT ST_PointOnSurface(e.geom) AS pt) p
         WHERE s.key = ANY(%(keys)s) AND p.pt IS NOT NULL
           AND {access.clause("s.access_class", "s.source_id", "s.entity_id")} AND {access.clause("e.access_class", place="e.entity_id")}
        """,
        {"keys": list(warned)},
    ):
        sources.add(r.pop("source_id"))
        issued, day_, probability, median, threshold = warned[r.pop("key")]
        expected.append(
            {
                **r,
                "minute": 0 if issued < asked else _MORNING,
                "issued": issued,
                "expected_day": day_,
                "probability": probability,
                "median": median,
                "threshold": threshold,
            }
        )

    return {
        "day": asked,
        "start": start,
        "end": end,
        "types": types,
        "events": events,
        "gauges": sorted(gauges.values(), key=lambda r: (-r["passed"], r["place"])),
        "expected": sorted(expected, key=lambda r: (r["expected_day"], r["place"])),
    }, sorted(sources)
