"""The road network from the GURS cadastre of public infrastructure, and the bridges and tunnels on it.

Input: the newest ``raw/gurs_kgi/files/roads_<yyyymmdd>.zip`` as the connector ``gurs_kgi`` wrote it:
a GeoPackage of lines in D96/TM (EPSG:3794) and the cadastre's code lists (``sifranti/``).

Two things are written:

1. ``road_edge``: every road axis of the cadastre (object type "os ceste") with the nodes at its two
   ends. Two lines share a node when their end points are equal to the centimetre. The class is the
   cadastre's code of the road's category (``CLASSES``); ``public_road`` marks classes 1 to 13, the
   categorised public roads, which form one network. The table is replaced whole; ``register_import``
   says which file it holds, and the same file is not imported twice.
2. A **bridge** or **tunnel** of the cadastre (object type "objekt cestne infrastrukture") is an
   entity, with code ``gurs_gji:<EID_LINIJA>``, its line as geometry, and in ``attrs.register`` its
   kind (``most``, ``viadukt``, ``predor``, …), the class of its road and the section. Underpasses
   and railways over the road are not entities of this road.

The roads are not directed: the cadastre does not say which lines are one-way. Motorways are drawn
per carriageway.

Idempotent: a second run over the same file writes nothing.
"""

from __future__ import annotations

import csv
import heapq
import io
import logging
import sqlite3
import tempfile
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from soca_fm.store import db

log = logging.getLogger(__name__)
SOURCE = "gurs_kgi"
REGISTER = "gurs_kgi:roads"
SCHEME = "gurs_gji"
SRID = 3794
TABLE = "CESTE_LINIJE"
AXIS, STRUCTURE = 1, 2  # GJI_VRSTA_OBJEKTA_ID: road axis, structure of the road infrastructure
CLASSES = {  # the cadastre's code (GJI_ATR1, "sifra") of a road's category
    1: "motorway", 2: "expressway", 3: "main road I", 4: "main road II", 5: "regional road I",
    6: "regional road II", 7: "regional road III", 8: "tourist road", 9: "local road", 10: "public path",
    11: "main urban road", 12: "urban collector road", 13: "urban road", 14: "state cycle path",
    16: "municipal cycle path", 17: "forest road", 18: "uncategorised road", 19: "mountain path",
    20: "footpath", 21: "bridle path",
}  # fmt: skip
PUBLIC = frozenset(range(1, 14))
# the cadastre's code (GJI_ATR2) of a structure -> (entity type, kind as the cadastre names it)
STRUCTURES = {
    1: ("bridge", "most"), 2: ("bridge", "nadvoz"), 5: ("bridge", "viadukt"), 9: ("bridge", "cesta na stebrih"),
    10: ("bridge", "brv"), 6: ("tunnel", "predor"), 7: ("tunnel", "galerija"), 8: ("tunnel", "pokriti vkop"),
}  # fmt: skip
# Reference of the acceptance check: from Prešernov trg in Ljubljana to Glavni trg in Maribor.
LJUBLJANA, MARIBOR = (14.50607, 46.05136), (15.64585, 46.55758)
REFERENCE_KM = 125.7
REFERENCE = "OSRM demo server (router.project-osrm.org) on OpenStreetMap, car, asked 2026-12-20"
Conn = psycopg.Connection[Any]


def newest(data_dir: Path) -> Path | None:
    """The newest file of the roads on disk (the date is in the name)."""
    files = sorted((data_dir / "raw" / SOURCE / "files").glob("roads_*.zip"))
    return files[-1] if files else None


def fix_text(s: str | None) -> str | None:
    """Some names reach the cadastre as UTF-8 read once as Windows-1250 ("KOLIĹ EVKE" for
    "KOLIŠEVKE"); such a name is turned back, any other is left as it is."""
    if not s:
        return None
    s = s.strip()
    if not any(c in s for c in "ĹÄÂ"):
        return s
    try:
        return s.encode("cp1250").decode("utf-8")
    except UnicodeError:
        return s


def codes(archive: zipfile.ZipFile, name: str) -> dict[int, int]:
    """{id: official code} of one code list of the cadastre (``sifranti/<name>.CSV``)."""
    with archive.open(f"sifranti/{name}.CSV") as f:
        return {int(r["id"]): int(r["sifra"]) for r in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))}


