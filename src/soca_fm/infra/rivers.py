"""The river network from the hydrography register of DRSV, and the river gauges on it.

Input: the newest ``raw/drsv_hidro/files/lines_<yyyymmdd>.zip`` as the connector ``drsv_hidro``
wrote it; of it the shapefile of watercourses and relief channels (ditches are left out).

Three things are written:

1. ``river_edge``: every segment of the register with the node it starts and ends at. The register
   draws a segment in the direction of flow and ends it exactly where the next begins, so two
   segments share a node when their end points are equal to the centimetre. The table is replaced
   whole; ``register_import`` says which file it holds, and the same file is not imported twice.
2. A **watercourse** that has a name on some segment is an entity (type ``watercourse``, code
   ``drsv_vode:<VODE_ID>``). Its name is the one most of its length carries (the watercourse ``1``
   is called Sava Dolinka in its upper part and Sava below: it is the Sava); all names are in
   ``attrs.register.names``. Its line is the segments joined and simplified to 5 m; the exact lines
   are in ``river_edge``.
3. Relations, all with ``source = 'derived:river_network'`` and ``attrs.confidence = 'derived'``:

   ``upstream_of``  watercourse → watercourse   the first ends in the second
   ``measures``     gauge → watercourse         the gauge stands on it (``attrs.distance_m``)
   ``upstream_of``  gauge → gauge               the next gauge downstream (``attrs.river_km_between``)

A gauge (``monitoring_station`` of kind ``hydro``) is put on a watercourse that carries the name
the station gives as its water (``attrs.water_body``):

- a gauge whose own position is known (``geom_quality = 'exact'``): the nearest such segment within
  200 m;
- a gauge of which only the settlement is known (277 of 478 in December 2026, until ARSO's map
  service gives the coordinates again): the point of that river nearest to the settlement, within
  2 km. The order along the river then holds between settlements, not within one, and the
  kilometres are good to a kilometre or two. Such relations carry ``attrs.position = 'settlement'``.

A watercourse of exactly that name wins over one whose name only contains it (the station says
Bistrica, the register Mučka Bistrica: ``attrs.name = 'part'``). A gauge without a position or
without such a watercourse in reach is **not** put anywhere; ``gauges()`` returns those for a
person to look at. Downstream, where the water divides, the walk stays on the same watercourse,
else takes the main branch.

Idempotent: a second run over the same file writes nothing.
"""

from __future__ import annotations

import dataclasses
import logging
import math
import re
import struct
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from soca_fm.ingest import textutil
from soca_fm.store import db

from .shapefile import read_lines

log = logging.getLogger(__name__)
SOURCE = "drsv_hidro"
REGISTER = "drsv_hidro:lines"
STEM = "HIDRO5_LIN_PV_TIPTV1_2"
SCHEME = "drsv_vode"
DERIVED = "derived:river_network"
SRID = 3794
SNAP_M = 200.0  # a gauge whose own position is known
SETTLEMENT_M = 2000.0  # a gauge known only by the position of its settlement
SIMPLIFY_M = 5
NO_NAME = "0000"  # "0000 (zemljepisno ime v viru ni določeno)", and the code of "no hydrographic area"
NOT_SET = "9999"
KEEP = ("HLINPV_ID", "VODE_ID", "HMZ_ID", "IME", "VRSTA_ID", "OS_ID", "VTOK_ID", "STALN_ID", "SIRINA_ID", "TIPPREH_ID")  # fmt: skip
COLUMNS = ["edge_id", "ext_id", "part", "src_node", "dst_node", "watercourse", "name", "area", "kind", "main",
           "virtual", "permanent", "width_class", "crossing", "length_m", "geom"]  # fmt: skip
Conn = psycopg.Connection[Any]


def newest(data_dir: Path) -> Path | None:
    """The newest file of the lines on disk (the date is in the name)."""
    files = sorted((data_dir / "raw" / SOURCE / "files").glob("lines_*.zip"))
    return files[-1] if files else None


