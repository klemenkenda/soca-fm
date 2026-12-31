"""The registry as somebody outside reads it: sources, quantities, entities, relations, series.

Every function takes the caller's ``Access`` and filters by it in SQL. Lists are in the order of
their numeric id and continue after an id (``after``), so that a page costs the same wherever it is.
A row that the caller may not see and a row that does not exist give the same answer: nothing.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Mapping, Sequence
from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm import admins_only
from soca_fm.store.existing import existing

from . import plants
from .access import Access

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
Box = tuple[float, float, float, float]  # west, south, east, north in degrees

RELATED_MAX = 2000  # entities in one neighbourhood


def _rows(conn: Conn, query: str, params: Mapping[str, Any] | Sequence[Any] | None = None) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def like(text: str) -> str:
    """A search word as an ILIKE pattern that matches it anywhere, with its own % and _ taken literally."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# a point for every geometry: the point itself, else one that lies on the line or inside the area
_POINT = "CASE WHEN GeometryType({g}) = 'POINT' THEN {g} ELSE ST_PointOnSurface({g}) END"


# readings of a road section when a car drives over it are no time series: they are counted apart (D-126)
_IS_SERIES = "s.kind IS DISTINCT FROM 'reading'"

# what the totals count, which anybody may read: nothing of a source for admins only
_COUNTED = "source_id NOT IN (SELECT source_id FROM source WHERE name = ANY(%(hidden)s))"


# not told by municipality, but to admins: such a list would show where a town's water comes from (D-233)
WATER_SUPPLY = ("water_source", "water_treatment", "reservoir")


def places_in_towns(alias: str, access: Access) -> str:
    """``in_towns`` for the places themselves, without those of ``WATER_SUPPLY`` for all but admins."""
    return f"({in_towns(f'{alias}.geom', access)} AND {told_in_towns(alias, access)})"


def named_in_towns(alias: str) -> str:
    """A station whose position nobody told us, but its municipality (``registry.entities.belong``; D-239). ``places_in_towns``
    does not have it: that is for maps and what is reckoned from positions."""
    return f"({alias}.geom IS NULL AND {alias}.type = 'monitoring_station' AND {alias}.parent_id = ANY(%(towns)s))"


def told_in_towns(alias: str, access: Access) -> str:
    """The second half of ``places_in_towns``: whether a place of this type is told by municipality."""
    kinds = ", ".join(f"'{t}'" for t in WATER_SUPPLY)
    return "TRUE" if access.everything else f"{alias}.type NOT IN ({kinds})"


def measuring_in_towns(some: str, access: Access) -> str:
    """Tables for a ``WITH``, the last of them ``inside``: the places of the table ``some`` (its ``entity_id``) that ``places_in_towns``
    holds for. A town has tens of thousands of buildings and roads, and hardly one of them measures: so ``some`` is what
    measures, and only of that is it asked, once for a place, whether it lies in the towns. The places are a step of their
    own, or the planner begins with all that lies there after all."""
    return f"""town AS MATERIALIZED (
            SELECT ST_Force2D(m.geom) AS geom FROM entity m -- unpacked here once, not for every place
             WHERE m.entity_id = ANY(%(towns)s) AND m.type = 'municipality' AND {access.clause("m.access_class", place="m.entity_id")}
        ), somewhere AS MATERIALIZED (
            SELECT e.entity_id, e.type, e.geom, e.parent_id FROM entity e WHERE e.entity_id IN (SELECT entity_id FROM {some}) AND {existing("e")}
        ), inside AS MATERIALIZED (
            SELECT e.entity_id FROM somewhere e
             WHERE e.geom && (SELECT ST_SetSRID(ST_Extent(t.geom)::geometry, 4326) FROM town t) AND {told_in_towns("e", access)}
               AND CASE WHEN GeometryType(e.geom) = 'POINT' THEN EXISTS (SELECT 1 FROM town t WHERE ST_Intersects(t.geom, e.geom))
                        ELSE {in_towns("e.geom", access)} END
            UNION ALL SELECT e.entity_id FROM somewhere e WHERE {named_in_towns("e")}
        )"""


# the lists of a municipality are of what works or stopped not long ago: two years, counted back from now
RECENT = "now() - interval '2 years'"


def in_towns(geom: str, access: Access) -> str:
    """The condition that a geometry lies in, or crosses, one of the municipalities ``%(towns)s``. The union is asked for
    once, so the index on the geometry is used. An area must reach more than some 200 m inside: the region or the
    municipality next door shares the border and is not in it."""
    towns = (
        "SELECT {} FROM entity o WHERE o.entity_id = ANY(%(towns)s) AND o.type = 'municipality' "
        f"AND {access.clause('o.access_class', place='o.entity_id')}"
    )
    inside = towns.format("ST_Buffer(ST_Union(o.geom), -0.0025)")
    return (
        f"(ST_Intersects({geom}, ({towns.format('ST_Union(o.geom)')})) "
        f"AND (ST_Dimension({geom}) < 2 OR ST_Intersects({geom}, ({inside}))))"
    )


# ------------------------------------------------------------------ sources, quantities
def sources(conn: Conn, access: Access, *, name: str | None = None) -> list[Row]:
    """The sources the caller sees, or has a series of, each with its visible series counted, and apart
    from them its road sections with single readings. The values and the time span are of both."""
    query = f"""
        SELECT so.source_id, so.name, so.title, so.domain, so.publisher, so.landing_url, so.licence,
               so.licence_url, so.attribution, so.access_class, coalesce(so.meta->'citations', '[]') AS citations,
               coalesce(so.meta->'originals', '[]') AS originals,
               coalesce(n.n_series, 0) AS n_series, coalesce(n.n_road_sections, 0) AS n_road_sections, coalesce(n.n_obs, 0) AS n_obs, n.first_ts, n.last_ts
        FROM source so
        LEFT JOIN (SELECT s.source_id, count(*) FILTER (WHERE {_IS_SERIES}) AS n_series,
                          count(*) FILTER (WHERE NOT {_IS_SERIES}) AS n_road_sections,
                          sum(coalesce(s.n_obs, 0))::bigint AS n_obs, min(s.first_ts) AS first_ts, max(s.last_ts) AS last_ts
                   FROM series s WHERE {access.clause("s.access_class", "s.source_id", "s.entity_id")}
                   GROUP BY s.source_id) n ON n.source_id = so.source_id
        WHERE ({access.clause("so.access_class", "so.source_id")} OR n.source_id IS NOT NULL)
          {"AND so.name = %(name)s" if name is not None else ""}
        ORDER BY so.name
    """
    return _rows(conn, query, {"name": name})