def wkb(blob: bytes) -> bytes | None:
    """The WKB inside a GeoPackage geometry; None for an empty geometry."""
    if blob[:2] != b"GP":
        raise ValueError("not a GeoPackage geometry")
    flags = blob[3]
    if flags >> 4 & 1:
        return None
    return blob[8 + {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[flags >> 1 & 7] :]


def read(path: Path) -> Iterator[tuple[Any, ...]]:
    """(ext_id, object type, class, structure, section, name, WKB) of every line of one file."""
    with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory() as tmp:
        classes, structures = codes(archive, "GJI_ATR1"), codes(archive, "GJI_ATR2")
        member = next((n for n in archive.namelist() if n.endswith(".gpkg") and "_linije_" in n), None)
        if member is None:
            raise ValueError(f"{path.name}: no GeoPackage of lines")
        gpkg = Path(archive.extract(member, tmp))
        con = sqlite3.connect(gpkg)
        try:
            srs = con.execute("SELECT srs_id FROM gpkg_geometry_columns WHERE table_name = ?", [TABLE]).fetchone()
            if not srs or srs[0] != SRID:
                raise ValueError(f"{path.name}: {TABLE} is not in EPSG:{SRID}")
            rows = con.execute(
                f"SELECT EID_LINIJA, GJI_VRSTA_OBJEKTA_ID, GJI_ATR1_ID, GJI_ATR2_ID, GJI_ATR4_ID, OPIS, GEOM FROM {TABLE}"
            )
            for eid, kind, atr1, atr2, section, name, geom in rows:
                g = wkb(geom) if geom else None
                if g is None:
                    continue
                yield (str(eid), int(kind), classes.get(atr1 or 0, 0), structures.get(atr2 or 0, 0),
                       fix_text(section), fix_text(name), g)  # fmt: skip
        finally:
            con.close()


_STAGE = """
CREATE TEMP TABLE _line (
  ext_id text, kind smallint, class smallint, structure smallint, section text, name text, wkb bytea
) ON COMMIT DROP
"""
_PARTS = f"""
CREATE TEMP TABLE _part ON COMMIT DROP AS
SELECT ext_id, coalesce(path[1] - 1, 0)::smallint AS part, class, section, name, g,
       round(ST_X(ST_StartPoint(g)) * 100)::bigint AS sx, round(ST_Y(ST_StartPoint(g)) * 100)::bigint AS sy,
       round(ST_X(ST_EndPoint(g)) * 100)::bigint AS ex, round(ST_Y(ST_EndPoint(g)) * 100)::bigint AS ey
  FROM (SELECT l.ext_id, l.class, l.section, l.name, (d).path, (d).geom AS g
          FROM (SELECT *, ST_Dump(ST_Force2D(ST_GeomFromWKB(wkb, {SRID}))) AS d FROM _line WHERE kind = {AXIS}) l) p
 WHERE ST_NPoints(g) >= 2 AND ST_Length(g) > 0
"""
_NODES = """
CREATE TEMP TABLE _node ON COMMIT DROP AS
SELECT x, y, row_number() OVER (ORDER BY x, y)::integer AS node
  FROM (SELECT sx AS x, sy AS y FROM _part UNION SELECT ex, ey FROM _part) p;
CREATE UNIQUE INDEX ON _node (x, y)
"""
_REPLACE = f"""
INSERT INTO road_edge (edge_id, ext_id, part, src_node, dst_node, class, public_road, section, name, length_m, geom)
SELECT row_number() OVER (ORDER BY p.ext_id, p.part), p.ext_id, p.part, a.node, b.node, p.class,
       p.class BETWEEN {min(PUBLIC)} AND {max(PUBLIC)}, p.section, p.name, round(ST_Length(p.g)::numeric, 2),
       ST_Transform(p.g, 4326)
  FROM _part p JOIN _node a ON (a.x, a.y) = (p.sx, p.sy) JOIN _node b ON (b.x, b.y) = (p.ex, p.ey)
"""
_NOTE = """
INSERT INTO register_import (register, file, rows) VALUES (%s, %s, %s)
ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, rows = EXCLUDED.rows, imported_at = now()
"""
_STRUCT_STAGE = """
CREATE TEMP TABLE _struct (eid text PRIMARY KEY, type text, name text, register jsonb, wkb bytea, geom geometry,
                           entity_id bigint) ON COMMIT DROP
"""
_STRUCT_GEOM = f"""
UPDATE _struct SET geom = ST_Transform(ST_LineMerge(ST_Force2D(ST_GeomFromWKB(wkb, {SRID}))), 4326);
UPDATE _struct s SET entity_id = x.entity_id FROM entity_xref x WHERE x.scheme = '{SCHEME}' AND x.code = s.eid
"""
_STRUCT_CREATE = f"""
WITH made AS (
  INSERT INTO entity (type, name, geom, geom_quality, access_class, attrs)
  SELECT s.type, s.name, s.geom, 'exact', 'public', jsonb_build_object('origin', '{SOURCE}:' || s.eid, 'register', s.register)
    FROM _struct s WHERE s.entity_id IS NULL ORDER BY s.eid
  RETURNING entity_id, attrs->'register'->>'eid' AS eid
)
UPDATE _struct s SET entity_id = made.entity_id FROM made WHERE made.eid = s.eid
"""
_STRUCT_UPDATE = """
UPDATE entity e SET type = s.type, name = s.name, geom = s.geom, attrs = e.attrs || jsonb_build_object('register', s.register)
  FROM _struct s
 WHERE e.entity_id = s.entity_id AND NOT coalesce((e.attrs->>'locked')::boolean, false)
   AND (e.type <> s.type OR e.name <> s.name OR e.attrs->'register' IS DISTINCT FROM s.register
        OR e.geom IS NULL OR NOT ST_OrderingEquals(e.geom, s.geom))
"""
_STRUCT_XREF = f"""
INSERT INTO entity_xref (entity_id, scheme, code) SELECT entity_id, '{SCHEME}', eid FROM _struct
ON CONFLICT (scheme, code) DO NOTHING
"""
_STRUCT_MISSING = f"""
SELECT count(*) FROM entity_xref x WHERE x.scheme = '{SCHEME}' AND NOT EXISTS (SELECT 1 FROM _struct s WHERE s.eid = x.code)
"""


def _structures(rows: list[tuple[Any, ...]]) -> Iterator[tuple[Any, ...]]:
    seen: set[str] = set()
    for eid, kind, cls, structure, section, name, g in rows:
        if kind != STRUCTURE or structure not in STRUCTURES or eid in seen:
            continue
        seen.add(eid)
        etype, what = STRUCTURES[structure]
        register = {"source": SOURCE, "eid": eid, "kind": what, "road_class": cls, "section": section}
        yield eid, etype, name or f"{what} {section or eid}", Jsonb(register), g


def load(conn: Conn, path: Path, again: bool = False) -> dict[str, Any]:
    """Write the edges, the bridges and the tunnels of one file. The caller's transaction decides
    when it is final. The file the table already holds is skipped unless ``again``."""
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [REGISTER]).fetchone()
    if held and held[0] == path.name and not again:
        return {"file": path.name, "skipped": True}
    rows = list(read(path))
    conn.execute(_STAGE)
    db.copy_rows(conn, "_line", ["ext_id", "kind", "class", "structure", "section", "name", "wkb"], rows)
    conn.execute(_PARTS)
    twice = conn.execute(
        "SELECT count(*) FROM (SELECT ext_id, part FROM _part GROUP BY 1, 2 HAVING count(*) > 1) d"
    ).fetchone()
    if twice and twice[0]:
        raise ValueError(f"{path.name}: {twice[0]} line identifier(s) occur twice")
    conn.execute(_NODES)
    conn.execute("DELETE FROM road_edge")
    edges = conn.execute(_REPLACE).rowcount
    if not edges:
        raise ValueError(f"{path.name}: no road axes")
    conn.execute(_NOTE, [REGISTER, path.name, edges])
    conn.execute(_STRUCT_STAGE)
    db.copy_rows(conn, "_struct", ["eid", "type", "name", "register", "wkb"], _structures(rows))
    conn.execute(_STRUCT_GEOM)
    created = conn.execute(_STRUCT_CREATE).rowcount
    updated = conn.execute(_STRUCT_UPDATE).rowcount  # an entity made just now is equal already: not counted
    conn.execute(_STRUCT_XREF)
    row = conn.execute(_STRUCT_MISSING).fetchone()
    missing = int(row[0]) if row else 0
    if missing:
        log.warning("[roads] %d structures of an earlier file are not in this one; their entities are left", missing)
    kinds = dict(conn.execute("SELECT type, count(*) FROM _struct GROUP BY 1").fetchall())
    conn.execute("DROP TABLE _line, _part, _node, _struct")
    return {"file": path.name, "lines": len(rows), "edges": edges, "bridges": kinds.get("bridge", 0),
            "tunnels": kinds.get("tunnel", 0), "created": created, "updated": updated, "missing": missing}  # fmt: skip


