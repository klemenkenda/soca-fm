"""Places with a single road in (docs/DEPENDENCY-MODEL.md §4.2): ``depends_on`` from settlements and
critical assets to the stretch of road whose closure alone cuts them off.

The graph is that of ``road_edge``, public roads only. An edge without which the graph falls apart is a
bridge in the sense of graph theory. Seen from the core, the largest part that no single closure can
split, the rest hangs on such edges like a tree, and whatever hangs behind an edge depends on it.

- Residents of a home stand at the nearer end of the nearest public road. A settlement depends on an edge
  when at least ``SHARE`` of its residents on the graph are behind it.
- Consecutive edges with the same places behind them are one ``road_segment`` entity: closing any of
  them does the same. ``road_access.people`` are the residents behind its first edge, all those whom a
  closure anywhere on it can touch.
- A road that ends within ``GAP`` metres of another is taken as joined to it. The cadastre leaves such
  gaps, and to miss a single access is better than to invent one.
- A road of a class up to ``ABROAD`` that ends within ``BORDER`` metres of the national border goes on in the
  neighbouring country, and all such roads are joined there: a place with a road across the border has two.
- ``minor_road``: a forest or uncategorised road, or a public path that ends at the border, leads round at
  least one edge of the stretch. Whether it carries a car is not known.
- A bridge or tunnel on such a stretch is depended on like the stretch itself.

What several closures together do is not here: scenario type 2 computes it.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

import psycopg

from soca_fm.store.existing import existing

from .roads import REGISTER

Conn = psycopg.Connection[Any]
SCHEME = "road_access"  # code: <ext_id>:<part> of every edge of the stretch
SOURCE = "derived:road_graph"
SHARE = 0.9
GAP = 5
BORDER = 30
ABROAD = 9  # of the roads up to this class that end at the border 9 of 10 go on, of public paths (10) one in three
OUTSIDE = -1  # the node that stands for the roads of the neighbouring countries
REACH = 1000  # metres from an asset to the public road
MINOR = (17, 18)  # forest road, uncategorised road
ASSETS = (
    "hospital",
    "health_centre",
    "care_home",
    "wastewater_plant",
    "gas_point",
    "airport",
    "substation",
    "fire_station",
    "police_station",
)
Edge = tuple[int, int, int, float]  # id (not 0), node, node, length
Tree = dict[int, tuple[int, int]]  # {bridge edge: (the one before it on the way to the core or 0, the part behind it)}


def _bridges(near: dict[int, list[tuple[int, int]]]) -> tuple[set[int], dict[int, int]]:
    """(the edges without which the graph falls apart, {node: the first node of its component}).
    Depth-first, without recursion: an edge is one when nothing below it reaches above it."""
    order: dict[int, int] = {}
    low: dict[int, int] = {}
    root_of: dict[int, int] = {}
    out: set[int] = set()
    for root in near:
        if root in order:
            continue
        order[root] = low[root] = len(order)
        root_of[root] = root
        stack = [(root, 0, iter(near[root]))]
        while stack:
            node, by, rest = stack[-1]
            for other, e in rest:
                if e == by:
                    continue
                if other in order:
                    low[node] = min(low[node], order[other])
                else:
                    order[other] = low[other] = len(order)
                    root_of[other] = root
                    stack.append((other, e, iter(near[other])))
                    break
            else:
                stack.pop()
                if stack:
                    above = stack[-1][0]
                    low[above] = min(low[above], low[node])
                    if low[node] > order[above]:
                        out.add(by)
    return out, root_of


def tree(edges: Iterable[Edge]) -> tuple[Tree, dict[int, int]]:
    """(the bridges of the largest component, {node: its part}). The core is part 0. A node outside the
    largest component is missing."""
    near: dict[int, list[tuple[int, int]]] = defaultdict(list)
    ends: dict[int, tuple[int, int, float]] = {}
    for e, a, b, m in edges:
        if a != b:
            ends[e] = (a, b, m)
            near[a].append((b, e))
            near[b].append((a, e))
    cuts, root_of = _bridges(near)
    size: dict[int, float] = defaultdict(float)
    for a, _b, m in ends.values():
        size[root_of[a]] += m
    if not size:
        return {}, {}
    main = max(size, key=lambda r: (size[r], -r))
    part: dict[int, int] = {}  # the parts that no single closure can split
    weight: list[float] = []
    for start in near:
        if start in part or root_of[start] != main:
            continue
        n = len(weight)
        weight.append(0.0)
        part[start] = n
        todo = [start]
        while todo:
            for other, e in near[todo.pop()]:
                if e not in cuts:
                    weight[n] += ends[e][2] / 2
                    if other not in part:
                        part[other] = n
                        todo.append(other)
    core = max(range(len(weight)), key=lambda i: (weight[i], -i))
    beyond: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for e in cuts:
        a, b, _m = ends[e]
        if a in part:
            beyond[part[a]].append((part[b], e))
            beyond[part[b]].append((part[a], e))
    number = {core: 0}
    out: Tree = {}
    walk = [(core, 0)]
    while walk:
        here, by = walk.pop()
        for other, e in beyond[here]:
            if e != by:
                number[other] = len(number)
                out[e] = (by, number[other])
                walk.append((other, e))
    return out, {n: number[p] for n, p in part.items()}


def behind(bridges: Tree, weights: dict[int, float], edge_of: dict[int, int] | None = None) -> dict[int, float]:
    """{bridge edge: the weight behind it}; ``weights``: {part: its weight}."""
    edge_of = edge_of or {part: e for e, (_up, part) in bridges.items()}
    out: dict[int, float] = defaultdict(float)
    for part, w in weights.items():
        e = edge_of.get(part, 0)
        while e:
            out[e] += w
            e = bridges[e][0]
    return dict(out)


_JOINS = """
WITH node AS (
  SELECT n, count(*) AS c, (array_agg(p))[1] AS p FROM (
    SELECT src_node AS n, ST_StartPoint(geom) AS p FROM road_edge WHERE public_road OR class = ANY(%(minor)s)
     UNION ALL SELECT dst_node, ST_EndPoint(geom) FROM road_edge WHERE public_road OR class = ANY(%(minor)s)) x GROUP BY n)