def totals(conn: Conn) -> Row:
    """How many sources, series and values the store holds in all, whatever their class, and what it holds
    that is no series: events, buildings, places and road sections. Numbers
    and nothing that names a source: anybody may know how much there is beyond what they see. The
    values are the series' counts the loader and the lake keep (``n_obs``), not a count of rows.
    A source for admins only is in none of them."""
    return _rows(
        conn,
        f"SELECT (SELECT count(*) FROM source WHERE name <> ALL(%(hidden)s)) AS sources, count(*) FILTER (WHERE {_IS_SERIES}) AS series, "
        f"count(*) FILTER (WHERE NOT {_IS_SERIES}) AS road_sections, "
        "coalesce(sum(s.n_obs), 0)::bigint AS observations, "
        f"(SELECT count(*) FROM event WHERE {_COUNTED}) AS events, "
        f"(SELECT count(*) FROM entity e WHERE e.type <> 'road_segment' AND {existing('e')}) AS places, "
        "(SELECT coalesce(sum(rows), 0)::bigint FROM register_import WHERE register = 'gurs_kn:buildings') AS buildings "
        f"FROM series s WHERE {_COUNTED}",
        {"hidden": list(admins_only.NAMES)},
    )[0]


def growth(conn: Conn, days: int) -> dict[str, list[int]]:
    """How many values and events there are of each of the last ``days`` spans of 24 hours, the oldest first,
    by the time they were measured or began. Numbers only, of every class, as ``totals``. Forecasts, whose time
    is still to come, are not counted; the values of the lake are not either (archives, nothing of now)."""
    span = "floor(extract(epoch FROM now() - {t}) / 86400)::int"
    found: dict[str, list[int]] = {}
    for name, count, table, t, only in (
        ("observations", "sum(n)", "obs_1h", "ts", "TRUE"),  # a source for admins only has no series
        ("events", "count(*)", "event", "t_start", _COUNTED),
    ):
        rows = _rows(
            conn,
            f"SELECT {span.format(t=t)} AS ago, {count}::bigint AS n FROM {table} "
            f"WHERE {t} > now() - make_interval(days => %(days)s) AND {t} <= now() AND {only} GROUP BY 1",
            {"days": days, "hidden": list(admins_only.NAMES)},
        )
        by = {r["ago"]: int(r["n"] or 0) for r in rows}
        found[name] = [by.get(ago, 0) for ago in reversed(range(days))]
    return found


def quantities(conn: Conn) -> list[Row]:
    """The vocabulary of what is measured. It has no class: everybody may read it."""
    return _rows(
        conn,
        "SELECT quantity_id, code, name_en, name_sl, unit, setting, valid_min, valid_max FROM quantity ORDER BY code",
    )


def quantity_id(conn: Conn, code: str) -> int | None:
    row = conn.execute("SELECT quantity_id FROM quantity WHERE code = %s", [code]).fetchone()
    return int(row[0]) if row else None


# ------------------------------------------------------------------ entities
# kinds of things that carry the name of what they measure or belong to
_NAMED_AFTER = ("monitoring_station", "traffic_counter", "grid_point", "catchment", "land_patch")


def entities(
    conn: Conn,
    access: Access,
    *,
    type: str | None = None,
    bbox: Box | None = None,
    q: str | None = None,
    within: int | None = None,
    municipalities: list[int] | None = None,
    has_quantity: str | None = None,
    after: int = 0,
    limit: int = 100,
    geometry: bool = False,
    best: bool = False,
) -> list[Row]:
    """Entities by type, place, name and what is measured at them. ``within``: those that touch the
    geometry of that entity. ``municipalities``: those in one of them. ``geometry``: also the geometry as GeoJSON text. ``best``: those that are called
    just as ``q`` first, what has a place before what has none, and a lake or a town before what is only named
    after it (``_NAMED_AFTER``), and ``q`` as a whole word before a part of a word; else in the order of their id."""
    where = [access.clause("e.access_class", place="e.entity_id"), existing("e"), "e.entity_id > %(after)s"]
    params: dict[str, Any] = {"after": after, "limit": limit}
    if type is not None:
        where.append("e.type = %(type)s")
        params["type"] = type
    if bbox is not None:
        where.append("e.geom && ST_MakeEnvelope(%(w)s, %(s)s, %(e)s, %(n)s, 4326)")
        params.update(zip("wsen", bbox, strict=True))
    if q:
        where.append("e.name ILIKE %(q)s")
        params["q"] = like(q)
    if within is not None:
        where.append(
            "e.entity_id <> %(within)s AND ST_Intersects(e.geom, (SELECT o.geom FROM entity o "
            f"WHERE o.entity_id = %(within)s AND {access.clause('o.access_class', place='o.entity_id')}))"
        )
        params["within"] = within
    if municipalities is not None:
        where.append(places_in_towns("e", access))
        params["towns"] = municipalities
    if has_quantity is not None:
        where.append(
            "EXISTS (SELECT FROM series s JOIN quantity qn ON qn.quantity_id = s.quantity_id "
            "WHERE s.entity_id = e.entity_id AND qn.code = %(has_quantity)s "
            f"AND {access.clause('s.access_class', 's.source_id', 's.entity_id')})"
        )
        params["has_quantity"] = has_quantity
    order = "e.entity_id"
    if best and q:
        order = "lower(e.name) <> lower(%(word)s), e.geom IS NULL, e.type = ANY(%(after_it)s), e.name !~* %(whole)s, e.entity_id"
        params |= {"word": q.strip(), "after_it": list(_NAMED_AFTER), "whole": rf"\m{re.escape(q.strip())}\M"}
    query = f"""
        SELECT e.entity_id, e.type, e.name, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, e.geom_quality,
               e.elevation_m, e.parent_id, {plants.kind()} AS plant_kind,
               {plants.power()} AS power_mw{", ST_AsGeoJSON(e.geom, 6) AS geometry" if geometry else ""}
        FROM (SELECT e.* FROM entity e WHERE {" AND ".join(where)} ORDER BY {order} LIMIT %(limit)s) e
        CROSS JOIN LATERAL (SELECT {_POINT.format(g="e.geom")} AS pt) p
        ORDER BY {order}
    """
    return _rows(conn, query, params)


