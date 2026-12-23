"""Fire and police stations from OpenStreetMap: no open national register of either was found (D-101).

Input: the newest ``raw/osm/files/pois_<yyyymmdd>.zip`` (connector ``osm``). What is taken:

- **fire stations** (``fclass`` ``fire_station``) without the offices of the fire brigades' associations, training
  grounds and the like. Most are houses of volunteer societies, not manned day and night:
  ``attrs.register.kind`` is ``professional``, ``volunteer``, ``industrial`` or ``unknown``, read from the name.
- **police** (``police``) without border crossings, municipal wardens and laboratories; ``kind`` is ``station``,
  ``office`` (open for some hours a week), ``administration``, ``special`` (traffic, border, maritime,
  airport) or ``unknown``.

Only what lies in a municipality of Slovenia: the extract reaches a little over the border. Two objects of
one kind within ``SAME`` metres are one place (a point on a building, a building in two parts). A place
without a name is called after its settlement, and ``attrs.register.named`` is false; a bare "Gasilci" or
"Policija" gets the settlement's name added.

Everything has ``attrs.origin`` ``osm:<id>``, so that it can be told apart, and is ``approximate``. An object that was
drawn anew gets a new id: an old entity within ``SAME`` metres that lost its object takes it. What two files in a
row no longer have is ended, not deleted (``store.existing``, D-194): much in OpenStreetMap is lost by mistake and put
back. When a file lacks more than ``LOST`` of all it is suspect and refused.
"""

from __future__ import annotations

import itertools
import logging
import re
import zipfile
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.ingest.osm import LAYERS
from soca_fm.store import db
from soca_fm.store.existing import day_of, existing, settle

from .shapefile import read_points, read_polygons

Conn = psycopg.Connection[Any]
log = logging.getLogger(__name__)
SOURCE = "osm"
SCHEME = "osm"
REGISTER = "osm:stations"
TYPES = {"fire_station": "fire_station", "police": "police_station"}
SAME = 100
LOST = 0.1
NOT = {
    "fire_station": re.compile(r"\bzvez[ae]\b|\bGZ\b|poligon|muzej|gara[zž]", re.I),
    "police_station": re.compile(r"mejni prehod|grani[cč]ni|redarstv|varovanj|laboratorij|rde[cč]a hi[sš]a", re.I),
}
# the first that fits; the house of an association that is also a society's stays
KINDS: dict[str, list[tuple[str, re.Pattern[str]]]] = {
    "fire_station": [
        ("industrial", re.compile(r"\bPIGD\b|industrijsk", re.I)),
        ("professional", re.compile(r"\bPGE\b|poklicn|brigad|gasilska enota|zavod za|gasilsko[- ]re[sš]evaln", re.I)),
        ("volunteer", re.compile(r"\bP?GD\b|prostovoljn|\bdom\b|gasilsk\w* dru[sš]tv", re.I)),
    ],
    "police_station": [
        ("office", re.compile(r"pisarn", re.I)),
        ("special", re.compile(r"prometn|mejne|letali[sš]|pomorsk|izravnaln|vodnik|konjenik", re.I)),
        ("station", re.compile(r"postaj", re.I)),
        ("administration", re.compile(r"uprav", re.I)),
    ],
}
CALLED = {"fire_station": "Gasilski dom", "police_station": "Policija"}


def kind(etype: str, name: str) -> str:
    return next((k for k, pattern in KINDS[etype] if pattern.search(name)), "unknown")


def middle(ring: list[tuple[float, float]]) -> tuple[float, float]:
    """The centroid of an outline; the mean of its corners when it has no area."""
    x0, y0 = ring[0]
    area = sx = sy = 0.0
    for (ax, ay), (bx, by) in itertools.pairwise(ring):
        ax, ay, bx, by = ax - x0, ay - y0, bx - x0, by - y0  # near 0, or the products lose their digits
        cross = ax * by - bx * ay
        area += cross
        sx += (ax + bx) * cross
        sy += (ay + by) * cross
    if abs(area) < 1e-14:
        return sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)
    return x0 + sx / (3 * area), y0 + sy / (3 * area)


