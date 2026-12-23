"""The hydrographic areas of Slovenia as entities of type ``catchment``, in four levels (plan 12, B2).

Input: the newest ``raw/drsv_hidro/files/catchments_<1..4>_<yyyymmdd>.zip`` of the connector ``drsv_hidro``: 6 river
basins (level 1), 31, 154 and 583 areas within them. Each is a polygon with its code; the code of a level
leads to the one above it, which becomes ``entity.parent_id``. The register's code is kept in ``entity_xref``
(``drsv_hgo:<level>:<code>``), the level and the stated area in ``attrs.register``.

An area is the land that drains **directly** into its stretch of river, not everything upstream of it: the level 4
area "Sava at Litija" does not hold the upper Sava.

Idempotent; an area a later file no longer has is left alone and counted.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from soca_fm.store import db

from .hazards import polygons_wkb
from .shapefile import read_polygons

SOURCE = "drsv_hidro"
SCHEME = "drsv_hgo"
SRID = 3794
ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV"}
Conn = psycopg.Connection[Any]

_STAGE = """
CREATE TEMP TABLE _c (level integer, code text, parent text, name text, register jsonb, wkb bytea, geom geometry, entity_id bigint) ON COMMIT DROP
"""
_GEOM = f"""
UPDATE _c SET geom = ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_Transform(
    ST_MakeValid(ST_GeomFromWKB(wkb, {SRID}), 'method=structure'), 4326), 'method=structure'), 3)),
    entity_id = (SELECT x.entity_id FROM entity_xref x WHERE x.scheme = '{SCHEME}' AND x.code = _c.code)
"""
_CREATE = f"""
WITH made AS (
  INSERT INTO entity (type, name, geom, geom_quality, access_class, attrs)
  SELECT 'catchment', name, geom, 'exact', 'public', jsonb_build_object('origin', '{SOURCE}:' || code, 'register', register)
    FROM _c WHERE entity_id IS NULL ORDER BY level, code
  RETURNING entity_id, attrs->>'origin' AS origin
)
UPDATE _c SET entity_id = made.entity_id FROM made WHERE made.origin = '{SOURCE}:' || _c.code
"""
_UPDATE = """
UPDATE entity e SET name = c.name, geom = c.geom, attrs = e.attrs || jsonb_build_object('register', c.register)
  FROM _c c WHERE e.entity_id = c.entity_id
   AND (e.name <> c.name OR e.attrs->'register' IS DISTINCT FROM c.register OR NOT ST_Equals(e.geom, c.geom))
"""
_XREF = f"INSERT INTO entity_xref (entity_id, scheme, code) SELECT entity_id, '{SCHEME}', code FROM _c ON CONFLICT (scheme, code) DO NOTHING"
_PARENT = """
UPDATE entity e SET parent_id = p.entity_id FROM _c c JOIN _c p ON p.code = c.parent
 WHERE e.entity_id = c.entity_id AND e.parent_id IS DISTINCT FROM p.entity_id
"""


def newest(data_dir: Path, level: int) -> Path | None:
    files = sorted((data_dir / "raw" / SOURCE / "files").glob(f"catchments_{level}_*.zip"))
    return files[-1] if files else None


def read(path: Path, level: int) -> list[tuple[Any, ...]]:
    """(level, code, the parent's code, name, register, WKB) of each area. An area the border cuts in two is two
    records of one code: they are put together."""
    here, above = f"HGO{ROMAN[level]}", f"HGO{ROMAN[level - 1]}_ID" if level > 1 else None
    areas: dict[str, tuple[str | None, str, float, list[Any]]] = {}
    with zipfile.ZipFile(path) as z:
        for s in read_polygons(z, f"DRSV_HGO_{ROMAN[level]}",
                               keep=(f"{here}_ID", f"{here}_IME", "KOL_VRED", *([above] if above else []))):  # fmt: skip
            code = s.attrs[f"{here}_ID"]
            parent = f"{level - 1}:{s.attrs[above]}" if above else None
            _p, _n, km2, rings = areas.get(code, (None, "", 0.0, []))
            areas[code] = (parent, s.attrs[f"{here}_IME"], km2 + float(s.attrs["KOL_VRED"]), rings + s.parts)
    return [
        (
            level,
            f"{level}:{code}",
            parent,
            name,
            Jsonb({"source": SOURCE, "level": level, "area_km2": round(km2, 2)}),
            polygons_wkb(rings),
        )
        for code, (parent, name, km2, rings) in areas.items()
    ]


def run(conn: Conn, data_dir: Path) -> dict[str, Any]:
    rows: list[tuple[Any, ...]] = []
    for level in ROMAN:
        path = newest(data_dir, level)
        if path is None:
            raise FileNotFoundError(
                "the four files of catchments are not on disk: run `python -m soca_fm.ingest drsv_hidro "
                "--layers catchments_1,catchments_2,catchments_3,catchments_4` first"
            )
        rows += read(path, level)
    with conn.transaction():
        conn.execute(_STAGE)
        n = db.copy_rows(conn, "_c", ["level", "code", "parent", "name", "register", "wkb"], rows)
        conn.execute(_GEOM)
        created = conn.execute(_CREATE).rowcount
        updated = conn.execute(_UPDATE).rowcount
        conn.execute(_XREF)
        conn.execute(_PARENT)
        missing = conn.execute(
            f"SELECT count(*) FROM entity_xref x WHERE x.scheme = '{SCHEME}' AND NOT EXISTS (SELECT 1 FROM _c WHERE code = x.code)"
        ).fetchone()
        conn.execute("DROP TABLE _c")
    return {"catchments": n, "created": created, "updated": updated, "missing": missing[0] if missing else 0}


def check(conn: Conn) -> dict[str, Any]:
    """Areas per level, their area beside the one the register states, and those without a parent below level 1."""
    rows = conn.execute(
        """SELECT (attrs->'register'->>'level')::int, count(*), round(sum(ST_Area(geom::geography)) / 1e6)::int,
                  round(sum((attrs->'register'->>'area_km2')::numeric))::int, count(*) FILTER (WHERE parent_id IS NULL)
             FROM entity WHERE type = 'catchment' AND attrs->'register'->>'source' = %s GROUP BY 1 ORDER BY 1""",
        [SOURCE],
    ).fetchall()
    return {str(lv): {"n": n, "km2": a, "stated_km2": b, "without_parent": p} for lv, n, a, b, p in rows}
