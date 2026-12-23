"""Reservoirs and earth dams of the state water cadastre as entities (plan 12, B8).

Input: the newest ``areas_<date>.zip`` and ``area_objects_<date>.zip`` of the connector ``drsv_hidro``.

- **Reservoirs**: water areas of the kind "akumulacijsko jezero" and built objects "suhi zadrževalnik" (dry: they
  hold water only in a flood). The register cuts a reservoir where a bridge crosses it: pieces of one watercourse
  within ``JOIN`` metres are put together. Below ``LEAST`` m2 (ponds, slivers) nothing is kept.
- **Dams**: built objects "zemeljska pregrada" (earth dam), as a point, named after the reservoir within ``NEAR``
  metres, whose code is in ``attrs.register.reservoir``. The register gives no height and no volume. The concrete dams of the
  river power plants are not of this kind in it: they are in the store as power plants.

A name is the register's own; a reservoir on a large river is often called just as the river. The code in
``entity_xref`` (scheme ``drsv_hidro5``) is the smallest one of the pieces, so a joined reservoir keeps its entity
while that piece exists. Idempotent; what a later file no longer has is left alone and counted.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.store import db

from .hazards import polygons_wkb
from .shapefile import read_polygons

SOURCE = "drsv_hidro"
SCHEME = "drsv_hidro5"
SRID = 3794
JOIN = 15
NEAR = 30
LEAST = 1000
Conn = psycopg.Connection[Any]
# layer -> (shapefile, field of the code, field of the kind, {kind: what it is here})
LAYERS = {
    "areas": ("HIDRO5_OBM_PV", "HOBMPV_ID", "VRSTA_ID", {"3": "reservoir"}),
    "area_objects": ("HIDRO5_OBM_OBJ", "HOBMOBJ_ID", "TIPGRAJ_ID", {"5": "dry", "6": "dam"}),
}

_STAGE = """
CREATE TEMP TABLE _piece (kind text, code text, name text, water text, wkb bytea, geom geometry) ON COMMIT DROP
"""
# the pieces put together; unnamed pieces ("0000 …", "8888 …") name nothing
_JOIN = f"""
UPDATE _piece SET geom = ST_CollectionExtract(ST_MakeValid(ST_GeomFromWKB(wkb, {SRID}), 'method=structure'), 3),
                  name = CASE WHEN name ~ '^[0-9]{{4}} ' THEN NULL ELSE nullif(name, '') END;
CREATE TEMP TABLE _r ON COMMIT DROP AS
SELECT kind, min(code COLLATE "C") AS code, (array_agg(name ORDER BY ST_Area(geom) DESC) FILTER (WHERE name IS NOT NULL))[1] AS name,
       nullif(min(water), '9999') AS water, ST_Union(geom) AS geom, NULL::text AS reservoir, NULL::bigint AS entity_id
  FROM (SELECT *, ST_ClusterDBSCAN(geom, {JOIN}, 1) OVER (PARTITION BY kind, water) AS part FROM _piece) p
 GROUP BY kind, water, part;
DELETE FROM _r WHERE kind = 'reservoir' AND ST_Area(geom) < {LEAST};
UPDATE _r d SET (name, reservoir) = (SELECT r.name, r.code FROM _r r WHERE r.kind <> 'dam' AND ST_DWithin(r.geom, d.geom, {NEAR})
                                      ORDER BY ST_Distance(r.geom, d.geom), r.code LIMIT 1) WHERE d.kind = 'dam';
UPDATE _r SET entity_id = x.entity_id FROM entity_xref x WHERE x.scheme = '{SCHEME}' AND x.code = _r.code;
CREATE TEMP TABLE _new ON COMMIT DROP AS
SELECT code, entity_id, CASE WHEN kind = 'dam' THEN 'dam' ELSE 'reservoir' END AS type,
       CASE WHEN kind = 'dam' THEN coalesce('Dam of ' || name, 'Earth dam') ELSE coalesce(name, 'Unnamed reservoir') END AS name,
       ST_Transform(CASE WHEN kind = 'dam' THEN ST_PointOnSurface(geom) ELSE ST_Multi(geom) END, 4326) AS geom,
       jsonb_strip_nulls(jsonb_build_object('source', '{SOURCE}', 'watercourse', water, 'dry', CASE WHEN kind = 'dry' THEN true END,
           'area_m2', round(ST_Area(geom)), 'reservoir', reservoir)) AS register
  FROM _r