def read(path: Path) -> Iterator[tuple[str, str, str, str, float, float]]:
    """(code, entity type, name, kind, lon, lat) of every place of the two kinds that is taken."""
    with zipfile.ZipFile(path) as z:
        for letter, reader, layer in (("a", read_polygons, "areas"), ("n", read_points, "points")):
            for shape in reader(z, LAYERS[layer], keep=("osm_id", "fclass", "name")):
                etype = TYPES.get(shape.attrs["fclass"])
                name = " ".join(shape.attrs["name"].split())
                if etype is None or NOT[etype].search(name):
                    continue
                lon, lat = middle(shape.parts[0]) if letter == "a" else shape.parts[0][0]
                yield f"{letter}{shape.attrs['osm_id']}", etype, name, kind(etype, name), lon, lat


_STAGE = """
CREATE TEMP TABLE _st (code text PRIMARY KEY, type text, name text, kind text, lon float8, lat float8, geom geometry,
                       entity_id bigint, parent_id bigint, settlement text) ON COMMIT DROP
"""
_PLACE = """
UPDATE _st SET geom = ST_SetSRID(ST_MakePoint(lon, lat), 4326);
UPDATE _st s SET parent_id = m.entity_id FROM entity m WHERE m.type = 'municipality' AND ST_Intersects(m.geom, s.geom);
DELETE FROM _st WHERE parent_id IS NULL;
UPDATE _st s SET settlement = m.name FROM entity m WHERE m.type = 'settlement' AND ST_Intersects(m.geom, s.geom);
"""
# of two within SAME metres the better one stays: with a telling name, with any name, an outline, the lower code
_DOUBLES = f"""
SELECT a.code, b.code FROM _st a JOIN _st b ON a.type = b.type AND a.code <> b.code
   AND ST_DWithin(a.geom::geography, b.geom::geography, {SAME})
   AND (a.kind = 'unknown', a.name = '', a.code) < (b.kind = 'unknown', b.name = '', b.code)
 ORDER BY (a.kind = 'unknown', a.name = '', a.code), b.code
"""
_RESOLVE = f"""
UPDATE _st s SET entity_id = x.entity_id FROM entity_xref x WHERE x.scheme = '{SCHEME}' AND x.code = s.code;
WITH free AS (
  SELECT x.entity_id, e.type, e.geom FROM entity_xref x JOIN entity e USING (entity_id)
   WHERE x.scheme = '{SCHEME}' AND NOT EXISTS (SELECT 1 FROM _st s WHERE s.code = x.code)),
pair AS (
  SELECT s.code, f.entity_id, ST_Distance(s.geom::geography, f.geom::geography) AS m
    FROM _st s JOIN free f ON f.type = s.type AND s.entity_id IS NULL
     AND ST_DWithin(s.geom::geography, f.geom::geography, {SAME})),
best AS (SELECT DISTINCT ON (entity_id) code, entity_id, m FROM pair ORDER BY entity_id, m, code)
UPDATE _st s SET entity_id = b.entity_id
  FROM (SELECT DISTINCT ON (code) code, entity_id FROM best ORDER BY code, m, entity_id) b WHERE b.code = s.code
"""
_ATTRS = f"""jsonb_build_object('origin', 'osm:' || s.code, 'register',
             jsonb_build_object('source', '{SOURCE}', 'code', s.code, 'kind', s.kind, 'named', s.name <> ''))"""
# a name that every such house has says nothing without the place
_GENERIC = (
    r"^(gasilci|gasilski dom|gasilni dom|dom gasilcev|gasilska postaja|policija|policijska (postaja|pisarna|uprava))$"
)
_NAME = f"""CASE WHEN s.name = '' THEN concat_ws(' ', s.called, s.settlement)
                 WHEN s.name ~* '{_GENERIC}' THEN concat_ws(' ', s.name, s.settlement) ELSE s.name END"""
