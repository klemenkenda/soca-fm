"""Hazard zones: the integral flood hazard map of DRSV (IKPN), and what critical stands in it.

Input: the newest ``raw/drsv_hidro/files/flood_<layer>_<yyyymmdd>.zip`` of each layer, as the
connector ``drsv_hidro`` wrote them (``--layers flood_q10,flood_q100,flood_q500,flood_valid``):

layer         scenario   what
flood_q10     Q10        the area flooded at the 10-year flow
flood_q100    Q100       … at the 100-year flow
flood_q500    Q500       … at the 500-year flow
flood_valid   valid      the areas where the map's results are valid (outside them the map says
                         nothing: no zone there does not mean no flood)

A zone is a polygon of the shapefile: each hole goes to the outer ring around it, the result is made
valid by its structure (``ST_MakeValid(…, 'method=structure')``: outer rings united, holes cut out), cut into pieces of at most 256 points (``ST_Subdivide``, in D96/TM) and written to
``hazard_zone`` in WGS 84, made valid once more: turned into degrees, one piece in 200 touches itself. Each layer replaces its own rows; ``register_import`` says which file a
layer holds, and the same file is not imported twice.

``exposed`` answers the standard question of plan 12: which entities of critical types stand in a
scenario's zones in a municipality.
"""

from __future__ import annotations

import itertools
import logging
import struct
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from soca_fm.store import db
from soca_fm.store.existing import existing

from .shapefile import read_polygons

log = logging.getLogger(__name__)
SOURCE = "drsv_hidro"
HAZARD = "flood"
SRID = 3794
PIECE = 256  # most points of a piece of a zone
# layer of the connector -> (scenario, shapefile stem, attribute with the zone's code)
LAYERS = {
    "flood_q10": ("Q10", "IKPN_Q10", "Q10_ID"),
    "flood_q100": ("Q100", "IKPN_Q100", "Q100_ID"),
    "flood_q500": ("Q500", "IKPN_Q500", "Q500_ID"),
    "flood_valid": ("valid", "IKP_OVR", "OVR_ID"),
}
KEEP = ("VERZIJA", "DATP_ZAC", "KOL_VRED")
# the municipality of the acceptance check: the largest, with the most critical entities
CHECK_MUNICIPALITY = "Ljubljana"
Conn = psycopg.Connection[Any]


def newest(data_dir: Path, layer: str) -> Path | None:
    files = sorted((data_dir / "raw" / SOURCE / "files").glob(f"{layer}_*.zip"))
    return files[-1] if files else None


Ring = list[tuple[float, float]]


def signed_area(ring: Ring) -> float:
    """Twice the signed area is the shoelace sum; a shapefile's outer rings run clockwise (negative)."""
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in itertools.pairwise(ring)) / 2


def _inside(pt: tuple[float, float], ring: Ring) -> bool:
    x, y = pt
    hit = False
    for (x0, y0), (x1, y1) in itertools.pairwise(ring):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            hit = not hit
    return hit


def polygons(rings: list[Ring]) -> list[list[Ring]]:
    """The rings of a shapefile polygon as polygons (outer ring, its holes): a hole belongs to the
    smallest outer ring around it. A record whose rings all run one way is all outer rings."""
    areas = [signed_area(r) for r in rings]
    outer = [(r, -a) for r, a in zip(rings, areas, strict=True) if a < 0]
    holes = [r for r, a in zip(rings, areas, strict=True) if a > 0]
    if not outer:
        outer, holes = [(r, a) for r, a in zip(rings, areas, strict=True) if a > 0], []
    boxes = [
        (min(x for x, _ in r), min(y for _, y in r), max(x for x, _ in r), max(y for _, y in r)) for r, _a in outer
    ]
    order = sorted(
        range(len(outer)), key=lambda i: outer[i][1]
    )  # smallest first: the first ring around a hole is its own
    out: list[list[Ring]] = [[r] for r, _a in outer]
    for h in holes:
        hx0, hy0 = min(x for x, _ in h), min(y for _, y in h)
        hx1, hy1 = max(x for x, _ in h), max(y for _, y in h)
        around = [
            i for i in order if boxes[i][0] <= hx0 and boxes[i][1] <= hy0 and hx1 <= boxes[i][2] and hy1 <= boxes[i][3]
        ]
        if not around:
            continue
        # a vertex of the hole on the outer ring's line can fall either way: then the smallest box decides
        mine = next((i for i in around if len(around) == 1 or _inside(h[0], outer[i][0])), around[0])
        out[mine].append(h)
    return out