def entity_types(conn: Conn, access: Access, *, municipalities: list[int] | None = None) -> list[Row]:
    """Every type of the vocabulary with how many entities the caller sees of it, how many of them have
    a place, and the names of the registers they were made from (``attrs``). A type of which there is
    nothing, or nothing for this caller, has 0: the two are not told apart. ``municipalities``: counted in these only."""
    there = places_in_towns("e", access) if municipalities is not None else "TRUE"
    return _rows(
        conn,
        f"""
        SELECT t.code, t.name_en, t.name_sl, t.geom_kind, t.critical, coalesce(n.n, 0) AS n,
               coalesce(n.n_placed, 0) AS n_placed, coalesce(n.origins, '{{}}') AS origins,
               coalesce(k.kinds, '[]') AS kinds
        FROM entity_type t
        LEFT JOIN (SELECT e.type, count(*) AS n, count(e.geom) AS n_placed,
                          array_remove(array_agg(DISTINCT split_part(e.attrs->>'origin', ':', 1))
                                       || array_agg(DISTINCT e.attrs->'register'->>'source')
                                       || array_agg(DISTINCT e.attrs->'power'->>'source'), NULL) AS origins
                   FROM entity e WHERE {existing("e")} AND {access.clause("e.access_class", place="e.entity_id")} AND {there} GROUP BY e.type) n ON n.type = t.code
        LEFT JOIN (SELECT type, jsonb_agg(jsonb_build_object('code', kind, 'n', n, 'n_placed', n_placed)
                                          ORDER BY n DESC, kind) AS kinds
                   FROM (SELECT e.type, {plants.kind()} AS kind, count(*) AS n, count(e.geom) AS n_placed
                         FROM entity e WHERE e.type = ANY(%(plants)s) AND {existing("e")} AND {access.clause("e.access_class", place="e.entity_id")} AND {there}
                         GROUP BY 1, 2) x GROUP BY type) k ON k.type = t.code
        ORDER BY t.code
        """,
        {"plants": list(plants.TYPES), "towns": municipalities},
    )


def source_ids(conn: Conn, access: Access, names: Sequence[str]) -> dict[str, int]:
    """{name: source_id} of the sources of these names that the caller may see."""
    query = (
        "SELECT so.name, so.source_id FROM source so "
        f"WHERE so.name = ANY(%s) AND {access.clause('so.access_class', 'so.source_id')}"
    )
    return {str(n): int(i) for n, i in conn.execute(query, [list(names)]).fetchall()}


def names(conn: Conn, access: Access) -> dict[str, int]:
    """{name: id} of every source that the caller sees."""
    query = f"SELECT so.name, so.source_id FROM source so WHERE {access.clause('so.access_class', 'so.source_id')}"
    return {str(n): int(i) for n, i in conn.execute(query).fetchall()}


def origin_ids(conn: Conn, access: Access, attrs: Row | None) -> set[int]:
    """The sources to credit for an entity: of the register it was made from (``attrs.origin``, "<source>:<code>")
    and of its power (``attrs.power``)."""
    attrs = attrs or {}
    names = [str(attrs.get("origin") or "").partition(":")[0], str((attrs.get("power") or {}).get("source") or "")]
    query = f"SELECT so.source_id FROM source so WHERE so.name = ANY(%s) AND {access.clause('so.access_class', 'so.source_id')}"
    return {int(i) for (i,) in conn.execute(query, [names]).fetchall()}


def entity(conn: Conn, access: Access, entity_id: int) -> Row | None:
    """One entity with its attributes, its providers' identifiers and its relations in both directions."""
    found = _rows(
        conn,
        f"""
        SELECT e.entity_id, e.type, e.name, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, e.geom_quality, e.elevation_m,
               e.parent_id, e.valid_from, e.valid_to, e.access_class, e.attrs, ST_AsGeoJSON(e.geom, 6) AS geometry,
               {plants.kind()} AS plant_kind, {plants.power()} AS power_mw, {plants.power_source()} AS power_source
        FROM entity e CROSS JOIN LATERAL (SELECT {_POINT.format(g="e.geom")} AS pt) p
        WHERE e.entity_id = %(id)s AND {access.clause("e.access_class", place="e.entity_id")}
        """,
        {"id": entity_id},
    )
    if not found:
        return None
    out = found[0]
    out["xrefs"] = _rows(
        conn, "SELECT scheme, code FROM entity_xref WHERE entity_id = %(id)s ORDER BY scheme, code", {"id": entity_id}
    )
    seen = f"{existing('o')} AND {access.clause('r.access_class')} AND {access.clause('o.access_class', place='o.entity_id')}"
    out["relations"] = _rows(
        conn,
        f"""
        SELECT r.type, 'out' AS direction, o.entity_id, o.name, o.type AS entity_type, r.weight, {plants.kind("o")} AS plant_kind
        FROM relation r JOIN entity o ON o.entity_id = r.dst_id WHERE r.src_id = %(id)s AND {seen}
        UNION ALL
        SELECT r.type, 'in', o.entity_id, o.name, o.type, r.weight, {plants.kind("o")}
        FROM relation r JOIN entity o ON o.entity_id = r.src_id WHERE r.dst_id = %(id)s AND {seen}
        ORDER BY 1, 2, 3 LIMIT 500
        """,
        {"id": entity_id},
    )
    return out


def related(
    conn: Conn, access: Access, entity_id: int, *, type: str | None = None, depth: int = 1, inward: bool = False
) -> dict[str, list[Row]] | None:
    """The entities reached from one along its relations, at most ``depth`` steps away, and the
    relations among them. ``inward``: follow the relations against their direction."""
    here, there = ("dst_id", "src_id") if inward else ("src_id", "dst_id")
    typed = "AND r.type = %(type)s" if type is not None else ""
    params = {"id": entity_id, "type": type, "depth": depth, "max": RELATED_MAX}
    nodes = _rows(
        conn,
        f"""
        WITH RECURSIVE walk (entity_id, depth) AS (
            SELECT e.entity_id, 0 FROM entity e
            WHERE e.entity_id = %(id)s AND {access.clause("e.access_class", place="e.entity_id")}
          UNION
            SELECT r.{there}, w.depth + 1
            FROM walk w JOIN relation r ON r.{here} = w.entity_id JOIN entity o ON o.entity_id = r.{there}
            WHERE w.depth < %(depth)s AND {existing("o")} {typed}
              AND {access.clause("r.access_class")} AND {access.clause("o.access_class", place="o.entity_id")}
        )
        SELECT e.entity_id, e.type, e.name, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat, n.depth
        FROM (SELECT entity_id, min(depth) AS depth FROM walk GROUP BY entity_id) n
        JOIN entity e ON e.entity_id = n.entity_id
        CROSS JOIN LATERAL (SELECT {_POINT.format(g="e.geom")} AS pt) p
        ORDER BY n.depth, e.entity_id LIMIT %(max)s
        """,
        params,
    )
    if not nodes:
        return None
    edges = _rows(
        conn,
        f"""
        SELECT r.src_id, r.dst_id, r.type, r.weight FROM relation r
        WHERE r.src_id = ANY(%(ids)s) AND r.dst_id = ANY(%(ids)s) {typed} AND {access.clause("r.access_class")}
        ORDER BY r.src_id, r.dst_id, r.type
        """,
        {"ids": [n["entity_id"] for n in nodes], "type": type},
    )
    return {"nodes": nodes, "edges": edges}