SELECT DISTINCT node.n, u.other
  FROM node JOIN road_edge e ON (e.public_road OR e.class = ANY(%(minor)s)) AND node.n NOT IN (e.src_node, e.dst_node)
       AND e.geom && ST_Expand(node.p, 0.0001) AND ST_DWithin(e.geom::geography, node.p::geography, %(gap)s)
  CROSS JOIN LATERAL (VALUES (e.src_node), (e.dst_node)) u(other) WHERE node.c = 1
"""
_BORDER = """
CREATE TEMP TABLE _border ON COMMIT DROP AS
SELECT ST_Subdivide(ST_Boundary(ST_Union(geom)), 64) AS geom FROM entity WHERE type = 'municipality';
CREATE INDEX ON _border USING gist (geom); ANALYZE _border
"""
_ABROAD = """
SELECT node.n, node.class FROM (
    SELECT n, min(class) AS class, (array_agg(p))[1] AS p FROM (
      SELECT src_node AS n, ST_StartPoint(geom) AS p, class FROM road_edge WHERE public_road
       UNION ALL SELECT dst_node, ST_EndPoint(geom), class FROM road_edge WHERE public_road) x
     GROUP BY n HAVING count(*) = 1) node
 WHERE EXISTS (SELECT 1 FROM _border b WHERE b.geom && ST_Expand(node.p, 0.001)
                  AND ST_DWithin(b.geom::geography, node.p::geography, %s))
 ORDER BY 1
"""
_NEAR = """
CROSS JOIN LATERAL (
  SELECT CASE WHEN ST_LineLocatePoint(r.geom, {g}) < 0.5 THEN r.src_node ELSE r.dst_node END AS node, r.geom
    FROM road_edge r WHERE r.public_road ORDER BY r.geom <-> {g} LIMIT 1) n
"""
HOMES = f"""
SELECT s.entity_id, n.node, sum(b.people)::float AS people, count(*) AS homes
  FROM building b JOIN entity s ON s.type = 'settlement' AND ST_Intersects(s.geom, b.geom)
  {_NEAR.format(g="b.geom")} WHERE b.people > 0 GROUP BY 1, 2
"""
_HOMES = f"CREATE TEMP TABLE _home ON COMMIT DROP AS {HOMES}"
_PLACED = f"""
SELECT e.entity_id, n.node FROM entity e {_NEAR.format(g="e.geom")}
 WHERE e.type = ANY(%s) AND {existing("e")} AND GeometryType(e.geom) = 'POINT' AND ST_DWithin(e.geom::geography, n.geom::geography, {REACH})
"""
_SEGMENTS = """
CREATE TEMP TABLE _seg ON COMMIT DROP AS
SELECT o.n, array_agg(r.ext_id || ':' || r.part ORDER BY r.ext_id, r.part) AS codes, sum(r.length_m) AS m,
       ST_Multi(ST_CollectionExtract(ST_LineMerge(ST_Collect(r.geom)), 2)) AS geom,
       (array_agg(r.name ORDER BY r.length_m DESC) FILTER (WHERE r.name IS NOT NULL))[1] AS name, NULL::bigint AS entity_id
  FROM _of o JOIN road_edge r USING (edge_id) GROUP BY o.n;