def _code(text: str) -> int | None:
    return None if text in ("", NOT_SET) else int(text)


def _ewkb(points: list[tuple[float, float]]) -> str:
    """A line in the register's grid, as PostGIS reads it from text."""
    flat = [c for p in points for c in p]
    return struct.pack(f"<BIII{len(flat)}d", 1, 0x20000002, SRID, len(points), *flat).hex()


def read(path: Path) -> Iterator[tuple[Any, ...]]:
    """The edges of one file, in the order of ``COLUMNS``. Nodes are numbered as they are met."""
    nodes: dict[tuple[int, int], int] = {}

    def node(p: tuple[float, float]) -> int:
        return nodes.setdefault((round(p[0] * 100), round(p[1] * 100)), len(nodes) + 1)

    edge_id = 0
    with zipfile.ZipFile(path) as archive:
        for line in read_lines(archive, STEM, keep=KEEP):
            a = line.attrs
            if not a["VODE_ID"]:
                raise ValueError(f"{path.name}: segment {a['HLINPV_ID']} names no watercourse")
            for part, points in enumerate(line.parts):
                if len(points) < 2:
                    continue
                edge_id += 1
                yield (
                    edge_id,
                    a["HLINPV_ID"],
                    part,
                    node(points[0]),
                    node(points[-1]),
                    a["VODE_ID"],
                    None if a["IME"].startswith(NO_NAME) or not a["IME"] else a["IME"],
                    None if a["HMZ_ID"] in ("", NO_NAME) else a["HMZ_ID"],
                    int(a["VRSTA_ID"]),
                    a["VTOK_ID"] == "1",
                    a["OS_ID"] == "2",
                    a["STALN_ID"] == "4",
                    _code(a["SIRINA_ID"]),
                    _code(a["TIPPREH_ID"]),
                    round(sum(math.dist(points[i], points[i + 1]) for i in range(len(points) - 1)), 2),
                    _ewkb(points),
                )


_STAGE = f"""
CREATE TEMP TABLE _edge (
  edge_id integer PRIMARY KEY, ext_id text, part smallint, src_node integer, dst_node integer, watercourse text,
  name text, area text, kind smallint, main boolean, virtual boolean, permanent boolean, width_class smallint,
  crossing smallint, length_m real, geom geometry(LineString, {SRID})
) ON COMMIT DROP
"""
# The name of a watercourse: the one most of its length carries; of equally long ones the first in the alphabet.
_WATERCOURSES = f"""
CREATE TEMP TABLE _wc ON COMMIT DROP AS
WITH named AS (
  SELECT watercourse, name, sum(length_m) AS m FROM _edge WHERE name IS NOT NULL GROUP BY 1, 2
), pick AS (
  SELECT watercourse, (array_agg(name ORDER BY m DESC, name))[1] AS name,
         to_jsonb(array_agg(name ORDER BY m DESC, name)) AS names
    FROM named GROUP BY 1
), whole AS (
  SELECT watercourse, round((sum(length_m) / 1000)::numeric, 1) AS km,
         ST_Transform(ST_SimplifyPreserveTopology(ST_LineMerge(ST_Collect(geom ORDER BY edge_id)), {SIMPLIFY_M}), 4326) AS geom
    FROM _edge WHERE watercourse IN (SELECT watercourse FROM pick) GROUP BY 1
)
SELECT p.watercourse, p.name, w.geom,
       jsonb_build_object('source', '{SOURCE}', 'code', p.watercourse, 'names', p.names, 'length_km', w.km) AS register,
       (SELECT x.entity_id FROM entity_xref x WHERE x.scheme = '{SCHEME}' AND x.code = p.watercourse) AS entity_id
  FROM pick p JOIN whole w USING (watercourse)
"""
_CREATE = f"""
WITH made AS (
  INSERT INTO entity (type, name, geom, geom_quality, access_class, attrs)
  SELECT 'watercourse', w.name, w.geom, 'exact',
         'public', jsonb_build_object('origin', '{SOURCE}:' || w.watercourse, 'register', w.register)
    FROM _wc w WHERE w.entity_id IS NULL ORDER BY w.watercourse
  RETURNING entity_id, attrs->'register'->>'code' AS code
)
UPDATE _wc w SET entity_id = made.entity_id FROM made WHERE made.code = w.watercourse
"""
_UPDATE = """
UPDATE entity e
   SET name = w.name, geom = w.geom, attrs = e.attrs || jsonb_build_object('register', w.register)
  FROM _wc w
 WHERE e.entity_id = w.entity_id AND NOT coalesce((e.attrs->>'locked')::boolean, false)
   AND (e.name <> w.name OR e.attrs->'register' IS DISTINCT FROM w.register
        OR e.geom IS NULL OR NOT ST_OrderingEquals(e.geom, w.geom))
"""
_XREF = f"""
INSERT INTO entity_xref (entity_id, scheme, code)
SELECT w.entity_id, '{SCHEME}', w.watercourse FROM _wc w
ON CONFLICT (scheme, code) DO NOTHING
"""
_MISSING = f"""
SELECT count(*) FROM entity_xref x
 WHERE x.scheme = '{SCHEME}' AND NOT EXISTS (SELECT 1 FROM _wc w WHERE w.watercourse = x.code)
"""
_REPLACE = f"""
INSERT INTO river_edge ({", ".join(COLUMNS[:-1])}, entity_id, geom)
SELECT {", ".join("e." + c for c in COLUMNS[:-1])}, w.entity_id, ST_Transform(e.geom, 4326)
  FROM _edge e LEFT JOIN _wc w USING (watercourse)
"""
_NOTE = """
INSERT INTO register_import (register, file, rows) VALUES (%s, %s, %s)
ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, rows = EXCLUDED.rows, imported_at = now()
"""


