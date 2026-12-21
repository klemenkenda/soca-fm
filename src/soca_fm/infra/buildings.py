"""The buildings of the country (plan 12, B5): GURS real estate cadastre -> ``building``.

Input: the newest ``raw/gurs_kn/files/buildings_<yyyymmdd>.zip`` of the connector ``gurs_kn``: a point per
building and a row per part of a building with its use and area.

``use`` is the group (``GROUPS``) with the largest area among the building's parts; cellars, garages, terraces
and the like (``ACCESSORY``) decide only where there is nothing else. ``uses`` holds every code.

``people`` is an **estimate**: the residents of each cell of the census grid (``pop_grid``, 1 km) are
spread over the residential area of the buildings in it. It adds up to the cell's count and is meant for
sums over an area; it says nothing about who lives in one building. Cells with residents and no residential
building keep theirs unplaced; the import reports how many.

The table is replaced whole, in one transaction; ``register_import`` says which file it holds. When the
population grid is imported anew, ``--again`` spreads it again.
"""

from __future__ import annotations

import csv
import io
import logging
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.store import db

from .population import CELL, YEAR
from .shapefile import read_points

log = logging.getLogger(__name__)
SOURCE = "gurs_kn"
LAYER = "buildings"
REGISTER = f"{SOURCE}:{LAYER}"
SRID = 3794
CODES = "sifranti/VRSTE_DEJANSKIH_RAB_DEL_ST.CSV"
# the cadastre's codes of the actual use of a part of a building
GROUPS: dict[str, tuple[int, ...]] = {
    "residential": (1, 2, 3, 4, 47),
    "accommodation": (5, 6, 48),
    "education": (24, 43),
    "health": (25, 44),
    "emergency": (32,),  # protection, rescue, shelters
    "public": (8, 31, 41, 51),
    "culture": (22, 23, 26, 30, 42, 46, 50, 53, 56),  # and sport and religion
    "commerce": (7, 9, 10, 11, 12, 49, 52, 55),
    "industry": (17, 18, 20, 21),  # and storage
    "utilities": (13, 14, 19, 54),  # energy, communications, transport
    "agriculture": (27, 28, 29, 45, 58, 60),
}
ACCESSORY = {"garage": (15, 16), "other": (33, 34, 35, 36, 37, 38, 39, 40, 57, 59)}
UNKNOWN = "unknown"  # a building without a described part
GROUP_OF = {code: group for table in (GROUPS, ACCESSORY) for group, codes in table.items() for code in codes}
# names in the code list by which a changed list is noticed
NAMES = {1: "stanovanje v enostanovanjski stavbi", 2: "stanovanje", 43: "šola, vrtec", 44: "bolnica, zdravstveni dom"}
FIELDS = ("EID_STAVBA", "STEVILO_ET", "STEVILO_ST", "LETO_IZGRA", "BRUTO_TLOR")
Conn = psycopg.Connection[Any]