def polygons_wkb(rings: list[Ring]) -> bytes:
    """A shapefile polygon as a WKB MultiPolygon, for ``ST_MakeValid(…, 'method=structure')``."""
    polys = polygons(rings)
    out = [struct.pack("<BII", 1, 6, len(polys))]
    for poly in polys:
        out.append(struct.pack("<BII", 1, 3, len(poly)))
        for ring in poly:
            out.append(struct.pack("<I", len(ring)))
            out.append(struct.pack(f"<{2 * len(ring)}d", *(c for xy in ring for c in xy)))
    return b"".join(out)


def read(path: Path, layer: str) -> Iterator[tuple[Any, ...]]:
    """(zone code, attrs, WKB of the rings) of every polygon of one layer's file."""
    _scenario, stem, code = LAYERS[layer]
    with zipfile.ZipFile(path) as archive:
        for p in read_polygons(archive, stem, keep=(code, *KEEP)):
            a = p.attrs
            attrs = {"version": a["VERZIJA"] or None, "mapped": a["DATP_ZAC"] or None,
                     "area_m2": round(float(a["KOL_VRED"]), 1) if a["KOL_VRED"] else None}  # fmt: skip
            yield a[code], Jsonb(attrs), polygons_wkb(p.parts)


_STAGE = "CREATE TEMP TABLE _zone (zone_id text, attrs jsonb, wkb bytea) ON COMMIT DROP"
_WRITE = f"""
INSERT INTO hazard_zone (hazard, scenario, zone_id, source, attrs, geom)
SELECT %s, %s, z.zone_id, '{SOURCE}', z.attrs, ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_Transform(piece, 4326), 'method=structure'), 3))
  FROM _zone z,
       LATERAL ST_Subdivide(ST_CollectionExtract(ST_MakeValid(ST_GeomFromWKB(z.wkb, {SRID}), 'method=structure'), 3), {PIECE}) AS piece
 WHERE NOT ST_IsEmpty(piece)
"""
_NOTE = """
INSERT INTO register_import (register, file, rows) VALUES (%s, %s, %s)
ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, rows = EXCLUDED.rows, imported_at = now()
"""


def load(conn: Conn, path: Path, layer: str, again: bool = False) -> dict[str, Any]:
    """Replace one layer's zones with those of one file. The caller's transaction decides when it is
    final. The file the table already holds is skipped unless ``again``."""
    scenario = LAYERS[layer][0]
    register = f"{SOURCE}:{layer}"
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [register]).fetchone()
    if held and held[0] == path.name and not again:
        return {"layer": layer, "file": path.name, "skipped": True}
    conn.execute(_STAGE)
    zones = db.copy_rows(conn, "_zone", ["zone_id", "attrs", "wkb"], read(path, layer))
    if not zones:
        raise ValueError(f"{path.name}: no zones")
    conn.execute(
        "DELETE FROM hazard_zone WHERE hazard = %s AND scenario = %s AND source = %s", [HAZARD, scenario, SOURCE]
    )
    pieces = conn.execute(_WRITE, [HAZARD, scenario]).rowcount
    row = conn.execute(
        "SELECT count(DISTINCT zone_id), round((sum(ST_Area(geom::geography)) / 1e6)::numeric, 1) FROM hazard_zone "
        "WHERE hazard = %s AND scenario = %s AND source = %s",
        [HAZARD, scenario, SOURCE],
    ).fetchone()
    conn.execute(_NOTE, [register, path.name, pieces])
    conn.execute("DROP TABLE _zone")
    assert row is not None
    return {
        "layer": layer,
        "file": path.name,
        "zones": zones,
        "kept": row[0],
        "pieces": pieces,
        "km2": float(row[1] or 0),
    }