def load(conn: Conn, path: Path, again: bool = False) -> dict[str, Any]:
    """Write the edges and the watercourses of one file. The caller's transaction decides when it
    is final. The file the table already holds is skipped unless ``again``."""
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [REGISTER]).fetchone()
    if held and held[0] == path.name and not again:
        return {"file": path.name, "skipped": True}
    conn.execute(_STAGE)
    edges = db.copy_rows(conn, "_edge", COLUMNS, read(path))
    if not edges:
        raise ValueError(f"{path.name}: no segments")
    loose = conn.execute(
        "SELECT count(*) FROM (SELECT ext_id, part FROM _edge GROUP BY 1, 2 HAVING count(*) > 1) d"
    ).fetchone()
    if loose and loose[0]:
        raise ValueError(f"{path.name}: {loose[0]} segment identifier(s) occur twice")
    conn.execute(_WATERCOURSES)
    created = conn.execute(_CREATE).rowcount
    updated = conn.execute(_UPDATE).rowcount  # an entity made just now is equal already: not counted
    conn.execute(_XREF)
    row = conn.execute(_MISSING).fetchone()
    missing = int(row[0]) if row else 0
    if missing:
        log.warning("[rivers] %d watercourses of an earlier file are not in this one; their entities are left", missing)
    conn.execute("DELETE FROM river_edge")
    conn.execute(_REPLACE)
    conn.execute(_NOTE, [REGISTER, path.name, edges])
    row = conn.execute("SELECT count(*) FROM _wc").fetchone()
    conn.execute("DROP TABLE _edge, _wc")
    return {"file": path.name, "edges": edges, "watercourses": int(row[0]) if row else 0, "created": created,
            "updated": updated, "missing": missing}  # fmt: skip