_STAGE = """
CREATE TEMP TABLE _b (id bigint, floors smallint, dwellings smallint, built smallint, footprint real, x float8, y float8) ON COMMIT DROP;
CREATE TEMP TABLE _p (id bigint, code smallint, area real) ON COMMIT DROP;
CREATE TEMP TABLE _g (code smallint PRIMARY KEY, grp text, accessory boolean) ON COMMIT DROP
"""
_USE = """
CREATE TEMP TABLE _use ON COMMIT DROP AS
SELECT id, (array_agg(grp ORDER BY accessory, a DESC, grp))[1] AS use, sum(a) AS area,
       sum(a) FILTER (WHERE grp = 'residential') AS residential, bool_or(grp = 'residential') AS lived
  FROM (SELECT id, coalesce(g.grp, 'other') AS grp, coalesce(g.accessory, true) AS accessory, sum(coalesce(area, 0)) AS a
          FROM _p LEFT JOIN _g g USING (code) GROUP BY 1, 2, 3) s
 GROUP BY id;
CREATE TEMP TABLE _codes ON COMMIT DROP AS SELECT id, array_agg(DISTINCT code ORDER BY code) AS uses FROM _p WHERE code IS NOT NULL GROUP BY 1;
ANALYZE _use; ANALYZE _codes
"""
# a dwelling whose area is not known counts as one of SMALL m2, so that its people are not lost
SMALL = 50
_PLACED = f"""
CREATE TEMP TABLE _placed ON COMMIT DROP AS
SELECT b.id, ST_Transform(p, 4326) AS geom, coalesce(u.use, '{UNKNOWN}') AS use, coalesce(c.uses, '{{}}') AS uses,
       u.area, coalesce(u.residential, 0) AS residential,
       CASE WHEN u.lived THEN greatest(u.residential, {SMALL}) END AS weight,
       b.footprint, b.floors, b.dwellings, b.built,
       floor(ST_X(l) / {CELL})::int AS ce, floor(ST_Y(l) / {CELL})::int AS cn
  FROM _b b LEFT JOIN _use u USING (id) LEFT JOIN _codes c USING (id),
       LATERAL (SELECT ST_SetSRID(ST_MakePoint(b.x, b.y), {SRID}) AS p) q, LATERAL (SELECT ST_Transform(p, 3035) AS l) t;
CREATE INDEX ON _placed USING gist (geom); CREATE INDEX ON _placed (cn, ce); ANALYZE _placed
"""
_AREAS = """
CREATE TEMP TABLE _m ON COMMIT DROP AS
SELECT entity_id, ST_Subdivide(geom, 128) AS geom FROM entity WHERE type = 'municipality' AND geom IS NOT NULL;
CREATE INDEX ON _m USING gist (geom); ANALYZE _m;
CREATE TEMP TABLE _in ON COMMIT DROP AS
SELECT p.id, min(m.entity_id) AS municipality_id FROM _placed p JOIN _m m ON ST_Intersects(m.geom, p.geom) GROUP BY 1;
ANALYZE _in
"""
_CELL_ID = f"'CRS3035RES{CELL}mN' || cn::bigint * {CELL} || 'E' || ce::bigint * {CELL}"
_WRITE = f"""
INSERT INTO building (building_id, geom, use, uses, area_m2, residential_m2, footprint_m2, floors, dwellings, built,
                      municipality_id, people)
SELECT p.id, p.geom, p.use, p.uses, p.area, p.residential, p.footprint, p.floors, p.dwellings, p.built, i.municipality_id,
       CASE WHEN p.weight IS NULL THEN 0 ELSE coalesce(g.total * p.weight / sum(p.weight) OVER (PARTITION BY p.cn, p.ce), 0) END
  FROM _placed p LEFT JOIN _in i USING (id)
  LEFT JOIN pop_grid g ON g.year = %s AND g.cell_id = {_CELL_ID}
"""
_NOTE = """
INSERT INTO register_import (register, file, rows) VALUES (%s, %s, %s)
ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, rows = EXCLUDED.rows, imported_at = now()
"""


def newest(data_dir: Path) -> Path | None:
    files = sorted((data_dir / "raw" / SOURCE / "files").glob(f"{LAYER}_*.zip"))
    return files[-1] if files else None


def number(text: str) -> float | None:
    """A number of the attribute table; None where it is empty or did not fit its column ("****")."""
    try:
        return float(text)
    except ValueError:
        return None


def _whole(text: str, most: int = 32767) -> int | None:
    n = number(text)
    return int(n) if n is not None and 0 < n <= most else None


def _member(z: zipfile.ZipFile, part: str) -> str:
    found = [n for n in z.namelist() if part in n]
    if len(found) != 1:
        raise ValueError(f"{z.filename}: {len(found)} members like {part!r}, not one")
    return found[0]