def run(conn: Conn, data_dir: Path, layers: list[str] | None = None, again: bool = False) -> list[dict[str, Any]]:
    """Import the newest file of each layer that is on disk."""
    done = []
    for layer in layers or list(LAYERS):
        path = newest(data_dir, layer)
        if path is None:
            log.warning(
                "[hazards] no file of %s on disk: run `python -m soca_fm.ingest drsv_hidro --layers %s`", layer, layer
            )
            continue
        done.append(load(conn, path, layer, again))
    if not done:
        raise FileNotFoundError("no flood layer on disk: run `python -m soca_fm.ingest drsv_hidro --layers "
                                + ",".join(LAYERS) + "` first")  # fmt: skip
    return done


_EXPOSED = f"""
SELECT e.entity_id, e.type, e.name
  FROM entity e
  JOIN entity_type t ON t.code = e.type AND t.critical
  JOIN entity m ON m.entity_id = %(municipality)s
 WHERE {existing("e")} AND e.geom && m.geom AND ST_Intersects(e.geom, m.geom)
   AND EXISTS (SELECT 1 FROM hazard_zone h
                WHERE h.hazard = %(hazard)s AND h.scenario = %(scenario)s
                  AND h.geom && e.geom AND ST_Intersects(h.geom, e.geom))
 ORDER BY e.type, e.name
"""


def municipality_id(conn: Conn, name: str) -> int | None:
    row = conn.execute(
        "SELECT entity_id FROM entity WHERE type = 'municipality' AND name = %s AND geom IS NOT NULL ORDER BY entity_id LIMIT 1",
        [name],
    ).fetchone()
    return None if row is None else int(row[0])


def exposed(conn: Conn, municipality: int, scenario: str = "Q100", hazard: str = HAZARD) -> list[tuple[int, str, str]]:
    """(entity_id, type, name) of the entities of critical types in a municipality that stand in
    the zones of one scenario."""
    rows = conn.execute(_EXPOSED, {"municipality": municipality, "hazard": hazard, "scenario": scenario}).fetchall()
    return [(int(a), str(b), str(c)) for a, b, c in rows]


def timed(conn: Conn, municipality: int, scenario: str = "Q100", runs: int = 5) -> tuple[float, int]:
    """(the median time of ``exposed`` in ms over a few runs, the number of entities it found)."""
    times, n = [], 0
    for _ in range(runs):
        t0 = time.perf_counter()
        n = len(exposed(conn, municipality, scenario))
        times.append(1000 * (time.perf_counter() - t0))
    return round(sorted(times)[len(times) // 2], 1), n


def check(conn: Conn) -> dict[str, Any]:
    """The numbers of the acceptance check, from the database."""
    files = dict(
        conn.execute(
            "SELECT register, file FROM register_import WHERE register LIKE %s", [f"{SOURCE}:flood%"]
        ).fetchall()
    )
    zones = {s: (int(z), int(p)) for s, z, p in conn.execute(
        "SELECT scenario, count(DISTINCT zone_id), count(*) FROM hazard_zone WHERE hazard = %s GROUP BY 1", [HAZARD])}  # fmt: skip
    out: dict[str, Any] = {"files": {k.split(":", 1)[1]: v for k, v in files.items()},
                           "zones": {s: z for s, (z, _p) in zones.items()}, "pieces": {s: p for s, (_z, p) in zones.items()}}  # fmt: skip
    mid = municipality_id(conn, CHECK_MUNICIPALITY)
    if mid is not None and "Q100" in zones:
        ms, n = timed(conn, mid)
        by_type: dict[str, int] = {}
        for _id, etype, _name in exposed(conn, mid):
            by_type[etype] = by_type.get(etype, 0) + 1
        out |= {
            "municipality": CHECK_MUNICIPALITY,
            "critical_in_q100": n,
            "by_type": by_type,
            "ms": ms,
            "limit_ms": 200,
        }
    return out