# ------------------------------------------------------------------ series
_SERIES = """
    SELECT s.series_id, s.key, s.source_id, so.name AS source, s.entity_id, qn.code AS quantity, s.variable,
           NULLIF(NULLIF(s.meta ->> 'name', s.variable), s.statistic) AS name,
           s.unit, s.statistic, EXTRACT(epoch FROM s.period)::float8 AS period_s, s.time_label, s.time_source,
           s.kind, s.official, s.access_class, s.first_ts, {last} AS last_ts, s.n_obs{place}{more}
    FROM series s JOIN source so ON so.source_id = s.source_id
    LEFT JOIN quantity qn ON qn.quantity_id = s.quantity_id{joins}
"""
# the loader lets series.last_ts fall up to an hour behind; series_latest is exact
_LAST = "greatest(s.last_ts, l.ts)"
# the name of the series' place, when the caller may see the place, and whether it has a position
_PLACE = """,
           (SELECT e.name FROM entity e WHERE e.entity_id = s.entity_id AND {seen}) AS place,
           EXISTS (SELECT 1 FROM entity e WHERE e.entity_id = s.entity_id AND e.geom IS NOT NULL AND {seen}) AS on_map"""
# the latest value of a series; a value whose flag masks is left out, its time stays
_LATEST_COLUMNS = """,
           l.ts AS latest_ts, CASE WHEN f.masks THEN NULL ELSE l.value END AS latest_value, l.flag AS latest_flag,
           l.prev_ts, l.prev_value"""
_LATEST_JOINS = """
    LEFT JOIN series_latest l ON l.series_id = s.series_id LEFT JOIN flag f ON f.flag_id = l.flag"""


# a word of the search: in the key, the provider's variable, the quantity's names or the place's name
_MATCH = """(s.key ILIKE %(q)s OR s.variable ILIKE %(q)s OR qn.name_en ILIKE %(q)s OR qn.name_sl ILIKE %(q)s
     OR EXISTS (SELECT 1 FROM entity e WHERE e.entity_id = s.entity_id AND e.name ILIKE %(q)s))"""


def _browse_where(filters: Mapping[str, str | None], q: str | None) -> tuple[list[str], dict[str, Any]]:
    where: list[str] = []
    params: dict[str, Any] = {}
    for column, name in (("so.domain", "domain"), ("so.name", "source")):
        if filters.get(name) is not None:
            where.append(f"{column} = %({name})s")
            params[name] = filters[name]
    if filters.get("quantity") == "-":
        where.append("s.quantity_id IS NULL")
    elif filters.get("quantity") is not None:
        where.append("qn.code = %(quantity)s")
        params["quantity"] = filters["quantity"]
    if q:
        where.append(_MATCH)
        params["q"] = like(q)
    return where, params


def catalogue(conn: Conn, access: Access, *, q: str | None = None) -> list[Row]:
    """The series the caller sees, counted by domain, quantity and source: the paths of the
    catalogue's graph. A few hundred rows; a series of no quantity counts under ``-``."""
    more, params = _browse_where({}, q)
    where = " AND ".join([access.clause("s.access_class", "s.source_id", "s.entity_id"), _IS_SERIES, *more])
    return _rows(
        conn,
        f"""
        SELECT so.domain, coalesce(qn.code, '-') AS quantity, so.name AS source,
               count(*) AS n_series, sum(coalesce(s.n_obs, 0))::bigint AS n_obs
        FROM series s JOIN source so ON so.source_id = s.source_id
        LEFT JOIN quantity qn ON qn.quantity_id = s.quantity_id
        WHERE {where}
        GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
        """,
        params,
    )


def variables(
    conn: Conn, access: Access, source: str, *, quantity: str | None = None, q: str | None = None, limit: int = 200
) -> list[Row]:
    """A source's variables the caller sees, with their series, values and the time they cover;
    the most series first. ``name`` is what the registry calls them, where all of a variable's series
    have the same name. The window function counts what ``limit`` leaves out."""
    more, params = _browse_where({"source": source, "quantity": quantity}, q)
    where = " AND ".join([access.clause("s.access_class", "s.source_id", "s.entity_id"), _IS_SERIES, *more])
    params["limit"] = limit
    return _rows(
        conn,
        f"""
        SELECT coalesce(s.variable, '-') AS variable, coalesce(qn.code, '-') AS quantity, min(s.unit) AS unit,
               CASE WHEN count(s.meta ->> 'name') = count(*) AND min(s.meta ->> 'name') = max(s.meta ->> 'name')
                    THEN NULLIF(min(s.meta ->> 'name'), min(s.variable)) END AS name,
               count(*) AS n_series, sum(coalesce(s.n_obs, 0))::bigint AS n_obs,
               min(s.first_ts) AS first_ts, max(s.last_ts) AS last_ts, count(*) OVER () AS n_variables
        FROM series s JOIN source so ON so.source_id = s.source_id
        LEFT JOIN quantity qn ON qn.quantity_id = s.quantity_id
        WHERE {where}
        GROUP BY 1, 2 ORDER BY count(*) DESC, 1 LIMIT %(limit)s
        """,
        params,
    )


# ------------------------------------------------------------------ the base map
VEIL_KM = (10, 13, 17, 22, 28, 35, 44, 55, 70)