def points(z: zipfile.ZipFile) -> Iterator[tuple[Any, ...]]:
    """(id, floors, dwellings, year, footprint, x, y) of each building with a point."""
    with zipfile.ZipFile(io.BytesIO(z.read(_member(z, "_stavbe_")))) as inner:
        stem = next(n for n in inner.namelist() if n.endswith("_tocka.shp"))[:-4]
        for s in read_points(inner, stem, keep=FIELDS):
            x, y = s.parts[0][0]
            a = s.attrs
            yield (int(a["EID_STAVBA"]), _whole(a["STEVILO_ET"]), _whole(a["STEVILO_ST"]), _whole(a["LETO_IZGRA"], 2100),
                   number(a["BRUTO_TLOR"]), x, y)  # fmt: skip


def parts(z: zipfile.ZipFile) -> Iterator[tuple[Any, ...]]:
    """(building, code of use, area) of each part."""
    with z.open(_member(z, "_deli_stavb_")) as f:
        for r in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline="")):
            if r["EID_STAVBA"]:
                yield int(r["EID_STAVBA"]), _whole(r["VRSTA_DEJANSKE_RABE_DEL_ST_ID"]), number(r["POVRSINA"])


def _codes(z: zipfile.ZipFile) -> None:
    with z.open(CODES) as f:
        names = {int(r["id"]): r["nazivSl"].strip() for r in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))}
    changed = {c: names.get(c) for c, n in NAMES.items() if names.get(c) != n}
    if changed:
        raise ValueError(f"{z.filename}: the code list of uses has changed: {changed}")
    for code in sorted(set(names) - set(GROUP_OF)):
        log.warning("[buildings] a new use counts as 'other': %d %s", code, names[code])


def run(conn: Conn, data_dir: Path, again: bool = False) -> dict[str, Any]:
    path = newest(data_dir)
    if path is None:
        raise FileNotFoundError("no buildings_<date>.zip on disk: run `python -m soca_fm.ingest gurs_kn` first")
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [REGISTER]).fetchone()
    if held and held[0] == path.name and not again:
        return {"file": path.name, "skipped": True}
    with conn.transaction(), zipfile.ZipFile(path) as z:
        _codes(z)
        conn.execute(_STAGE)
        db.copy_rows(conn, "_g", ["code", "grp", "accessory"],
                     ((c, g, c not in {x for v in GROUPS.values() for x in v}) for c, g in GROUP_OF.items()))  # fmt: skip
        n = db.copy_rows(conn, "_b", ["id", "floors", "dwellings", "built", "footprint", "x", "y"], points(z))
        if not n:
            raise ValueError(f"{path.name}: no buildings")
        m = db.copy_rows(conn, "_p", ["id", "code", "area"], parts(z))
        for step in (_USE, _PLACED, _AREAS):
            conn.execute(step)
        conn.execute("DELETE FROM building")
        conn.execute(_WRITE, [YEAR])
        conn.execute(_NOTE, [REGISTER, path.name, n])
        conn.execute("DROP TABLE _b, _p, _g, _use, _codes, _placed, _m, _in")
    conn.execute("ANALYZE building")
    return {"file": path.name, "buildings": n, "parts": m, **_people(conn)}


def _people(conn: Conn) -> dict[str, int]:
    row = conn.execute(
        "SELECT (SELECT coalesce(sum(people::float8), 0) FROM building), (SELECT coalesce(sum(total), 0) FROM pop_grid WHERE year = %s)",
        [YEAR],
    ).fetchone()
    assert row is not None
    return {"people": round(row[0]), "unplaced": round(row[1] - row[0])}


def check(conn: Conn) -> dict[str, Any]:
    """The sums of the table."""
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [REGISTER]).fetchone()
    if held is None:
        return {}
    row = conn.execute(
        "SELECT count(*), sum(dwellings), round((sum(residential_m2::float8) / 1e6)::numeric, 1)::float8, "
        "count(*) FILTER (WHERE municipality_id IS NULL) FROM building"
    ).fetchone()
    assert row is not None
    uses = dict(conn.execute("SELECT use, count(*) FROM building GROUP BY 1 ORDER BY 2 DESC").fetchall())
    return {"file": held[0], "buildings": row[0], "dwellings": row[1], "residential_km2": row[2],
            "outside_municipalities": row[3], "uses": uses, **_people(conn)}  # fmt: skip
