"""Portals of organisations (D-233): who may open one, and the sensors in its municipalities.

A portal is there for admins and for the members of its group. For everybody else it does not exist: ``org`` gives
None, as for a slug that nobody has. A token opens one only with the scope ``read:restricted``, as with everything else
that is not public. To open it says nothing of data: every other query goes by the caller's ``Access`` as everywhere.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.auth.access import Access
from soca_fm.store.existing import existing

from .missing import _FEED, _split
from .registry import _IS_SERIES, _POINT, RECENT, in_towns, named_in_towns, places_in_towns, told_in_towns

Conn = psycopg.Connection[Any]
Row = dict[str, Any]

BORDER_DEG = 0.00002  # about 2 m
BESIDE_DEG = 0.00005  # about 5 m, of the neighbours: with the border at 2 m the two leave no gap that can be seen


def _rows(conn: Conn, query: str, params: Any = None) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def _opens(access: Access) -> tuple[str, dict[str, Any]]:
    if access.everything:
        return "TRUE", {}
    if access.user_id is None or not access.has_scope("read:restricted"):
        return "FALSE", {}
    return "o.group_id IN (SELECT group_id FROM user_group_member WHERE user_id = %(member)s)", {
        "member": access.user_id
    }


def orgs(conn: Conn, access: Access) -> list[Row]:
    """The portals the caller may open."""
    opens, params = _opens(access)
    if opens == "FALSE":
        return []
    return _rows(conn, f"SELECT o.slug, o.title_en, o.title_sl FROM org o WHERE {opens} ORDER BY o.slug", params)


def org(conn: Conn, access: Access, slug: str) -> Row | None:
    """A portal, without its picture. Of its dashboards those that the caller may see."""
    opens, params = _opens(access)
    found = _rows(
        conn,
        f"""SELECT o.slug, o.title_en, o.title_sl, o.municipality_id, o.neighbour_ids, o.modules, o.boards, o.emblem_alt_en, o.emblem_alt_sl,
                   ARRAY(SELECT d.slug FROM unnest(o.dashboards) WITH ORDINALITY AS w (slug, n) JOIN dashboard d ON d.slug = w.slug
                          WHERE {access.clause("d.access_class")} ORDER BY w.n) AS dashboards
              FROM org o WHERE o.slug = %(slug)s AND {opens}""",
        {**params, "slug": slug},
    )
    return found[0] if found else None


def emblem(conn: Conn, access: Access, slug: str) -> tuple[bytes, str] | None:
    """The picture and its type."""
    opens, params = _opens(access)
    row = conn.execute(
        f"SELECT o.emblem, o.emblem_type FROM org o WHERE o.slug = %(slug)s AND o.emblem IS NOT NULL AND {opens}",
        {**params, "slug": slug},
    ).fetchone()
    return (bytes(row[0]), str(row[1])) if row else None


def towns(conn: Conn, access: Access, ids: list[int]) -> list[Row]:
    """The municipalities in this order, each with its box and its border."""
    return _rows(
        conn,
        f"""SELECT e.entity_id, e.name, ST_XMin(e.geom) AS w, ST_YMin(e.geom) AS s, ST_XMax(e.geom) AS e, ST_YMax(e.geom) AS n,
                   ST_AsGeoJSON(ST_SimplifyPreserveTopology(e.geom, CASE WHEN w.n = 1 THEN %(own)s ELSE %(beside)s END), 5) AS border
              FROM unnest(%(ids)s::bigint[]) WITH ORDINALITY AS w (id, n) JOIN entity e ON e.entity_id = w.id
             WHERE e.type = 'municipality' AND e.geom IS NOT NULL AND {access.clause("e.access_class", place="e.entity_id")} ORDER BY w.n""",
        {"ids": ids, "own": BORDER_DEG, "beside": BESIDE_DEG},
    )


def sensors(conn: Conn, access: Access, ids: list[int], since: dt.date) -> list[Row]:
    """Every series measured in these municipalities that has a value of the last two years (``RECENT``), with what the nightly count knows of it:
    ``usual`` values in a day (or in one of ``step`` days), and how many were ``missing`` since ``since``.

    A town has tens of thousands of buildings and roads, and hardly one of them measures: what measures is found first, by
    the box of the towns, and only then is asked whether it lies in them, once for a place and not for each series."""
    query = f"""
        WITH town AS MATERIALIZED (
            SELECT m.entity_id, ST_Force2D(m.geom) AS geom FROM entity m -- unpacked here once, not for every place
             WHERE m.entity_id = ANY(%(towns)s) AND m.type = 'municipality' AND {access.clause("m.access_class")}
        ), near AS MATERIALIZED (
            SELECT e.entity_id, {_POINT.format(g="e.geom")} AS pt FROM entity e
             WHERE e.geom && (SELECT ST_SetSRID(ST_Extent(t.geom)::geometry, 4326) FROM town t) AND e.type <> 'municipality'
               AND {existing("e")} AND EXISTS (SELECT 1 FROM series x WHERE x.entity_id = e.entity_id AND x.kind = 'measured')
        ), inside AS MATERIALIZED (
            SELECT e.entity_id, n.pt, w.municipality_id
              FROM near n JOIN entity e ON e.entity_id = n.entity_id
              JOIN LATERAL (SELECT min(t.entity_id) AS municipality_id FROM town t WHERE ST_Intersects(t.geom, n.pt)) w ON w.municipality_id IS NOT NULL
             WHERE (GeometryType(e.geom) = 'POINT' OR {in_towns("e.geom", access)}) AND {told_in_towns("e", access)}
               AND {access.clause("e.access_class", place="e.entity_id")}
            UNION ALL SELECT e.entity_id, NULL::geometry, e.parent_id FROM entity e
             WHERE {named_in_towns("e")} AND {existing("e")} AND {access.clause("e.access_class", place="e.entity_id")}
        )
        SELECT s.series_id, s.entity_id, e.name AS place, e.type, e.attrs->>'kind' AS kind, e.attrs->>'water_body' AS river, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat,
               p.municipality_id,
               s.source_id, so.name AS source, so.title AS source_title, so.publisher, {_FEED} AS feed,
               (so.access_class <> 'public' OR s.access_class <> 'public') AS restricted,
               q.code AS quantity, q.name_en AS quantity_en, q.name_sl AS quantity_sl, s.variable,
               NULLIF(NULLIF(s.meta ->> 'name', s.variable), s.statistic) AS name, coalesce(q.unit, s.unit) AS unit,
               extract(epoch FROM s.period)::float8 AS period_s, (s.meta->>'silent_after_h')::float8 AS own_h, s.first_ts,
               l.ts AS last_ts, CASE WHEN f.masks THEN NULL ELSE l.value END AS last_value, l.flag,
               k.usual, k.step, coalesce(k.season, false) AS season, s.meta->'raw'->'marked_levels' AS marks,
               (SELECT coalesce(sum(g.due - g.came), 0)::int FROM completeness_gap g
                 WHERE g.series_id = s.series_id AND g.unit = 'day' AND g.start >= %(since)s) AS missing
          FROM inside p JOIN entity e ON e.entity_id = p.entity_id JOIN series s ON s.entity_id = e.entity_id
          JOIN source so ON so.source_id = s.source_id JOIN series_latest l ON l.series_id = s.series_id
          LEFT JOIN flag f ON f.flag_id = l.flag LEFT JOIN quantity q ON q.quantity_id = s.quantity_id
          LEFT JOIN completeness_series k ON k.series_id = s.series_id
         WHERE l.ts >= {RECENT} AND s.kind = 'measured' AND {_IS_SERIES}
           AND {access.clause("s.access_class", "s.source_id", "s.entity_id")} AND {access.clause("e.access_class", place="e.entity_id")}
         ORDER BY e.name, e.entity_id, q.code, s.series_id
    """
    return _rows(conn, query, {"towns": ids, "since": since, **_split()})


def measured(conn: Conn, access: Access, ids: list[int]) -> list[Row]:
    """Per source and quantity what is measured in these municipalities and had a value in the last two years
    (``RECENT``): the places, and the time of the newest value."""
    return _rows(
        conn,
        f"""SELECT s.source_id, q.name_en, q.name_sl, array_agg(DISTINCT e.entity_id) AS places,
                   max(l.ts) FILTER (WHERE l.ts < now() + interval '3 hours') AS last_ts
              FROM entity e JOIN series s ON s.entity_id = e.entity_id JOIN series_latest l ON l.series_id = s.series_id
              LEFT JOIN quantity q ON q.quantity_id = s.quantity_id
             WHERE ({places_in_towns("e", access)} OR {named_in_towns("e")}) AND {existing("e")} AND e.type <> 'municipality' AND l.ts >= {RECENT}
               AND s.kind = 'measured' AND {_IS_SERIES} AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
               AND {access.clause("e.access_class", place="e.entity_id")} GROUP BY 1, 2, 3 ORDER BY 1, 2""",
        {"towns": ids},
    )


def registered(conn: Conn, access: Access, ids: list[int]) -> dict[str, int]:
    """{name of a source: how many things in these municipalities are from its register}."""
    rows = conn.execute(
        f"""SELECT coalesce(e.attrs->'register'->>'source', split_part(e.attrs->>'origin', ':', 1)) AS source, count(*)
              FROM entity e WHERE {places_in_towns("e", access)} AND {existing("e")} AND e.type <> 'municipality'
               AND {access.clause("e.access_class", place="e.entity_id")} GROUP BY 1""",
        {"towns": ids},
    ).fetchall()
    return {str(name): int(n) for name, n in rows if name}


def codes(conn: Conn, access: Access, ids: list[int]) -> dict[int, int]:
    """{municipality: its code in the register of spatial units}; one without a code is not in it."""
    rows = conn.execute(
        f"""SELECT e.entity_id, (e.attrs->'register'->>'code')::int FROM entity e WHERE e.entity_id = ANY(%s) AND {existing("e")}
               AND e.type = 'municipality' AND e.attrs->'register' ? 'code' AND {access.clause("e.access_class", place="e.entity_id")}""",
        [ids],
    ).fetchall()
    return {int(i): int(code) for i, code in rows}


def seen(conn: Conn, access: Access, names: list[str]) -> set[str]:
    """Those of these sources that the caller sees, or that a portal opens to them in its area."""
    opened = sorted({n for a in access.areas for n in a.sources})
    rows = conn.execute(
        f"""SELECT so.name FROM source so WHERE so.name = ANY(%(names)s)
               AND ({access.clause("so.access_class", "so.source_id")} OR so.source_id = ANY(%(opened)s))""",
        {"names": names, "opened": opened},
    ).fetchall()
    return {str(r[0]) for r in rows}


def terms(conn: Conn, access: Access, ids: list[int]) -> list[Row]:
    """Whose these sources are and on what terms: those of them that the caller sees, or that a portal opens in its
    area; the caller of this names one of the latter only for what it has there."""
    opened = sorted({n for a in access.areas for n in a.sources})
    return _rows(
        conn,
        f"""SELECT so.source_id, so.name, so.title, so.publisher, so.licence, so.licence_url, so.attribution,
                  so.access_class <> 'public' AS restricted, coalesce(so.meta->'citations', '[]') AS citations,
                  coalesce(so.meta->'originals', '[]') AS originals
             FROM source so WHERE so.source_id = ANY(%(ids)s)
              AND ({access.clause("so.access_class", "so.source_id")} OR so.source_id = ANY(%(opened)s))""",
        {"ids": ids, "opened": opened},
    )


def delays(conn: Conn, sources: dict[int, str], now: dt.datetime) -> dict[tuple[int, str], float]:
    """{(source, feed): how old in seconds its newest value usually is at most}: by the runs of the last week, else by
    the delay after the end of a day, for a feed that brings a day at once. A delay that the provider publishes stays:
    the runs know only the newest value of the whole feed, and of the wells half come a day after the others. ``sources``:
    {source_id: name}, of rows that the caller was already given."""
    from soca_fm.completeness import rule_of
    from soca_fm.completeness.hours import RUNS

    out = {
        (int(s), str(f)): 86400.0 + float(d)
        for s, f, d in conn.execute(
            "SELECT source_id, feed, delay_s FROM completeness_feed WHERE source_id = ANY(%s)", [list(sources)]
        ).fetchall()
    }
    for s, f, b in conn.execute(
        """SELECT source_id, feed, percentile_disc(0.9) WITHIN GROUP (ORDER BY behind_s) FROM completeness_behind
            WHERE source_id = ANY(%s) AND at > %s AND at <= %s GROUP BY 1, 2 HAVING count(*) >= %s""",
        [list(sources), now - dt.timedelta(days=7), now, RUNS],
    ).fetchall():
        published = rule_of(sources[int(s)], f).delay_h
        out[int(s), str(f)] = float(b) if published is None else 86400.0 + published * 3600
    return out


__all__ = ["codes", "delays", "emblem", "measured", "org", "orgs", "registered", "seen", "sensors", "terms", "towns"]