# ------------------------------------------------------------------ gauges on the network
# A watercourse that goes on at the node does not end there: water that leaves it into a side
# channel does not make it a tributary of the channel.
_TRIBUTARIES = """
SELECT DISTINCT a.entity_id, b.entity_id
  FROM river_edge a JOIN river_edge b ON b.src_node = a.dst_node
 WHERE a.entity_id IS NOT NULL AND b.entity_id IS NOT NULL AND a.entity_id <> b.entity_id
   AND NOT EXISTS (SELECT 1 FROM river_edge c WHERE c.src_node = a.dst_node AND c.watercourse = a.watercourse)
"""
# The nearest segment of every watercourse in reach of a gauge. 0.03 degrees is more than 2.3 km in
# every direction in Slovenia: the index finds the candidates, the distance on the ellipsoid decides.
_CANDIDATES = """
SELECT g.entity_id, g.name, g.attrs->>'water_body', g.geom IS NOT NULL, g.geom_quality, c.edge_id, c.watercourse, c.dist, c.frac
  FROM entity g LEFT JOIN LATERAL (
    SELECT DISTINCT ON (e.watercourse) e.edge_id, e.watercourse,
           ST_Distance(e.geom::geography, g.geom::geography) AS dist,
           ST_LineLocatePoint(e.geom, ST_ClosestPoint(e.geom, g.geom)) AS frac
      FROM river_edge e WHERE ST_DWithin(e.geom, g.geom, 0.03)
     ORDER BY e.watercourse, 3, e.edge_id
  ) c ON c.dist <= CASE WHEN g.geom_quality = 'exact' THEN %s ELSE %s END
 WHERE g.type = 'monitoring_station' AND g.attrs->>'kind' = 'hydro' AND g.valid_to IS NULL
   AND NOT (g.attrs ? 'merged_into')
 ORDER BY g.entity_id, c.dist, c.edge_id
"""
_SPLIT = re.compile(r"\s+-\s+|\s*\(")


@dataclasses.dataclass(frozen=True)
class Placed:
    """Where a gauge is on the network, and how sure that is."""

    edge: int
    frac: float  # along the edge, 0 at its upper end
    distance_m: float
    position: str  # the gauge's geom_quality: 'exact', or the 'settlement' it is named after
    name: str  # 'same': the watercourse carries the station's name of the water; 'part': a longer one


def same_water(station_says: str | None, names: set[str]) -> str | None:
    """How the water a station names agrees with the names of a watercourse: ``'same'`` (also "Mura
    - kanal Vizjak" for the Mura; letters are compared without case and carons), ``'part'`` (the
    station says Bistrica, the register Mučka Bistrica), or None."""
    if not station_says:
        return None
    theirs = {textutil.slug(n) for n in names}
    tries = {textutil.slug(station_says), textutil.slug(_SPLIT.split(station_says)[0])}
    if tries & theirs:
        return "same"
    words = set(textutil.slug(station_says).split("_"))
    return "part" if any(words < set(n.split("_")) for n in theirs) else None


def place(conn: Conn, exact_m: float = SNAP_M, settlement_m: float = SETTLEMENT_M) -> tuple[dict[int, Placed], list[dict[str, Any]]]:  # fmt: skip
    """({gauge: where it is}, the gauges that could not be placed). Of the watercourses in reach,
    one of the same name wins over one whose name only contains the station's, then the nearer."""
    names: dict[str, set[str]] = defaultdict(set)
    for watercourse, name in conn.execute("SELECT DISTINCT watercourse, name FROM river_edge WHERE name IS NOT NULL"):
        names[watercourse].add(name)
    best: dict[int, tuple[int, float, Placed]] = {}
    open_: dict[int, dict[str, Any]] = {}
    rows = conn.execute(_CANDIDATES, [exact_m, settlement_m])
    for gauge, name, water, has_position, quality, edge, watercourse, dist, frac in rows:
        how = same_water(water, names.get(watercourse, set())) if edge is not None else None
        if how:
            rank = (how != "same", float(dist), Placed(edge, float(frac), float(dist), quality, how))
            if gauge not in best or rank[:2] < best[gauge][:2]:
                best[gauge] = rank
        elif gauge not in open_:
            reach = exact_m if quality == "exact" else settlement_m
            why = "no position" if not has_position else "no water named" if not water else (
                f"nothing within {reach:.0f} m" if edge is None else f"no watercourse of that name within {reach:.0f} m")  # fmt: skip
            nearest = sorted(names.get(watercourse, set())) if edge is not None else []
            open_[gauge] = {"entity_id": gauge, "name": name, "water": water, "position": quality, "why": why,
                            "nearest": nearest, "distance_m": None if dist is None else round(float(dist))}  # fmt: skip
    return {g: r[2] for g, r in best.items()}, [o for g, o in open_.items() if g not in best]