def run(conn: Conn, data_dir: Path, again: bool = False) -> dict[str, Any]:
    """Import the newest file on disk."""
    path = newest(data_dir)
    if path is None:
        raise FileNotFoundError("no roads_<date>.zip on disk: run `python -m soca_fm.ingest gurs_kgi` first")
    return load(conn, path, again)


# ------------------------------------------------------------------ the network as a graph
def _public_edges(conn: Conn) -> list[tuple[int, int, float]]:
    return [
        (a, b, float(m))
        for a, b, m in conn.execute("SELECT src_node, dst_node, length_m FROM road_edge WHERE public_road")
    ]


def giant_share(edges: list[tuple[int, int, float]]) -> tuple[float, int]:
    """(share of the length in the largest connected part, number of parts)."""
    parent: dict[int, int] = {}

    def find(x: int) -> int:
        root = x
        while parent.setdefault(root, root) != root:
            root = parent[root]
        while parent[x] != root:
            parent[x], x = root, parent[x]
        return root

    for a, b, _m in edges:
        parent[find(a)] = find(b)
    length: dict[int, float] = defaultdict(float)
    for a, _b, m in edges:
        length[find(a)] += m
    total = sum(length.values())
    return (max(length.values()) / total if total else 0.0), len(length)


def shortest(edges: list[tuple[int, int, float]], start: int, goal: int) -> float | None:
    """Length in metres of the shortest path between two nodes; None when there is none."""
    adj: dict[int, list[tuple[int, float]]] = defaultdict(list)
    for a, b, m in edges:
        adj[a].append((b, m))
        adj[b].append((a, m))
    best = {start: 0.0}
    queue = [(0.0, start)]
    while queue:
        d, u = heapq.heappop(queue)
        if u == goal:
            return d
        if d > best[u]:
            continue
        for v, m in adj[u]:
            if d + m < best.get(v, float("inf")):
                best[v] = d + m
                heapq.heappush(queue, (d + m, v))
    return None


