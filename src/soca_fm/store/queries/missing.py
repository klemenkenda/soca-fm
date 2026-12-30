"""How much of the data is missing, as ``soca_fm.completeness`` counted it (D-204). Counts only, never a value.

A line of ``completeness`` counts the series of one class of access, so a caller gets the sum of what they may see.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.store.existing import existing

from .access import Access

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
PLACES = 200  # of a source, those with the most missing

# what a cell shows, and which counts it is the sum of
OF = {"day": "day", "week": "day", "month": "month", "year": "month"}
# as ``completeness.feed_of``: by how the key begins, else the word of it that names the feed; empty where a source has only one
_FEED = """coalesce(CASE WHEN jsonb_exists(%(parts)s::jsonb, so.name) THEN
                       (SELECT p.value FROM jsonb_each_text(%(parts)s::jsonb -> so.name) p
                         WHERE s.key LIKE replace(replace(p.key, '_', '\\_'), '*', '%%') || '%%' ORDER BY length(p.key) DESC LIMIT 1) END,
                    split_part(s.key, ':', (%(split)s::jsonb ->> so.name)::int), '')"""
_SUMS = "sum(c.came)::bigint AS came, sum(c.due)::bigint AS due, sum(c.missing)::bigint AS missing"


def _rows(conn: Conn, query: str, params: Any = None) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def cells(conn: Conn, access: Access, unit: str, since: dt.date | None, until: dt.date | None = None,
          source: str | None = None) -> list[Row]:  # fmt: skip
    """Per source, feed and cell of ``unit``. ``whole``: smaller units in it of which nothing at all came;
    ``silent``: places of which nothing came for a whole smaller unit, at most."""
    query = f"""
        WITH c AS (SELECT c.source_id, c.feed, c.start, sum(came) AS came, sum(due) AS due, sum(missing) AS missing,
                          sum(usual) AS usual, sum(once) AS once, sum(series) AS series, sum(short) AS short,
                          sum(places) AS places, sum(untold) AS untold, sum(doubtful) AS doubtful, sum(hidden) AS hidden
                     FROM completeness c JOIN source so ON so.source_id = c.source_id
                    WHERE c.unit = %(of)s AND {access.clause("c.access_class", "c.source_id")}
                      AND (%(since)s::date IS NULL OR c.start >= %(since)s) AND (%(until)s::date IS NULL OR c.start < %(until)s)
                      AND (%(source)s::text IS NULL OR so.name = %(source)s)
                    GROUP BY 1, 2, 3)
        SELECT so.name AS source, c.feed, date_trunc(%(unit)s, c.start::timestamp)::date AS start, {_SUMS},
               sum(c.usual)::bigint AS usual, sum(c.once)::bigint AS once, max(c.series)::int AS series, max(c.short)::int AS short,
               max(c.places)::int AS silent, max(c.untold)::int AS untold,
               count(*) FILTER (WHERE c.due > 0 AND c.missing >= c.due)::int AS whole,
               sum(c.doubtful)::bigint AS doubtful, sum(c.hidden)::bigint AS hidden
          FROM c JOIN source so ON so.source_id = c.source_id
         GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
    """
    args = {"unit": unit, "of": OF[unit], "since": since, "until": until, "source": source}
    return _rows(conn, query, args)


def hours(conn: Conn, access: Access, since: dt.datetime, source: str | None = None) -> list[Row]:
    """Per source, feed and hour of the last day, as counted by the run of the hour."""
    query = f"""
        SELECT so.name AS source, h.feed, h.start, sum(h.series)::int AS series, sum(h.short)::int AS short,
               sum(h.silent)::int AS silent, sum(h.due)::bigint AS due, sum(h.came)::bigint AS came, sum(h.missing)::bigint AS missing
          FROM completeness_hour h JOIN source so ON so.source_id = h.source_id
         WHERE h.start >= %(since)s AND {access.clause("h.access_class", "h.source_id")}
           AND (%(source)s::text IS NULL OR so.name = %(source)s)
         GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
    """
    return _rows(conn, query, {"since": since, "source": source})


def places_by_hour(conn: Conn, access: Access, source: str, since: dt.datetime) -> list[Row]:
    """The series of a source with something missing in an hour. A place the caller may not see has no name here."""
    query = f"""
        SELECT s.series_id, s.key, s.entity_id AS place, CASE WHEN {access.clause("e.access_class", place="e.entity_id")} THEN e.name END AS name,
               g.start, g.due, g.came
          FROM completeness_hour_gap g JOIN series s ON s.series_id = g.series_id JOIN source so ON so.source_id = s.source_id
          LEFT JOIN entity e ON e.entity_id = s.entity_id
         WHERE so.name = %(source)s AND g.start >= %(since)s AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
         ORDER BY s.series_id, g.start
    """
    return _rows(conn, query, {"source": source, "since": since})


def first_month(conn: Conn, access: Access) -> dt.date | None:
    query = f"SELECT min(start) AS first FROM completeness c WHERE unit = 'month' AND {access.clause('c.access_class', 'c.source_id')}"
    first: dt.date | None = _rows(conn, query)[0]["first"]
    return first


def _split() -> dict[str, str]:
    """What ``_FEED`` needs."""
    from soca_fm import completeness

    return {"split": json.dumps(completeness.split_sources()), "parts": json.dumps(completeness.parts())}


def feeds(conn: Conn, access: Access, source: str | None = None) -> list[Row]:
    """Every source with series the caller sees, by feed where it has several, with the times their values begin and end."""
    query = f"""
        SELECT so.name AS source, so.title, s.feed, s.first_ts, s.last_ts
          FROM source so JOIN LATERAL (
               SELECT {_FEED} AS feed, min(s.first_ts) AS first_ts, max(s.last_ts) AS last_ts
                 FROM series s WHERE s.source_id = so.source_id AND s.backend = 'db' AND s.first_ts IS NOT NULL
                  AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
                GROUP BY 1) s ON true
         WHERE %(source)s::text IS NULL OR so.name = %(source)s
         ORDER BY 1, 3
    """
    return _rows(conn, query, {"source": source, **_split()})


def feed_places(conn: Conn, access: Access) -> dict[tuple[str, str], str]:
    """{(source, feed): the name of its place}, of the feeds that are one place each. A feed of several places, with a
    series that has none, or at a place the caller may not see, is not in it."""
    query = f"""
        SELECT so.name AS source, {_FEED} AS feed, min(e.name) AS place
          FROM source so JOIN series s ON s.source_id = so.source_id LEFT JOIN entity e ON e.entity_id = s.entity_id
         WHERE so.name = ANY(%(sources)s) AND s.backend = 'db' AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
         GROUP BY 1, 2
        HAVING count(DISTINCT s.entity_id) = 1 AND count(*) = count(e.name) FILTER (WHERE {access.clause("e.access_class", place="e.entity_id")})
    """
    words = _split()
    rows = _rows(conn, query, {"sources": list(json.loads(words["split"])), **words})
    return {(r["source"], r["feed"]): r["place"] for r in rows}


def delays(conn: Conn, access: Access) -> list[Row]:
    query = f"""
        SELECT so.name AS source, f.feed, f.delay_s, f.delay_from FROM completeness_feed f JOIN source so ON so.source_id = f.source_id
         WHERE EXISTS (SELECT FROM completeness c WHERE c.source_id = f.source_id AND c.feed = f.feed
                          AND {access.clause("c.access_class", "c.source_id")})
    """
    return _rows(conn, query)


def counted_at(conn: Conn, access: Access) -> dt.datetime | None:
    """When the last count ran: that of the hour leaves the time in ``completeness_behind``, that of the night in
    ``completeness_check``. ``seen_at`` is when a day was counted first. None: the caller sees nothing counted."""
    query = f"""
        SELECT CASE WHEN max(c.seen_at) IS NOT NULL THEN greatest(max(c.seen_at), (SELECT max(at) FROM completeness_behind),
                                                                  (SELECT max(checked_at) FROM completeness_check)) END AS at
          FROM completeness c WHERE c.unit = 'day' AND {access.clause("c.access_class", "c.source_id")}
    """
    at: dt.datetime | None = _rows(conn, query)[0]["at"]
    return at


def places(conn: Conn, access: Access, source: str | None, unit: str, since: dt.date, until: dt.date, *,
           feed: str | None = None, entity: int | None = None) -> list[Row]:  # fmt: skip
    """The series of a source with something missing from ``since`` until before ``until``, by place and cell.
    Only cells with a gap. A place the caller may not see has no name here."""
    query = f"""
        SELECT s.series_id, s.key, so.name AS source, s.entity_id AS place,
               CASE WHEN {access.clause("e.access_class", place="e.entity_id")} THEN e.name END AS name,
               date_trunc(%(unit)s, g.start::timestamp)::date AS start, sum(g.due)::bigint AS due, sum(g.came)::bigint AS came,
               count(*) FILTER (WHERE g.came = 0)::int AS whole
          FROM completeness_gap g JOIN series s ON s.series_id = g.series_id JOIN source so ON so.source_id = s.source_id
          LEFT JOIN entity e ON e.entity_id = s.entity_id
         WHERE (%(source)s::text IS NULL OR so.name = %(source)s) AND g.unit = %(of)s AND g.start >= %(since)s AND g.start < %(until)s
           AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
           AND (%(entity)s::bigint IS NULL OR s.entity_id = %(entity)s)
           AND (%(feed)s::text IS NULL OR {_FEED} = %(feed)s)
         GROUP BY 1, 2, 3, 4, 5, 6 ORDER BY 1, 6
    """
    args = {
        "source": source,
        "unit": unit,
        "of": OF[unit],
        "since": since,
        "until": until,
        "feed": feed,
        "entity": entity,
        **_split(),
    }
    return _rows(conn, query, args)


def judged_at(conn: Conn, access: Access, entity: int) -> list[Row] | None:
    """The series of a place that are counted (``usual`` is known); None: the caller sees no such place."""
    if not _rows(
        conn,
        f"SELECT 1 FROM entity e WHERE e.entity_id = %(e)s AND {access.clause('e.access_class', place='e.entity_id')}",
        {"e": entity},
    ):
        return None
    query = f"""
        SELECT so.name AS source, s.key FROM series s JOIN source so ON so.source_id = s.source_id
          JOIN completeness_series k ON k.series_id = s.series_id AND k.usual IS NOT NULL
         WHERE s.entity_id = %(e)s AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
    """
    return _rows(conn, query, {"e": entity})


def newest(conn: Conn, access: Access, sources: list[str]) -> list[Row]:
    """The places of some sources with official measurements: the newest value of any of their series, how long they
    may be silent (a day, or longer where a station reports more seldom) and its codes in ARSO's files of the weather
    and of rivers.
    Not a place that has ended (``valid_to``), nor one the caller may not see."""
    query = f"""
        SELECT so.name AS source, {_FEED} AS feed, s.entity_id AS place, e.name, max(l.ts) AS since,
               greatest(interval '1 day', 3 * min(s.period),
                        max((s.meta->>'silent_after_h')::float8) * interval '1 hour') AS patience,
               coalesce(array_agg(DISTINCT CASE WHEN s.key LIKE 'arso:hydro:surface:%%' THEN split_part(s.key, ':', 4)
                                                ELSE split_part(s.key, ':', 3) END)
                            FILTER (WHERE s.key LIKE 'arso:hydro:surface:%%' OR s.key LIKE 'arso:obs:%%'), '{{}}') AS codes
          FROM source so JOIN series s ON s.source_id = so.source_id JOIN series_latest l ON l.series_id = s.series_id
          JOIN entity e ON e.entity_id = s.entity_id
         WHERE so.name = ANY(%(sources)s) AND s.kind = 'measured' AND s.official AND {existing("e")}
           AND {access.clause("s.access_class", "s.source_id", "s.entity_id")} AND {access.clause("e.access_class", place="e.entity_id")}
         GROUP BY 1, 2, 3, 4
    """
    return _rows(conn, query, {"sources": sources, **_split()})


def lookups(conn: Conn, access: Access, since: dt.date, until: dt.date, source: str | None = None) -> list[Row]:
    """Per source, key and day the values missing: in our files, not in them, maybe in one that
    could not be read, or not looked up. By key, as a feed is a
    part of it; of a whole source the caller adds them up."""
    query = f"""
        SELECT so.name AS source, {_FEED} AS feed,
               CASE WHEN %(source)s::text IS NULL THEN NULL ELSE g.series_id END AS series_id, g.start,
               sum(CASE WHEN c.in_files > g.came THEN least(c.in_files, g.due) - g.came ELSE 0 END)::bigint AS in_files,
               sum(CASE WHEN c.in_files > g.came THEN g.due - least(c.in_files, g.due) ELSE g.due - g.came END)
                   FILTER (WHERE c.in_files IS NOT NULL)::bigint AS absent,
               sum(g.due - g.came) FILTER (WHERE c.series_id IS NOT NULL AND c.in_files IS NULL)::bigint AS unread,
               sum(g.due - g.came) FILTER (WHERE c.series_id IS NULL)::bigint AS unknown
          FROM completeness_gap g JOIN series s ON s.series_id = g.series_id JOIN source so ON so.source_id = s.source_id
          LEFT JOIN completeness_check c ON c.series_id = g.series_id AND c.start = g.start AND c.came = g.came
         WHERE g.unit = 'day' AND g.start >= %(since)s AND g.start < %(until)s AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
           AND (%(source)s::text IS NULL OR so.name = %(source)s)
         GROUP BY 1, 2, 3, 4
    """
    args = {"since": since, "until": until, "source": source, **_split()}
    return _rows(conn, query, args)


def runs(conn: Conn, access: Access, since: dt.date, until: dt.date) -> dict[tuple[str, dt.date], tuple[int, int, int]]:
    """{(source, day): how often its download was to run, ran, and failed}, of the sources the caller sees."""
    query = f"""
        SELECT so.name AS source, r.start, r.planned, r.ran, r.failed
          FROM completeness_runs r JOIN source so ON so.source_id = r.source_id
         WHERE r.start >= %(since)s AND r.start < %(until)s AND {access.clause("so.access_class", "so.source_id")}
    """
    return {
        (r["source"], r["start"]): (r["planned"], r["ran"], r["failed"])
        for r in _rows(conn, query, {"since": since, "until": until})
    }


__all__ = [
    "OF",
    "PLACES",
    "cells",
    "counted_at",
    "delays",
    "feed_places",
    "feeds",
    "first_month",
    "judged_at",
    "lookups",
    "newest",
    "places",
    "runs",
]