_WRITE = f"""
ALTER TABLE _st ADD COLUMN called text;
UPDATE _st SET called = CASE type WHEN 'fire_station' THEN '{CALLED["fire_station"]}' ELSE '{CALLED["police_station"]}' END;
UPDATE entity e SET name = {_NAME}, geom = s.geom, parent_id = s.parent_id, attrs = e.attrs || {_ATTRS}
  FROM _st s WHERE s.entity_id = e.entity_id AND NOT coalesce((e.attrs->>'locked')::boolean, false)
   AND (e.name <> {_NAME} OR e.parent_id IS DISTINCT FROM s.parent_id OR NOT e.attrs @> {_ATTRS}
        OR NOT ST_OrderingEquals(e.geom, s.geom));
WITH made AS (
  INSERT INTO entity (type, name, geom, geom_quality, parent_id, access_class, attrs)
  SELECT s.type, {_NAME}, s.geom, 'approximate', s.parent_id, 'public', {_ATTRS}
    FROM _st s WHERE s.entity_id IS NULL ORDER BY s.code RETURNING entity_id, attrs->'register'->>'code' AS code)
UPDATE _st s SET entity_id = made.entity_id FROM made WHERE made.code = s.code;
DELETE FROM entity_xref x USING _st s WHERE x.scheme = '{SCHEME}' AND x.entity_id = s.entity_id AND x.code <> s.code;
INSERT INTO entity_xref (entity_id, scheme, code) SELECT entity_id, '{SCHEME}', code FROM _st
ON CONFLICT (scheme, code) DO NOTHING
"""
_HELD = f"""
SELECT x.entity_id, {existing("e")}, EXISTS (SELECT 1 FROM _st s WHERE s.entity_id = x.entity_id), x.code = ANY(%s)
  FROM entity_xref x JOIN entity e USING (entity_id) WHERE x.scheme = '{SCHEME}'
"""
_NOTE = """
INSERT INTO register_import (register, file, rows) VALUES (%s, %s, %s)
ON CONFLICT (register) DO UPDATE SET file = EXCLUDED.file, rows = EXCLUDED.rows, imported_at = now()
"""


def load(conn: Conn, path: Path, again: bool = False) -> dict[str, Any]:
    """Write the places of one file. The caller's transaction decides when it is final."""
    held = conn.execute("SELECT file FROM register_import WHERE register = %s", [REGISTER]).fetchone()
    if held and held[0] == path.name and not again:
        return {"file": path.name, "skipped": True}
    conn.execute(_STAGE)
    n = db.copy_rows(conn, "_st", ("code", "type", "name", "kind", "lon", "lat"), read(path))
    conn.execute(_PLACE)
    gone: set[str] = set()
    for better, worse in conn.execute(_DOUBLES).fetchall():
        if better not in gone:
            gone.add(worse)
    conn.execute("DELETE FROM _st WHERE code = ANY(%s)", [sorted(gone)])
    conn.execute(_RESOLVE)
    known = conn.execute(_HELD, [sorted(gone)]).fetchall()
    before = sum(e for _, e, _, _ in known)
    now_lost = sum(e and not here for _, e, here, _ in known)
    if now_lost > max(5, LOST * before):
        raise ValueError(f"{path.name} lacks {now_lost} of the {before} places held: not imported")
    new = conn.execute("SELECT count(*) FROM _st WHERE entity_id IS NULL").fetchone()
    conn.execute(_WRITE)
    changes = settle(
        conn,
        log,
        day_of(path.name),
        {i for i, _, here, _ in known if here},
        {i for i, _, here, _ in known if not here},
        doubles={i for i, _, here, double in known if double and not here},
        twice=True,
    )
    kinds: Counter[str] = Counter()
    for etype, k, m in conn.execute("SELECT type, kind, count(*) FROM _st GROUP BY 1, 2 ORDER BY 1, 2"):
        kinds[f"{etype}:{k}"] = m
    total = sum(kinds.values())
    conn.execute(_NOTE, [REGISTER, path.name, total])
    conn.execute("DROP TABLE _st")
    return {"file": path.name, "read": n, "doubles": len(gone), "places": total, "new": new[0] if new else 0,
            **changes, **kinds}  # fmt: skip


def run(conn: Conn, data_dir: Path, again: bool = False) -> dict[str, Any]:
    """Import the newest file on disk."""
    files = sorted((data_dir / "raw" / SOURCE / "files").glob("pois_*.zip"))
    if not files:
        raise FileNotFoundError("no file of osm on disk: run `python -m soca_fm.ingest osm` first")
    return load(conn, files[-1], again)
