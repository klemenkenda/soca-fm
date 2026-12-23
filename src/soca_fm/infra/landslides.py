"""How likely landslides are at each building and critical entity: the 1:25,000 warning map of GeoZS and DRSV.

Input: the newest ``raw/drsv_hidro/files/landslide_<yyyymmdd>.zip`` (connector ``drsv_hidro``, layer
``landslide``): a raster of 5 m in D96/TM, the largest of the grades for slides, rock falls and debris flows:

    0 negligible, 1 very small, 2 small, 3 medium, 4 large, 5 very large; no data where there is no map yet

The grade under each building's point, and the largest grade along each critical entity (a line is looked at every
``STEP`` metres, per municipality), go into ``hazard_at``. ``infra.exposure`` makes sums of them.

What the map is: where a slide may **start**, at a scale of 1:25,000 (accurate to 25 m), made municipality by
municipality. A house on safe ground below a steep slope has a low grade though a debris flow may reach it, and a
municipality that is not mapped has no grade. It serves to say where to look closer, not what will happen.
"""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import psycopg

from soca_fm.store import db
from soca_fm.store.existing import existing

from .geotiff import Raster

log = logging.getLogger(__name__)
SOURCE = "drsv_hidro"
LAYER = "landslide"
REGISTER = f"{SOURCE}:{LAYER}"
HAZARD = "landslide"
SRID = 3794
STEP = 25  # metres
# the scenarios of exposure_static, each with the lowest grade that is in it
SCENARIOS = {"very_high": 5, "high": 4, "medium": 3, "valid": 0}
Conn = psycopg.Connection[Any]

_BUILDINGS = f"""
SELECT building_id, 0, ST_X(p), ST_Y(p) FROM (SELECT building_id, ST_Transform(geom, {SRID}) AS p FROM building) b
"""
_ENTITIES = f"""
SELECT e.entity_id, m.entity_id, ST_X(d.geom), ST_Y(d.geom)
  FROM entity e JOIN entity_type t ON t.code = e.type AND t.critical AND {existing("e")}
  JOIN entity m ON m.type = 'municipality' AND ST_Intersects(m.geom, e.geom),
       LATERAL ST_DumpPoints(ST_Segmentize(ST_Transform(
           CASE WHEN GeometryType(e.geom) = 'POINT' THEN e.geom ELSE ST_Intersection(e.geom, m.geom) END, {SRID}), {STEP})) d
"""
_NOTE = """
INSERT INTO register_import (register, file, rows) VALUES (%s, %s, %s)
ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, rows = EXCLUDED.rows, imported_at = now()
"""


def newest(data_dir: Path) -> Path | None:
    files = sorted((data_dir / "raw" / SOURCE / "files").glob(f"{LAYER}_*.zip"))
    return files[-1] if files else None


def raster(path: Path) -> Raster:
    with zipfile.ZipFile(path) as z:
        found = [n for n in z.namelist() if n.lower().endswith(".tif")]
        if len(found) != 1:
            raise ValueError(f"{path.name}: {len(found)} rasters, not one")
        return Raster(z.read(found[0]))


def _grades(conn: Conn, query: str, map_: Raster) -> dict[tuple[int, int], int]:
    """{(id, municipality): the largest grade at its points}; what the map does not cover is left out."""
    rows = conn.execute(query).fetchall()
    if not rows:
        return {}
    ids = np.array([(r[0], r[1]) for r in rows], np.int64)
    grade = map_.sample(np.array([r[2] for r in rows], float), np.array([r[3] for r in rows], float))
    if grade.max() > max(SCENARIOS.values()):
        raise ValueError(f"the map holds a grade {grade.max()}: its scale has changed")
    out: dict[tuple[int, int], int] = {}
    for (ref, municipality), g in zip(ids.tolist(), grade.tolist(), strict=True):
        if g >= 0 and g > out.get((ref, municipality), -1):
            out[ref, municipality] = g
    return out


def run(conn: Conn, data_dir: Path) -> dict[str, Any]:
    """Look every building and critical entity up again: the file may be the same while they changed."""
    path = newest(data_dir)
    if path is None:
        raise FileNotFoundError(
            "no landslide map on disk: run `python -m soca_fm.ingest drsv_hidro --layers landslide` first"
        )
    map_ = raster(path)
    out: dict[str, Any] = {"file": path.name}
    with conn.transaction():
        conn.execute("DELETE FROM hazard_at WHERE hazard = %s", [HAZARD])
        for subject, query in (("building", _BUILDINGS), ("entity", _ENTITIES)):
            grades = _grades(conn, query, map_)
            db.copy_rows(conn, "hazard_at", ["hazard", "subject", "ref_id", "municipality_id", "grade"],
                         ((HAZARD, subject, ref, m, g) for (ref, m), g in grades.items()))  # fmt: skip
            out[subject] = {str(g): sum(1 for v in grades.values() if v == g) for g in sorted(set(grades.values()))}
        n = sum(sum(v.values()) for v in out.values() if isinstance(v, dict))
        if not n:
            raise ValueError(f"{path.name}: no building or entity lies on the map: import those first")
        conn.execute(_NOTE, [REGISTER, path.name, n])
    return out


def check(conn: Conn) -> dict[str, Any]:
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [REGISTER]).fetchone()
    if held is None:
        return {}
    rows = conn.execute(
        "SELECT subject, grade, count(*) FROM hazard_at WHERE hazard = %s GROUP BY 1, 2 ORDER BY 1, 2", [HAZARD]
    ).fetchall()
    out: dict[str, Any] = {"file": held[0], "building": {}, "entity": {}}
    for subject, grade, n in rows:
        out[subject][str(grade)] = n
    return out