CREATE INDEX ON _seg USING gist (geom);
CREATE TEMP TABLE _held ON COMMIT DROP AS SELECT entity_id, code FROM entity_xref WHERE scheme = '{s}';
CREATE INDEX ON _held (code); ANALYZE _seg; ANALYZE _held;
UPDATE _seg s SET entity_id = (SELECT min(x.entity_id) FROM _held x WHERE x.code = ANY(s.codes));
UPDATE _seg s SET entity_id = NULL WHERE EXISTS (SELECT 1 FROM _seg o WHERE o.entity_id = s.entity_id AND o.n < s.n);
DELETE FROM entity e WHERE e.type = 'road_segment' AND e.entity_id IN (SELECT entity_id FROM _held)
   AND NOT EXISTS (SELECT 1 FROM _seg s WHERE s.entity_id = e.entity_id);
WITH made AS (
  INSERT INTO entity (type, name, geom, geom_quality, access_class, attrs)
  SELECT 'road_segment', coalesce(name, 'Cesta'), geom, 'exact', 'internal', jsonb_build_object('origin', '{s}:' || codes[1])
    FROM _seg WHERE entity_id IS NULL ORDER BY n RETURNING entity_id, attrs->>'origin' AS origin)
UPDATE _seg s SET entity_id = made.entity_id FROM made WHERE s.entity_id IS NULL AND made.origin = '{s}:' || s.codes[1];
DELETE FROM entity_xref WHERE scheme = '{s}';
INSERT INTO entity_xref (entity_id, scheme, code) SELECT entity_id, '{s}', unnest(codes) FROM _seg;
UPDATE entity e SET geom = s.geom, name = coalesce(s.name, 'Cesta'),
       attrs = e.attrs || jsonb_build_object('length_km', round((s.m / 1000)::numeric, 2), 'edges', cardinality(s.codes))
  FROM _seg s WHERE s.entity_id = e.entity_id
""".replace("{s}", SCHEME)
# a structure lies on the stretch when nearly all of it runs along the road, not across it
_ON = """
SELECT DISTINCT g.n, b.entity_id
  FROM _seg g JOIN entity b ON b.type IN ('bridge', 'tunnel') AND b.geom && ST_Expand(g.geom, 0.0001)
 WHERE ST_Length(b.geom) > 0 AND ST_DWithin(b.geom, g.geom, 0.0001)
   AND ST_Length(ST_Intersection(b.geom, ST_Buffer(g.geom::geography, 3)::geometry)) > 0.8 * ST_Length(b.geom)
"""
_LINKS = """
INSERT INTO relation (src_id, dst_id, type, attrs, source, access_class)
SELECT a, b, 'depends_on', jsonb_build_object('confidence', 'derived', 'resource', 'road', 'origin_date', %s::text),
       %s, 'internal' FROM _link