def chain(edges: dict[int, tuple[int, int, float, str, bool]], placed: dict[int, tuple[int, float]]
          ) -> list[tuple[int, int, float]]:  # fmt: skip
    """[(gauge, the next gauge downstream, river km between)]. ``edges``: {edge: (src node, dst
    node, length in m, watercourse, main)}; ``placed``: {gauge: (edge, fraction along it)}."""
    out: dict[int, list[int]] = defaultdict(list)
    for e, (src, *_rest) in edges.items():
        out[src].append(e)
    on: dict[int, list[tuple[float, int]]] = defaultdict(list)
    for g, (e, frac) in placed.items():
        on[e].append((frac, g))
    for stations in on.values():
        stations.sort()
    links = []
    for g, (e, frac) in sorted(placed.items()):
        later = [s for s in on[e] if s > (frac, g)]
        if later:
            links.append((g, later[0][1], (later[0][0] - frac) * edges[e][2] / 1000))
            continue
        m = (1 - frac) * edges[e][2]
        seen = {e}
        while True:
            here = edges[e]
            # the same watercourse first, then the main branch, then the lowest number
            ways = sorted(out.get(here[1], ()), key=lambda n: (edges[n][3] != here[3], not edges[n][4], n))
            if not ways or ways[0] in seen:
                break
            e = ways[0]
            seen.add(e)
            if on[e]:
                links.append((g, on[e][0][1], (m + on[e][0][0] * edges[e][2]) / 1000))
                break
            m += edges[e][2]
    return links


_REL_STAGE = """
CREATE TEMP TABLE _rel (src_id bigint, dst_id bigint, type text, attrs jsonb, PRIMARY KEY (src_id, dst_id, type))
ON COMMIT DROP
"""
_REL_GONE = """
DELETE FROM relation r
 WHERE r.source = %s AND NOT EXISTS (SELECT 1 FROM _rel n WHERE (n.src_id, n.dst_id, n.type) = (r.src_id, r.dst_id, r.type))
"""
_REL_WRITE = """
INSERT INTO relation (src_id, dst_id, type, attrs, source)
SELECT src_id, dst_id, type, attrs, %s FROM _rel ORDER BY 1, 2, 3
ON CONFLICT (src_id, dst_id, type) DO UPDATE SET attrs = EXCLUDED.attrs, source = EXCLUDED.source
 WHERE relation.attrs IS DISTINCT FROM EXCLUDED.attrs OR relation.source IS DISTINCT FROM EXCLUDED.source
"""


def _about(*gauges: Placed) -> dict[str, Any]:
    """What a relation says about how sure it is. A gauge known only by its settlement stands
    somewhere on that river near the settlement: its place, and the kilometres, are rough."""
    out: dict[str, Any] = {"confidence": "derived"}
    rough = sorted({g.position for g in gauges if g.position != "exact"})
    if rough:
        out["position"] = rough[0]
    if any(g.name == "part" for g in gauges):
        out["name"] = "part"
    return out