def map_base(conn: Conn, access: Access, *, tolerance: float = 0.003) -> dict[str, Any]:
    """What the overview map draws beneath the data, simplified to a few thousand points: the
    country's outline (the union of the municipalities), the municipalities and the larger rivers
    (over 40 km), each drawn on to where its water goes: the Poljanska Sora is long enough and the
    Sora, its last 10 km to the Sava, is a watercourse of its own. Geometries as GeoJSON text with
    five decimals (about a metre)."""
    clause = access.clause("e.access_class", place="e.entity_id")
    country = _rows(
        conn,
        f"""
        SELECT ST_AsGeoJSON(ST_SimplifyPreserveTopology(ST_Union(e.geom), %(tol)s), 5) AS geometry
        FROM entity e WHERE e.type = 'municipality' AND {clause}
        """,
        {"tol": tolerance / 2},
    )
    municipalities = _rows(
        conn,
        f"""
        SELECT e.entity_id, e.name, ST_AsGeoJSON(ST_SimplifyPreserveTopology(e.geom, %(tol)s), 5) AS geometry,
               (SELECT round(sum(g.total * CASE WHEN ST_Within(g.geom, e.geom) THEN 1
                                    ELSE ST_Area(ST_Intersection(g.geom, e.geom)) / ST_Area(g.geom) END))::int
                  FROM pop_grid g WHERE g.geom && e.geom AND ST_Intersects(g.geom, e.geom)
                   AND g.year = (SELECT max(year) FROM pop_grid)) AS residents
        FROM entity e WHERE e.type = 'municipality' AND {clause} ORDER BY e.entity_id
        """,
        {"tol": tolerance},
    )
    rivers = _rows(
        conn,
        f"""
        WITH RECURSIVE drawn AS (
            SELECT e.entity_id FROM entity e
            WHERE e.type = 'watercourse' AND {clause} AND ST_Length(e.geom::geography) > 40000
            UNION
            SELECT e.entity_id FROM drawn d
            JOIN relation r ON r.src_id = d.entity_id AND r.type = 'upstream_of' AND r.source = 'derived:river_network'
            JOIN entity e ON e.entity_id = r.dst_id
            WHERE e.type = 'watercourse' AND {clause} AND {access.clause("r.access_class")}
        )
        SELECT e.entity_id, e.name, ST_AsGeoJSON(ST_Simplify(e.geom, %(tol)s), 5) AS geometry
        FROM drawn JOIN entity e USING (entity_id) ORDER BY e.entity_id
        """,
        {"tol": tolerance},
    )
    # rounded bands outside the border for the map's veil, which fades in with each band (as in the old app);
    # buffered in metres in the Slovenian grid (D96/TM, EPSG:3794), from a simplified outline: 2.5 s, not 9
    bands = _rows(
        conn,
        f"""
        WITH c AS (
            SELECT ST_Transform(ST_SimplifyPreserveTopology(ST_Union(e.geom), %(tol)s), 3794) AS g
            FROM entity e WHERE e.type = 'municipality' AND {clause}
        )
        SELECT d.km, ST_AsGeoJSON(ST_SimplifyPreserveTopology(
                   ST_Transform(ST_Buffer(c.g, d.km * 1000, 'quad_segs=12'), 4326), %(tol)s), 4) AS geometry
        FROM c, unnest(%(km)s::int[]) AS d(km) WHERE c.g IS NOT NULL ORDER BY d.km
        """,
        {"tol": tolerance, "km": list(VEIL_KM)},
    )
    return {
        "country": country[0]["geometry"] if country and country[0]["geometry"] else None,
        "municipalities": municipalities,
        "rivers": rivers,
        "bands": bands,
    }


def map_roads(conn: Conn, *, tolerance: float = 0.002) -> list[Row]:
    """The public roads of a map of the whole country, one line of many parts per kind: ``motorway``
    (motorways and expressways, class 1-2) and ``main`` (class 3-4). Stretches under 250 m between
    two junctions, mostly ramps, are left out: they cannot be seen at this scale."""
    return _rows(
        conn,
        """
        WITH merged AS (
            SELECT class <= 2 AS motorway, (ST_Dump(ST_LineMerge(ST_Collect(geom)))).geom AS geom
            FROM road_edge WHERE class <= 4 AND public_road GROUP BY 1
        )
        SELECT CASE WHEN motorway THEN 'motorway' ELSE 'main' END AS kind,
               ST_AsGeoJSON(ST_Collect(ST_Simplify(geom, %(tol)s)), 4) AS geometry
        FROM merged WHERE ST_Length(geom::geography) > 250 GROUP BY motorway ORDER BY motorway
        """,
        {"tol": tolerance},
    )


def map_grid(conn: Conn, access: Access, *, tolerance: float = 0.0005) -> dict[str, list[Row]]:
    """The transmission grid for a map of its own: the lines with their voltage, the substations and the
    large plants. A line without a name says between which two substations it runs, where its ties give
    exactly two; with one or with three nothing is said. ``source``: the names of those to credit."""
    seen = access.clause("e.access_class", place="e.entity_id")
    source = "array_remove(ARRAY[split_part(e.attrs->>'origin', ':', 1), e.attrs->'register'->>'source', e.attrs->'power'->>'source'], NULL) AS source"
    lines = _rows(
        conn,
        f"""
        SELECT e.entity_id, e.name, coalesce(e.attrs->'register' ? 'unnamed', false) AS unnamed,
               (e.attrs->'register'->>'voltage_kv')::int AS voltage_kv,
               CASE WHEN e.attrs->'register' ? 'unnamed' AND cardinality(ties.names) = 2 AND ties.names[1] <> ties.names[2] THEN ties.names ELSE '{{}}' END AS between,
               ST_AsGeoJSON(ST_SimplifyPreserveTopology(e.geom, %(tol)s), 4) AS geometry, {source}
        FROM entity e
        CROSS JOIN LATERAL (
            SELECT coalesce(array_agg(s.name ORDER BY s.name, s.entity_id), '{{}}') AS names
            FROM entity s
            WHERE s.type = 'substation' AND {access.clause("s.access_class")}
              AND s.entity_id IN (SELECT dst_id FROM relation WHERE type = 'connects' AND src_id = e.entity_id
                                  UNION SELECT src_id FROM relation WHERE type = 'connects' AND dst_id = e.entity_id)
        ) ties
        WHERE e.type = 'power_line' AND e.geom IS NOT NULL AND {seen}
        ORDER BY voltage_kv NULLS FIRST, e.entity_id
        """,
        {"tol": tolerance},
    )
    places = _rows(
        conn,
        f"""
        SELECT e.entity_id, e.type, e.name, ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat,
               {plants.kind()} AS plant_kind, {plants.power()} AS power_mw, {plants.power_source()} AS power_source, {source}
        FROM entity e CROSS JOIN LATERAL (SELECT {_POINT.format(g="e.geom")} AS pt) p
        WHERE e.type IN ('substation', 'power_plant') AND {existing("e")} AND e.geom IS NOT NULL AND {seen}
        ORDER BY e.entity_id
        """,
        {},
    )
    return {
        "lines": lines,
        "substations": [r for r in places if r["type"] == "substation"],
        "plants": [r for r in places if r["type"] == "power_plant"],
    }