"""
_CREATE = f"""
WITH made AS (
  INSERT INTO entity (type, name, geom, geom_quality, access_class, attrs)
  SELECT type, name, geom, 'exact', 'public', jsonb_build_object('origin', '{SOURCE}:' || code, 'register', register)
    FROM _new WHERE entity_id IS NULL ORDER BY code
  RETURNING entity_id, attrs->>'origin' AS origin
)
UPDATE _new SET entity_id = made.entity_id FROM made WHERE made.origin = '{SOURCE}:' || _new.code
"""
_UPDATE = """
UPDATE entity e SET name = n.name, geom = n.geom, attrs = e.attrs || jsonb_build_object('register', n.register)
  FROM _new n WHERE e.entity_id = n.entity_id
   AND (e.name <> n.name OR e.attrs->'register' IS DISTINCT FROM n.register OR NOT ST_Equals(e.geom, n.geom))
"""
_XREF = f"""
INSERT INTO entity_xref (entity_id, scheme, code) SELECT entity_id, '{SCHEME}', code FROM _new ON CONFLICT (scheme, code) DO NOTHING
"""


def newest(data_dir: Path, layer: str) -> Path | None:
    files = sorted((data_dir / "raw" / SOURCE / "files").glob(f"{layer}_[0-9]*.zip"))
    return files[-1] if files else None


def read(path: Path, layer: str) -> list[tuple[Any, ...]]:
    """(kind, code, name, watercourse, WKB) of the reservoirs and dams of one layer."""
    stem, code, kind, wanted = LAYERS[layer]
    with zipfile.ZipFile(path) as z:
        return [
            (wanted[s.attrs[kind]], s.attrs[code], s.attrs["IME"], s.attrs["VODE_ID"], polygons_wkb(s.parts))
            for s in read_polygons(z, stem, keep=(code, kind, "IME", "VODE_ID"))
            if s.attrs[kind] in wanted
        ]


def run(conn: Conn, data_dir: Path) -> dict[str, Any]:
    rows: list[tuple[Any, ...]] = []
    for layer in LAYERS:
        path = newest(data_dir, layer)
        if path is None:
            raise FileNotFoundError(
                f"no {layer} on disk: run `python -m soca_fm.ingest drsv_hidro --layers areas,area_objects` first"
            )
        found = read(path, layer)
        if not found:
            raise ValueError(f"{path.name} holds no reservoir and no dam: has the register changed its kinds?")
        rows += found
    with conn.transaction():
        conn.execute(_STAGE)
        db.copy_rows(conn, "_piece", ["kind", "code", "name", "water", "wkb"], rows)
        conn.execute(_JOIN)
        counts: dict[str, Any] = {
            t: n for t, n in conn.execute("SELECT type, count(*) FROM _new GROUP BY 1 ORDER BY 1")
        }
        counts["created"] = conn.execute(_CREATE).rowcount
        counts["updated"] = conn.execute(_UPDATE).rowcount
        conn.execute(_XREF)
        missing = conn.execute(
            f"SELECT count(*) FROM entity_xref x WHERE scheme = '{SCHEME}' AND NOT EXISTS (SELECT 1 FROM _new WHERE code = x.code)"
        ).fetchone()
        counts["missing"] = missing[0] if missing else 0
        conn.execute("DROP TABLE _piece, _r, _new")
    return counts


def check(conn: Conn) -> dict[str, Any]:
    """How many, their area, and how many dams stand at a known reservoir."""
    rows = conn.execute(
        """SELECT type, count(*), round((sum((attrs->'register'->>'area_m2')::numeric) / 1e6), 1)::float,
                  count(*) FILTER (WHERE attrs->'register' ? 'reservoir')
             FROM entity WHERE type IN ('dam', 'reservoir') AND attrs->'register'->>'source' = %s GROUP BY 1 ORDER BY 1""",
        [SOURCE],
    ).fetchall()
    return {t: {"n": n, "km2": a} if t == "reservoir" else {"n": n, "at_reservoir": r} for t, n, a, r in rows}
