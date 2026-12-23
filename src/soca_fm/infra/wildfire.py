"""How fire-prone the forest near each building and critical entity is (plan 12, part E).

Input: the newest ``raw/zgs/files/fire_risk_<yyyymmdd>.zip`` (connector ``zgs``): every forest section with its degree
of fire risk, 1 very high, 2 high, 3 medium, 4 low, as the Forest Service sets it in its management plans.

The degree belongs to the forest, not to the house. What counts here is the worst forest within ``NEAR`` metres: near
enough for heat and sparks to matter, and for a fire that starts at the house to reach the trees. The distance is a
choice of this project, not of the Forest Service. ``hazard_at.grade`` turns the scale round, so that more is worse as
for the other hazards: 4 very high … 1 low. No row: no forest that near.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.store import db
from soca_fm.store.existing import existing

from .hazards import polygons_wkb
from .shapefile import read_polygons

SOURCE = "zgs"
LAYER = "fire_risk"
REGISTER = f"{SOURCE}:{LAYER}"
HAZARD = "wildfire"
STEM = "pozarna_ogrozenost"
SRID = 3794
NEAR = 100
# the scenarios of exposure_static, each with the lowest grade that is in it
SCENARIOS = {"very_high": 4, "high": 3, "medium": 2, "low": 1}
Conn = psycopg.Connection[Any]

_FOREST = f"""
CREATE TEMP TABLE _forest ON COMMIT DROP AS
SELECT grade, ST_Subdivide(ST_CollectionExtract(ST_MakeValid(ST_GeomFromWKB(wkb, {SRID}), 'method=structure'), 3), 128) AS geom
  FROM _section;
CREATE INDEX ON _forest USING gist (geom); ANALYZE _forest
"""
_BUILDINGS = f"""
INSERT INTO hazard_at (hazard, subject, ref_id, grade)
SELECT '{HAZARD}', 'building', b.building_id, max(f.grade)
  FROM (SELECT building_id, ST_Transform(geom, {SRID}) AS geom FROM building) b JOIN _forest f ON ST_DWithin(f.geom, b.geom, {NEAR})
 GROUP BY 3
"""
# worked out once, as a table: inside the join PostgreSQL would cut the line anew for every forest it tries
_PLACES = f"""
CREATE TEMP TABLE _place ON COMMIT DROP AS
SELECT e.entity_id, m.entity_id AS municipality_id, ST_Transform(
       CASE WHEN GeometryType(e.geom) = 'POINT' THEN e.geom ELSE ST_Intersection(e.geom, m.geom) END, {SRID}) AS geom
  FROM entity e JOIN entity_type t ON t.code = e.type AND t.critical AND {existing("e")}
  JOIN entity m ON m.type = 'municipality' AND ST_Intersects(m.geom, e.geom);
ANALYZE _place
"""
_ENTITIES = f"""
INSERT INTO hazard_at (hazard, subject, ref_id, municipality_id, grade)
SELECT '{HAZARD}', 'entity', e.entity_id, e.municipality_id, max(f.grade)
  FROM _place e JOIN _forest f ON ST_DWithin(f.geom, e.geom, {NEAR})
 GROUP BY 3, 4
"""
_NOTE = """
INSERT INTO register_import (register, file, rows) VALUES (%s, %s, %s)
ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, rows = EXCLUDED.rows, imported_at = now()
"""


def newest(data_dir: Path) -> Path | None:
    files = sorted((data_dir / "raw" / SOURCE / "files").glob(f"{LAYER}_*.zip"))
    return files[-1] if files else None


def read(path: Path) -> list[tuple[int, bytes]]:
    """(grade, WKB) of every forest section."""
    out = []
    with zipfile.ZipFile(path) as z:
        for s in read_polygons(z, STEM, keep=("pozar",)):
            if s.attrs["pozar"] not in ("1", "2", "3", "4"):
                raise ValueError(f"{path.name}: degree {s.attrs['pozar']!r}: the scale has changed")
            out.append((5 - int(s.attrs["pozar"]), polygons_wkb(s.parts)))
    return out


def run(conn: Conn, data_dir: Path) -> dict[str, Any]:
    """Look every building and critical entity up again: the file may be the same while they changed."""
    path = newest(data_dir)
    if path is None:
        raise FileNotFoundError("no forest layer on disk: run `python -m soca_fm.ingest zgs --layers fire_risk` first")
    sections = read(path)
    with conn.transaction():
        conn.execute("CREATE TEMP TABLE _section (grade smallint, wkb bytea) ON COMMIT DROP")
        db.copy_rows(conn, "_section", ["grade", "wkb"], sections)
        conn.execute(_FOREST)
        conn.execute("DELETE FROM hazard_at WHERE hazard = %s", [HAZARD])
        conn.execute(_PLACES)
        n = conn.execute(_BUILDINGS).rowcount + conn.execute(_ENTITIES).rowcount
        if not n:
            raise ValueError(f"{path.name}: no building or entity is near a forest: import those first")
        conn.execute(_NOTE, [REGISTER, path.name, n])
        conn.execute("DROP TABLE _section, _forest, _place")
    return {"sections": len(sections), **check(conn)}


def check(conn: Conn) -> dict[str, Any]:
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [REGISTER]).fetchone()
    if held is None:
        return {}
    out: dict[str, Any] = {"file": held[0], "building": {}, "entity": {}}
    for subject, grade, n in conn.execute(
        "SELECT subject, grade, count(*) FROM hazard_at WHERE hazard = %s GROUP BY 1, 2 ORDER BY 1, 2", [HAZARD]
    ):
        out[subject][str(grade)] = n
    return out