ON CONFLICT (src_id, dst_id, type) DO NOTHING
"""


def run(conn: Conn) -> dict[str, Any]:
    """Rebuild the single accesses from ``road_edge``. One transaction of the caller."""
    rows = conn.execute("SELECT edge_id, src_node, dst_node, length_m, public_road, class FROM road_edge").fetchall()
    public = [(e + 1, a, b, float(m)) for e, a, b, m, yes, _c in rows if yes]  # + 1: there may be an edge 0
    if not public:
        raise ValueError("no road graph: run `python -m soca_fm.infra roads` first")
    minor = [(e + 1, a, b, float(m)) for e, a, b, m, yes, c in rows if not yes and c in MINOR]
    sure = conn.execute(_JOINS, {"gap": GAP, "minor": [0]}).fetchall()
    gaps = conn.execute(_JOINS, {"gap": GAP, "minor": list(MINOR)}).fetchall()
    conn.execute(_BORDER)
    ends = conn.execute(_ABROAD, [BORDER]).fetchall()
    sure += [(n, OUTSIDE) for n, c in ends if c <= ABROAD]
    perhaps = [*sure, *gaps, *((n, OUTSIDE) for n, _c in ends)]
    joins, more = ([(-i, a, b, 0.0) for i, (a, b) in enumerate(pairs, 1)] for pairs in (sure, perhaps))
    bridges, part = tree([*public, *joins])
    still, _ = tree([*public, *more, *minor])
    places, crowd, off = _places(conn, bridges, part)

    # stretches: an edge joins the one before it when the same places are behind both
    first: dict[int, int] = {}
    for start in places:
        chain, e = [], start
        while e not in first:
            chain.append(e)
            up = bridges[e][0]
            if not up or places.get(up) != places[e]:
                first[e] = e
                break
            e = up
        for c in chain:
            first[c] = first[e]
    stretch: dict[int, list[int]] = defaultdict(list)
    for e in sorted(places):
        if e > 0:  # a gap is not a road that can close
            stretch[first[e]].append(e)
    out = _write(conn, stretch, places, bridges, first, crowd, still)
    crossings = sum(c <= ABROAD for _n, c in ends)
    return out | {"joined_gaps": len(joins) - crossings, "border_crossings": crossings, "places_not_on_the_graph": off}


def _places(conn: Conn, bridges: Tree, part: dict[int, int]) -> tuple[dict[int, set[int]], dict[int, float], int]:
    """({edge: what depends on it}, {edge: residents behind it}, how many places are not on the graph)."""
    conn.execute(_HOMES)
    at: dict[int, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    everybody: dict[int, float] = defaultdict(float)
    total: dict[int, float] = defaultdict(float)
    for place, node, n in conn.execute("SELECT entity_id, node, people FROM _home"):
        total[place] += n
        if node in part:
            at[place][part[node]] += n
            everybody[part[node]] += n
    edge_of = {p: e for e, (_up, p) in bridges.items()}
    off = {p for p, n in total.items() if p not in at or sum(at[p].values()) < 0.5 * n}
    places: dict[int, set[int]] = defaultdict(set)
    for place, weights in at.items():
        if place not in off:
            for e, n in behind(bridges, weights, edge_of).items():
                if n >= SHARE * sum(weights.values()):
                    places[e].add(place)
    for place, node in conn.execute(_PLACED, [list(ASSETS)]):
        if node not in part:
            off.add(place)
        else:
            for e in behind(bridges, {part[node]: 1.0}, edge_of):
                places[e].add(place)
    return dict(places), behind(bridges, everybody, edge_of), len(off)


def _write(
    conn: Conn,
    stretch: dict[int, list[int]],
    places: dict[int, set[int]],
    bridges: Tree,
    first: dict[int, int],
    crowd: dict[int, float],
    still: Tree,
) -> dict[str, Any]:
    heads = sorted(stretch)
    conn.execute("CREATE TEMP TABLE _of (n integer, edge_id integer) ON COMMIT DROP")
    with conn.cursor() as cur, cur.copy("COPY _of FROM STDIN") as copy:
        for n, h in enumerate(heads):
            for e in stretch[h]:
                copy.write_row((n, e - 1))
    conn.execute(_SEGMENTS)
    entity = dict(conn.execute("SELECT n, entity_id FROM _seg").fetchall())
    of = {h: entity[n] for n, h in enumerate(heads)}

    def parent(e: int) -> int | None:
        while e := bridges[e][0]:
            if first.get(e) in of:
                return int(of[first[e]])
        return None

    conn.execute("DELETE FROM road_access")
    conn.execute("DELETE FROM relation WHERE source = %s", [SOURCE])
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO road_access (entity_id, parent_id, people, minor_road) VALUES (%s, %s, %s, %s)",
            [
                (of[h], parent(h), max(crowd.get(e, 0.0) for e in stretch[h]), any(e not in still for e in stretch[h]))
                for h in heads
            ],
        )
    structures: dict[int, list[int]] = defaultdict(list)
    for n, b in conn.execute(_ON):
        structures[n].append(b)
    with conn.cursor() as cur:
        cur.executemany(
            "UPDATE road_access SET structures = %s WHERE entity_id = %s",
            [(sorted(bs), entity[n]) for n, bs in structures.items()],
        )
    links = {(p, t) for n, h in enumerate(heads) for p in places[h] for t in (of[h], *structures[n])}
    conn.execute("CREATE TEMP TABLE _link (a bigint, b bigint) ON COMMIT DROP")
    with conn.cursor() as cur, cur.copy("COPY _link FROM STDIN") as copy:
        for pair in sorted(links):
            copy.write_row(pair)
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [REGISTER]).fetchone()
    day = re.sub(r".*_(\d{4})(\d\d)(\d\d)\.zip", r"\1-\2-\3", held[0]) if held else None
    conn.execute(_LINKS, [day, SOURCE])
    kinds = conn.execute(
        "SELECT e.type, count(DISTINCT a) FROM _link JOIN entity e ON e.entity_id = a GROUP BY 1 ORDER BY 1"
    )
    return {
        "stretches": len(heads),
        "structures": len({b for bs in structures.values() for b in bs}),
        "links": len(links),
        "places": dict(kinds.fetchall()),
    }