# a hundred thousand road stretches: too many to list; those that are a point (travel times) stay
STRETCHES = ("road_segment",)
UNPLACED_MAX = 5000


def map_sites(conn: Conn, access: Access, *, municipalities: list[int] | None = None) -> dict[str, list[Row]]:
    """Every place with series the caller may see: where it is (a point on a polygon's surface) and
    its series counted by kind and source, with the newest end of any of them. Places without a
    position come apart, up to ``UNPLACED_MAX``. Road stretches are left out of both: they are lines of
    the map of objects. ``domain`` is said only where a source of waters has a pure weather station. ``municipalities``: only those in one of them,
    none without a position, and only series with a value of the last two years (``RECENT``)."""
    seen = f"{existing('e')} AND {access.clause('e.access_class', place='e.entity_id')} AND {access.clause('s.access_class', 's.source_id', 's.entity_id')}"
    if municipalities is not None:
        seen += f" AND {places_in_towns('e', access)} AND {_LAST} >= {RECENT}"
    limits = {"skip": list(STRETCHES), "towns": municipalities}
    grouped = f"""
        SELECT e.entity_id, s.kind, so.name AS source, count(*) AS n,
               CASE WHEN so.domain = 'hydro' AND e.attrs->>'kind' = 'meteo' THEN 'meteo' END AS domain,
               max({_LAST}) FILTER (WHERE {_LAST} < now() + interval '3 hours') AS last_ts
        FROM entity e JOIN series s ON s.entity_id = e.entity_id JOIN source so ON so.source_id = s.source_id
        LEFT JOIN series_latest l ON l.series_id = s.series_id
        WHERE {seen} AND %(placed)s = (e.geom IS NOT NULL)
          AND {_IS_SERIES} AND (NOT e.type = ANY(%(skip)s) OR GeometryType(e.geom) = 'POINT')
        GROUP BY 1, 2, 3, so.domain
    """
    query = f"""
        WITH g AS ({grouped})
        SELECT e.entity_id, e.name, e.type,
               ST_X(p.pt) AS lon, ST_Y(p.pt) AS lat,
               sum(g.n)::int AS n_series, max(g.last_ts) AS last_ts,
               json_agg(json_build_object('kind', g.kind, 'source', g.source, 'n', g.n, 'domain', g.domain)
                        ORDER BY g.n DESC) AS groups
        FROM g JOIN entity e ON e.entity_id = g.entity_id
        CROSS JOIN LATERAL (
            SELECT CASE WHEN e.geom IS NULL THEN NULL
                        WHEN GeometryType(e.geom) = 'POINT' THEN e.geom ELSE ST_PointOnSurface(e.geom) END AS pt
        ) p
        GROUP BY e.entity_id, p.pt
        ORDER BY e.entity_id
        LIMIT %(limit)s
    """
    sites = _rows(conn, query, {"placed": True, "limit": 1_000_000, **limits})
    unplaced = _rows(conn, query, {"placed": False, "limit": UNPLACED_MAX, **limits})
    return {"sites": sites, "unplaced": unplaced}


def series(
    conn: Conn,
    access: Access,
    *,
    source: str | None = None,
    quantity: str | None = None,
    entity: int | None = None,
    kind: str | None = None,
    official: bool | None = None,
    q: str | None = None,
    domain: str | None = None,
    variable: str | None = None,
    after: int = 0,
    limit: int = 100,
    latest: bool = False,
    of_existing: bool = False,
    municipalities: list[int] | None = None,
) -> list[Row]:
    """Series by source, quantity, entity, kind, domain and words of their key, variable, place or
    quantity. ``latest``: with the latest value. ``quantity="-"``: series of no quantity. The readings of road
    sections are no series: they come only for one entity, or when their kind is asked for. ``of_existing``: without
    those of places that have ended. ``municipalities``: of places in one of them."""
    where = [access.clause("s.access_class", "s.source_id", "s.entity_id"), "s.series_id > %(after)s"]
    if of_existing:
        where.append(f"NOT EXISTS (SELECT 1 FROM entity x WHERE x.entity_id = s.entity_id AND NOT {existing('x')})")
    if entity is None and kind is None:
        where.append(_IS_SERIES)
    params: dict[str, Any] = {"after": after, "limit": limit}
    if municipalities is not None:
        where.append(
            f"s.entity_id IN (SELECT e.entity_id FROM entity e WHERE {places_in_towns('e', access)} "
            f"AND {existing('e')} AND {access.clause('e.access_class', place='e.entity_id')})"
        )
        params["towns"] = municipalities
    if quantity == "-":
        where.append("s.quantity_id IS NULL")
        quantity = None
    for column, value in (
        ("so.name", source),
        ("qn.code", quantity),
        ("s.entity_id", entity),
        ("s.kind", kind),
        ("so.domain", domain),
        ("s.variable", variable),
    ):
        if value is not None:
            name = column.split(".")[1] + "_"
            where.append(f"{column} = %({name})s")
            params[name] = value
    if official is not None:
        where.append("s.official" if official else "NOT s.official")
    if q:
        where.append(_MATCH)
        params["q"] = like(q)
    query = _SERIES.format(
        place=_PLACE.format(seen=access.clause("e.access_class", place="e.entity_id")),
        last=_LAST if latest else "s.last_ts",
        more=_LATEST_COLUMNS if latest else "",
        joins=_LATEST_JOINS if latest else "",
    )
    return _rows(conn, f"{query} WHERE {' AND '.join(where)} ORDER BY s.series_id LIMIT %(limit)s", params)


