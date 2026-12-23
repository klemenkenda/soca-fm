"""One busy day of the past for the demonstration on the situation board (D-165).

Only reading, and only what the store holds: the interventions of 112 by municipality and ten minutes, the rain by
half hours, and the rivers whose daily mean lay above a high-water level. Only daily values of the rivers are kept
from before November 2026, so nothing here says at what hour a river passed its level. ARSO's official warnings and
the lightning of those days are not held, and nothing stands in for them.

Interventions are restricted: whoever may not see them gets no day at all (``days`` is empty, ``day`` is None).
"""

from __future__ import annotations

import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row

from .access import Access

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
ZONE = ZoneInfo("Europe/Ljubljana")
STEP_MIN = 10
# the busiest day of 112 in the store by far: 5,793 interventions, the next has 2,626 (2023-07-19)
DAYS = {"flood-2023": dt.date(2023, 8, 4)}
# Kredarica: its half hours of that day add up to 164 mm, its daily total is 108 mm
WITHOUT_RAIN = {"flood-2023": ["arso:meteo:halfhourly:1820:padavine"]}
_LEAST = 100  # fewer interventions than this are not a day to show

_INTERVENTION = "e.type IN (SELECT code FROM event_type WHERE code = 'intervention' OR parent = 'intervention')"


def _bounds(day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    start = dt.datetime.combine(day, dt.time(), ZONE)
    return start, dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), ZONE)


def _rows(conn: Conn, query: str, params: dict[str, Any]) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def days(conn: Conn, access: Access) -> list[Row]:
    """The days this caller may play: those with interventions that the caller sees."""
    found = []
    for code, day in DAYS.items():
        start, end = _bounds(day)
        n = _rows(
            conn,
            f"SELECT count(*) AS n FROM event e WHERE {_INTERVENTION} AND e.t_start >= %(a)s AND e.t_start < %(b)s "
            f"AND {access.clause('e.access_class', 'e.source_id')}",
            {"a": start, "b": end},
        )[0]["n"]
        if n >= _LEAST:
            found.append({"code": code, "day": day, "interventions": n})
    return found