def gauges(conn: Conn, exact_m: float = SNAP_M, settlement_m: float = SETTLEMENT_M) -> dict[str, Any]:
    """Place the gauges and write the relations of the network; remove those that no longer hold.
    Returns counts and, under ``open``, the gauges that were not placed."""
    placed, open_ = place(conn, exact_m, settlement_m)
    edges = {
        e: (src, dst, float(m), watercourse, main)
        for e, src, dst, m, watercourse, main in conn.execute(
            "SELECT edge_id, src_node, dst_node, length_m, watercourse, main FROM river_edge"
        )
    }
    of_edge = dict(conn.execute("SELECT edge_id, entity_id FROM river_edge WHERE entity_id IS NOT NULL").fetchall())
    rows: list[tuple[int, int, str, Jsonb]] = [
        (a, b, "upstream_of", Jsonb({"confidence": "derived"})) for a, b in conn.execute(_TRIBUTARIES)
    ]
    tributaries = len(rows)
    rows += [
        (g, of_edge[p.edge], "measures", Jsonb({**_about(p), "distance_m": round(p.distance_m)}))
        for g, p in sorted(placed.items())
    ]
    links = chain(edges, {g: (p.edge, p.frac) for g, p in placed.items()})
    rows += [
        (a, b, "upstream_of", Jsonb({**_about(placed[a], placed[b]), "river_km_between": round(km, 1)}))
        for a, b, km in links
    ]
    conn.execute(_REL_STAGE)
    db.copy_rows(conn, "_rel", ["src_id", "dst_id", "type", "attrs"], rows)
    removed = conn.execute(_REL_GONE, [DERIVED]).rowcount
    written = conn.execute(_REL_WRITE, [DERIVED]).rowcount
    conn.execute("DROP TABLE _rel")
    return {"gauges": len(placed) + len(open_), "placed": len(placed),
            "placed_by_settlement": sum(1 for p in placed.values() if p.position != "exact"),
            "not_placed": len(open_), "gauge_links": len(links), "tributaries": tributaries,
            "relations_written": written, "relations_removed": removed, "open": open_}  # fmt: skip


def run(conn: Conn, data_dir: Path, again: bool = False) -> dict[str, Any]:
    """Import the newest file on disk, then place the gauges."""
    path = newest(data_dir)
    if path is None:
        raise FileNotFoundError("no lines_<date>.zip on disk: run `python -m soca_fm.ingest drsv_hidro` first")
    return {**load(conn, path, again), **gauges(conn)}


_DOWNSTREAM = """
WITH RECURSIVE walk AS (
  SELECT %s::bigint AS entity_id, 0::numeric AS km, 0 AS step
  UNION ALL
  SELECT r.dst_id, w.km + (r.attrs->>'river_km_between')::numeric, w.step + 1
    FROM walk w JOIN relation r ON r.src_id = w.entity_id AND r.type = 'upstream_of' AND r.source = %s
   WHERE r.attrs ? 'river_km_between' AND w.step < 500
)
SELECT e.entity_id, e.name, w.km FROM walk w JOIN entity e USING (entity_id) ORDER BY w.step
"""


def downstream(conn: Conn, gauge: int) -> list[tuple[int, str, float]]:
    """The gauge and every gauge below it in order, with the river kilometres from the first."""
    return [(i, name, float(km)) for i, name, km in conn.execute(_DOWNSTREAM, [gauge, DERIVED])]


def check(conn: Conn) -> dict[str, Any]:
    """The numbers of the network, from the database."""
    r = conn.execute(
        """SELECT (SELECT file FROM register_import WHERE register = %s),
                  (SELECT count(*) FROM river_edge), (SELECT round(sum(length_m) / 1000) FROM river_edge),
                  (SELECT count(*) FROM entity WHERE type = 'watercourse'),
                  (SELECT count(*) FROM relation WHERE source = %s AND type = 'measures'),
                  (SELECT count(*) FROM relation WHERE source = %s AND type = 'upstream_of' AND attrs ? 'river_km_between')""",
        [REGISTER, DERIVED, DERIVED],
    ).fetchone()
    assert r is not None
    return {"file": r[0], "edges": r[1], "km": None if r[2] is None else int(r[2]), "watercourses": r[3],
            "gauges_placed": r[4], "gauge_links": r[5]}  # fmt: skip