def series_in(conn: Conn, access: Access, series_ids: Sequence[int], municipalities: list[int]) -> list[int]:
    """Those of the series that the caller may see whose place, seen too, lies in one of the municipalities."""
    rows = conn.execute(
        f"""SELECT s.series_id FROM series s JOIN entity e ON e.entity_id = s.entity_id
             WHERE s.series_id = ANY(%(ids)s) AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
               AND {existing("e")} AND {access.clause("e.access_class", place="e.entity_id")} AND {places_in_towns("e", access)} ORDER BY s.series_id""",
        {"ids": list(series_ids), "towns": municipalities},
    ).fetchall()
    return [int(i) for (i,) in rows]


def series_one(conn: Conn, access: Access, *, series_id: int | None = None, key: str | None = None) -> Row | None:
    """One series by its id or its key, with its latest value and what the registry kept beside it."""
    if (series_id is None) == (key is None):
        raise ValueError("name the series by its id or by its key, not both")
    by = "s.series_id = %(id)s" if series_id is not None else "s.key = %(key)s"
    query = _SERIES.format(
        place=_PLACE.format(seen=access.clause("e.access_class", place="e.entity_id")),
        last=_LAST,
        more=_LATEST_COLUMNS + ", s.meta",
        joins=_LATEST_JOINS,
    )
    found = _rows(
        conn,
        f"{query} WHERE {by} AND {access.clause('s.access_class', 's.source_id', 's.entity_id')}",
        {"id": series_id, "key": key},
    )
    return found[0] if found else None


# of a series that reaches into the future, such as tomorrow's price: the last two values of the past week, the newer one
# holds now. A time stamp may be the end of its period, so up to an hour ahead is still now
_OF_NOW = """
    SELECT l.series_id, o.ts, CASE WHEN f.masks THEN NULL ELSE o.value END AS value, o.flag FROM series_latest l
     CROSS JOIN LATERAL (SELECT ts, value, flag FROM obs WHERE series_id = l.series_id AND value IS NOT NULL
                            AND ts <= now() AND ts > now() - interval '7 days' ORDER BY ts DESC LIMIT 2) o
      LEFT JOIN flag f ON f.flag_id = o.flag
     WHERE l.series_id = ANY(%s) AND l.ts > now() + interval '1 hour' ORDER BY 1, 2 DESC"""


def series_with_latest(conn: Conn, access: Access, series_ids: Sequence[int]) -> list[Row]:
    """Of these ids, the series the caller may see, each with its latest value; of one that reaches into the future the
    value that holds now, where the past week has one."""
    query = _SERIES.format(
        place=_PLACE.format(seen=access.clause("e.access_class", place="e.entity_id")),
        last=_LAST,
        more=_LATEST_COLUMNS,
        joins=_LATEST_JOINS,
    )
    rows = _rows(
        conn,
        f"{query} WHERE s.series_id = ANY(%(ids)s) AND {access.clause('s.access_class', 's.source_id', 's.entity_id')} "
        "ORDER BY s.series_id",
        {"ids": list(series_ids)},
    )
    past: dict[int, list[Row]] = {}
    for r in _rows(conn, _OF_NOW, [[r["series_id"] for r in rows]]):
        past.setdefault(r["series_id"], []).append(r)
    for row in rows:
        if of := past.get(row["series_id"]):
            before = of[1] if len(of) > 1 else {"ts": None, "value": None}
            row |= {
                "latest_ts": of[0]["ts"],
                "latest_value": of[0]["value"],
                "latest_flag": of[0]["flag"],
                "prev_ts": before["ts"],
                "prev_value": before["value"],
            }
    return rows


def visible_series(conn: Conn, access: Access, series_ids: Sequence[int]) -> list[Row]:
    """Of these ids, the series the caller may read, with what a reader of their values needs.
    Whoever reads values for somebody else (``store.read``) passes only the ids this gives."""
    return _rows(
        conn,
        f"""
        SELECT s.series_id, s.key, s.source_id, s.unit, s.period, s.first_ts, s.last_ts, s.n_obs
        FROM series s WHERE s.series_id = ANY(%(ids)s) AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
        ORDER BY s.series_id
        """,
        {"ids": sorted({int(i) for i in series_ids})},
    )


def series_of_keys(conn: Conn, access: Access, keys: Sequence[str]) -> dict[str, Row]:
    """The series of these keys that the caller sees: {key: series_id, source_id, entity_id, unit}."""
    found = _rows(
        conn,
        f"""SELECT s.key, s.series_id, s.source_id, s.entity_id, s.unit FROM series s
             WHERE s.key = ANY(%s) AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}""",
        [list(keys)],
    )
    return {r["key"]: r for r in found}


def entities_of_codes(conn: Conn, access: Access, scheme: str, codes: Sequence[str]) -> dict[str, int]:
    """The entities the caller sees that have one of these codes: {code: entity_id}."""
    found = _rows(
        conn,
        f"""SELECT x.code, x.entity_id FROM entity_xref x JOIN entity e USING (entity_id)
             WHERE x.scheme = %s AND x.code = ANY(%s) AND {access.clause("e.access_class", place="e.entity_id")}""",
        [scheme, list(codes)],
    )
    return {r["code"]: r["entity_id"] for r in found}


def line_entities(conn: Conn, access: Access, ids: Sequence[int]) -> set[int]:
    """Of these entities, the power lines the caller sees."""
    found = _rows(
        conn,
        f"""SELECT e.entity_id FROM entity e WHERE e.entity_id = ANY(%s) AND e.type = 'power_line'
               AND {access.clause("e.access_class", place="e.entity_id")}""",
        [list(ids)],
    )
    return {r["entity_id"] for r in found}


def marked(
    conn: Conn, access: Access, keys: Sequence[str], flag: str, start: dt.datetime, end: dt.datetime
) -> list[tuple[str, dt.datetime]]:
    """The values of these series that carry this flag, ``start <= ts < end``: (key, time)."""
    found = _rows(
        conn,
        f"""SELECT s.key, o.ts FROM series s JOIN obs o USING (series_id) JOIN flag f ON f.flag_id = o.flag
             WHERE s.key = ANY(%s) AND f.code = %s AND o.ts >= %s AND o.ts < %s
               AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}""",
        [list(keys), flag, start, end],
    )
    return [(r["key"], r["ts"]) for r in found]