_NEAREST = """
SELECT CASE WHEN ST_Distance(ST_StartPoint(geom), q.p) <= ST_Distance(ST_EndPoint(geom), q.p) THEN src_node ELSE dst_node END,
       round(ST_Distance(geom::geography, q.p::geography))
  FROM road_edge, (SELECT ST_SetSRID(ST_MakePoint(%s, %s), 4326) AS p) q
 WHERE public_road ORDER BY geom <-> q.p LIMIT 1
"""


def nearest_node(conn: Conn, lon: float, lat: float) -> tuple[int, float] | None:
    """(the node of the public road nearest to a point, the point's distance from that road in m)."""
    row = conn.execute(_NEAREST, [lon, lat]).fetchone()
    return None if row is None else (int(row[0]), float(row[1]))


def route_km(conn: Conn, a: tuple[float, float], b: tuple[float, float]) -> float | None:
    """Length in km of the shortest way on the public roads between two points (longitude, latitude)."""
    na, nb = nearest_node(conn, *a), nearest_node(conn, *b)
    if na is None or nb is None:
        return None
    m = shortest(_public_edges(conn), na[0], nb[0])
    return None if m is None else m / 1000


def check(conn: Conn) -> dict[str, Any]:
    """The numbers of the acceptance check, from the database."""
    r = conn.execute(
        """SELECT (SELECT file FROM register_import WHERE register = %s), count(*), round(sum(length_m) / 1000),
                  count(*) FILTER (WHERE public_road), round(sum(length_m) FILTER (WHERE public_road) / 1000),
                  (SELECT count(*) FROM entity WHERE type = 'bridge' AND attrs->'register'->>'source' = %s),
                  (SELECT count(*) FROM entity WHERE type = 'tunnel' AND attrs->'register'->>'source' = %s)
             FROM road_edge""",
        [REGISTER, SOURCE, SOURCE],
    ).fetchone()
    assert r is not None
    edges = _public_edges(conn)
    share, parts = giant_share(edges)
    km = route_km(conn, LJUBLJANA, MARIBOR) if edges else None
    return {"file": r[0], "edges": r[1], "km": None if r[2] is None else int(r[2]), "public_edges": r[3],
            "public_km": None if r[4] is None else int(r[4]), "bridges": r[5], "tunnels": r[6],
            "giant_share_pct": round(100 * share, 2), "parts": parts,
            "ljubljana_maribor_km": None if km is None else round(km, 1), "reference_km": REFERENCE_KM,
            "deviation_pct": None if km is None else round(100 * (km - REFERENCE_KM) / REFERENCE_KM, 1),
            "reference": REFERENCE}  # fmt: skip