def day(conn: Conn, access: Access, code: str) -> tuple[Row, list[int]] | None:
    """The day and the ids of the sources it was made from; None when there is no such day for this caller."""
    known = next((d for d in days(conn, access) if d["code"] == code), None)
    if known is None:
        return None
    start, end = _bounds(known["day"])
    span = {"a": start, "b": end, "step": STEP_MIN * 60, "day": known["day"], "without": WITHOUT_RAIN.get(code, [])}
    seen = access.clause("e.access_class", "e.source_id")
    sources: set[int] = set()

    counts = _rows(
        conn,
        f"""
        SELECT e.entity_id, m.name, floor(extract(epoch FROM e.t_start - %(a)s) / %(step)s)::int AS slot,
               count(*) AS n, array_agg(DISTINCT e.source_id) AS sources
          FROM event e LEFT JOIN entity m ON m.entity_id = e.entity_id AND {access.clause("m.access_class")}
         WHERE {_INTERVENTION} AND e.t_start >= %(a)s AND e.t_start < %(b)s AND {seen}
         GROUP BY 1, 2, 3 ORDER BY 1, 3
        """,
        span,
    )
    places: dict[int | None, Row] = {}
    for r in counts:
        sources.update(r["sources"])
        of = places.setdefault(r["entity_id"], {"municipality_id": r["entity_id"], "name": r["name"], "counts": []})
        of["counts"].append([r["slot"], r["n"]])

    year = {"a": _bounds(dt.date(known["day"].year, 1, 1))[0], "b": _bounds(dt.date(known["day"].year, 12, 31))[1]}
    middle = _rows(
        conn,
        f"""
        SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY n) AS n FROM (
          SELECT count(*) AS n FROM event e WHERE {_INTERVENTION} AND e.t_start >= %(a)s AND e.t_start < %(b)s AND {seen}
           GROUP BY (e.t_start AT TIME ZONE 'Europe/Ljubljana')::date) d
        """,
        year,
    )[0]["n"]

    # a half-hour sum carries the time at which it was read: it belongs to the half hour before
    series = access.clause("s.access_class", "s.source_id")
    rain: dict[int, Row] = {}
    for r in _rows(
        conn,
        f"""
        SELECT s.series_id, s.source_id, e.name, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, o.value,
               round(extract(epoch FROM o.ts - %(a)s) / 1800)::int - 1 AS slot
          FROM series s JOIN quantity q USING (quantity_id) JOIN entity e USING (entity_id)
          CROSS JOIN LATERAL (SELECT ST_PointOnSurface(e.geom) AS pt) p
          JOIN obs o ON o.series_id = s.series_id LEFT JOIN flag f ON f.flag_id = o.flag
         WHERE q.code = 'precipitation' AND s.statistic = 'sum' AND s.key LIKE 'arso:meteo:halfhourly:%%'
           AND s.key <> ALL(%(without)s)
           AND o.ts > %(a)s AND o.ts <= %(b)s AND NOT coalesce(f.masks, false) AND p.pt IS NOT NULL AND {series}
         ORDER BY 1, o.ts
        """,
        span,
    ):
        sources.add(r["source_id"])
        at = rain.setdefault(
            r["series_id"], {"name": r["name"], "lon": r["lon"], "lat": r["lat"], "mm": [None] * 48}
        )  # fmt: skip
        at["mm"][r["slot"]] = r["value"]

    # A daily mean above a level says for sure that the level was passed that day; a short peak is missed. The levels
    # are published with the live series of a gauge and hold for its daily means too, as in ``rules.engine.catalogue``.
    rivers: dict[int, Row] = {}
    for r in _rows(
        conn,
        f"""
        WITH high AS (
          SELECT DISTINCT ON (entity_id, quantity_id) entity_id, quantity_id,
                 coalesce(meta->'high_water', meta->'raw'->'high_water') AS levels
            FROM series WHERE jsonb_typeof(coalesce(meta->'high_water', meta->'raw'->'high_water')) = 'array'
           ORDER BY entity_id, quantity_id, series_id)
        SELECT s.entity_id, s.source_id, e.name, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, q.code AS quantity, s.unit,
               o.value, h.levels
          FROM series s JOIN high h USING (entity_id, quantity_id) JOIN quantity q USING (quantity_id)
          JOIN entity e USING (entity_id) CROSS JOIN LATERAL (SELECT ST_PointOnSurface(e.geom) AS pt) p
          JOIN obs o ON o.series_id = s.series_id LEFT JOIN flag f ON f.flag_id = o.flag
         WHERE q.code IN ('discharge', 'water_level') AND s.statistic = 'mean' AND s.period = interval '1 day'
           AND s.time_label = 'local_day' AND s.official AND o.ts = (%(day)s::date::timestamp AT TIME ZONE 'UTC')
           AND NOT coalesce(f.masks, false) AND p.pt IS NOT NULL AND {series}
         ORDER BY s.entity_id, q.code
        """,
        span,
    ):
        levels = [float(v) for v in r.pop("levels") if v is not None]
        passed = sum(r["value"] > v for v in levels)
        if not passed or passed <= rivers.get(r["entity_id"], {"level": 0})["level"]:
            continue
        sources.add(r.pop("source_id"))
        rivers[r["entity_id"]] = {**r, "level": passed, "threshold": levels[passed - 1]}

    return {
        **known,
        "start": start,
        "end": end,
        "step_min": STEP_MIN,
        "middle_day": middle,
        "places": list(places.values()),
        "rain": list(rain.values()),
        "rivers": sorted(rivers.values(), key=lambda r: (-r["level"], r["name"])),
    }, sorted(sources)