def network_stations(
    conn: Conn,
    access: Access,
    source: str,
    variable: str,
    start: Any,
    end: Any,
    fewest: int,
    entities: Sequence[int] | None = None,
) -> list[Row]:
    """The stations of a network that the caller sees, west first, each with the middle of its readings between two
    times and where 8 of 10 lie (``low``, ``middle``, ``high``), and the middle from 12 to 15 UTC
    (``afternoon``). Stations with fewer readings than ``fewest`` are left out."""
    return _rows(
        conn,
        f"""WITH s AS (SELECT s.series_id, s.source_id, s.entity_id FROM series s JOIN source so USING (source_id)
                        WHERE so.name = %(source)s AND s.variable = %(variable)s AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
                          AND (%(entities)s::bigint[] IS NULL OR s.entity_id = ANY(%(entities)s::bigint[]))),
                 m AS (SELECT o.series_id, percentile_cont(ARRAY[0.1, 0.5, 0.9]) WITHIN GROUP (ORDER BY o.value) AS p,
                              percentile_cont(0.5) WITHIN GROUP (ORDER BY o.value)
                                FILTER (WHERE extract(hour FROM o.ts AT TIME ZONE 'UTC') BETWEEN 12 AND 14) AS afternoon
                         FROM obs o LEFT JOIN flag f ON f.flag_id = o.flag
                        WHERE o.series_id = ANY(ARRAY(SELECT series_id FROM s)) AND o.ts >= %(start)s AND o.ts < %(end)s
                          AND o.value IS NOT NULL AND NOT coalesce(f.masks, false)
                        GROUP BY 1 HAVING count(*) >= %(fewest)s)
            SELECT s.series_id, s.source_id, e.entity_id, e.name, ST_X(e.geom) AS lon, ST_Y(e.geom) AS lat,
                   m.p[1] AS low, m.p[2] AS middle, m.p[3] AS high, m.afternoon
              FROM s JOIN m USING (series_id) JOIN entity e USING (entity_id)
             WHERE GeometryType(e.geom) = 'POINT' AND {access.clause("e.access_class", place="e.entity_id")}
             ORDER BY ST_X(e.geom), s.series_id""",
        {"source": source, "variable": variable, "start": start, "end": end, "fewest": fewest,
         "entities": None if entities is None else list(entities)},
    )  # fmt: skip


__all__ = [
    "RELATED_MAX",
    "catalogue",
    "entities",
    "entity",
    "like",
    "map_base",
    "map_sites",
    "network_stations",
    "quantities",
    "quantity_id",
    "related",
    "series",
    "series_of_keys",
    "series_one",
    "sources",
    "variables",
    "visible_series",
]


def newest(conn: Conn, access: Access, key: str) -> Row | None:
    """The newest value of a series that no flag hides, or None: series_id, source_id, ts, value."""
    found = _rows(
        conn,
        f"""
        SELECT s.series_id, s.source_id, l.ts, l.value FROM series s JOIN series_latest l USING (series_id)
          LEFT JOIN flag f ON f.flag_id = l.flag
         WHERE s.key = %s AND l.value IS NOT NULL AND NOT coalesce(f.masks, false)
           AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}""",
        [key],
    )
    return found[0] if found else None


def by_day(conn: Conn, access: Access, keys: Sequence[str]) -> list[Row]:
    """The series of these keys that the caller sees, in this order, each with ``days``: {day (UTC): mean of its readings}.
    What a flag hides is left out. The numbers are looked up first (see ``level_by_day``)."""
    found = _rows(
        conn,
        f"""SELECT s.key, s.series_id, s.source_id, s.entity_id, s.unit FROM series s
             WHERE s.key = ANY(%s) AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}""",
        [list(keys)],
    )
    days: dict[int, dict[Any, float]] = {r["series_id"]: {} for r in found}
    for r in _rows(
        conn,
        """SELECT o.series_id, (o.ts AT TIME ZONE 'UTC')::date AS day, avg(o.value) AS value
             FROM obs o LEFT JOIN flag f ON f.flag_id = o.flag
            WHERE o.series_id = ANY(%s::int[]) AND o.ts >= '1800-01-01' AND o.value IS NOT NULL AND NOT coalesce(f.masks, false)
            GROUP BY 1, 2""",
        [list(days)],
    ):
        days[r["series_id"]][r["day"]] = float(r["value"])
    return [{**r, "days": days[r["series_id"]]} for r in sorted(found, key=lambda r: list(keys).index(r["key"]))]


def by_code(conn: Conn, access: Access, scheme: str, code: str) -> int | None:
    """The entity that a scheme knows by this code."""
    found = _rows(
        conn,
        f"""SELECT x.entity_id FROM entity_xref x JOIN entity e USING (entity_id)
             WHERE x.scheme = %s AND x.code = %s AND {access.clause("e.access_class", place="e.entity_id")}""",
        [scheme, code],
    )
    return int(found[0]["entity_id"]) if found else None


def level_by_day(
    conn: Conn, access: Access, daily: list[str], readings: list[str]
) -> tuple[dict[Any, float], set[int]]:
    """({day: value}, sources): the daily series as they are, and where they end the mean of the readings of a local day.
    The numbers of the series are looked up first: ``obs`` has thousands of chunks, and joined to ``series`` by the key it
    took 6 s instead of 0.1 s."""
    mine = _rows(
        conn,
        f"""SELECT series_id, source_id, key FROM series s
             WHERE key = ANY(%s) AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}""",
        [[*daily, *readings]],
    )
    source = {r["series_id"]: r["source_id"] for r in mine}
    rows = _rows(
        conn,
        """
        SELECT CASE WHEN m.daily THEN (o.ts AT TIME ZONE 'UTC')::date ELSE (o.ts AT TIME ZONE 'Europe/Ljubljana')::date END AS day,
               m.daily, avg(o.value) AS value, array_agg(DISTINCT o.series_id) AS series
          FROM (SELECT series_id, ts, value, flag FROM obs
                 WHERE series_id = ANY(%(all)s::int[]) AND ts >= '1900-01-01' AND value IS NOT NULL) o
          CROSS JOIN LATERAL (SELECT o.series_id = ANY(%(daily)s::int[]) AS daily) m
          LEFT JOIN flag f ON f.flag_id = o.flag
         WHERE NOT coalesce(f.masks, false)
         GROUP BY 1, 2 ORDER BY m.daily""",
        {"all": list(source), "daily": [r["series_id"] for r in mine if r["key"] in daily]},
    )
    # the checked value of a day comes last and wins over the mean of its readings
    return {r["day"]: float(r["value"]) for r in rows}, {int(source[i]) for r in rows for i in r["series"]}
