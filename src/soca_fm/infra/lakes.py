"""Lakes of the state water cadastre as entities of the type ``water_body`` (plan 12, B8).

Input: the newest ``areas_<date>.zip`` of the connector ``drsv_hidro``; of it the areas of standing water
("stoječa voda") that the register calls lake or pond, oxbow, intermittent lake or flooded pit. Salt pans,
basins and other works are left out; reservoirs are entities of their own (``reservoirs``).

- **Kept**: from ``LEAST`` m2 (1 ha) on, and lakes with a name from ``NAMED`` m2 (0.1 ha) on, for the small
  lakes in the mountains. A mere word for a pond (``WORDS``) is no name. Thousands of ponds are below that.
- **Pieces**: the register draws many slivers along a shore as areas of their own with the lake's name. Pieces of
  one name within ``SAME`` metres are one lake; without a name, within ``JOIN`` metres.
- **Kind** (``attrs.register.kind``): ``lake``, ``oxbow``, ``intermittent``, ``pit``. The register calls Velenjsko
  jezero natural, which lies where a mine sank, so what it says about the origin is not taken over.
- **Lake Cerknica is missing**: the register has no area for it; it is made by ``cerknica``.

A gauge (``monitoring_station`` of kind ``hydro``) whose water has the name of a lake in reach gets the relation
``measures`` to it, ``source = 'derived:lakes'``: within ``GAUGE`` metres, or ``SETTLEMENT`` when only its
settlement is known.

The code in ``entity_xref`` (scheme ``drsv_lake``) is the smallest one of the pieces. Idempotent; what a later file
no longer has is left alone and counted.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.ingest import textutil
from soca_fm.store import db

from .hazards import polygons_wkb
from .reservoirs import _CREATE, _UPDATE, JOIN, SOURCE, SRID, newest
from .shapefile import read_polygons

SCHEME = "drsv_lake"
DERIVED = "derived:lakes"
LEAST = 10_000
NAMED = 1_000
SAME = 300
GAUGE = 300
SETTLEMENT = 2_000
STEM = "HIDRO5_OBM_PV"
STANDING = "4"  # VRSTA_ID
KINDS = {"1": "lake", "2": "oxbow", "3": "intermittent", "7": "pit"}  # TIPSV_ID
WORDS = ["Bajer", "Jezero", "Kal", "Luža", "Mlaka", "Mlake", "Ribnik", "Ribniki", "Stoječa voda"]
Conn = psycopg.Connection[Any]

_STAGE = """
CREATE TEMP TABLE _piece (kind text, code text, name text, wkb bytea, geom geometry) ON COMMIT DROP
"""
_JOIN = f"""
UPDATE _piece SET geom = ST_CollectionExtract(ST_MakeValid(ST_GeomFromWKB(wkb, {SRID}), 'method=structure'), 3),
                  name = CASE WHEN name ~ '^[0-9]{{4}} ' THEN NULL ELSE nullif(name, '') END;
CREATE TEMP TABLE _r ON COMMIT DROP AS
WITH parts AS (
  SELECT *, ST_ClusterDBSCAN(geom, CASE WHEN name IS NULL OR name = ANY(%(words)s) THEN {JOIN} ELSE {SAME} END, 1)
              OVER (PARTITION BY coalesce(name, ''), CASE WHEN name IS NULL THEN kind END) AS part FROM _piece
)
SELECT (array_agg(kind ORDER BY ST_Area(geom) DESC))[1] AS kind, min(code COLLATE "C") AS code, name, ST_Union(geom) AS geom
  FROM parts GROUP BY name, CASE WHEN name IS NULL THEN kind END, part;
DELETE FROM _r WHERE ST_Area(geom) < CASE WHEN name IS NULL OR name = ANY(%(words)s) THEN {LEAST} ELSE {NAMED} END;
CREATE TEMP TABLE _new ON COMMIT DROP AS
SELECT r.code, x.entity_id, 'water_body' AS type,
       coalesce(r.name, CASE r.kind WHEN 'oxbow' THEN 'Unnamed oxbow' WHEN 'pit' THEN 'Unnamed flooded pit' ELSE 'Unnamed lake' END) AS name,
       ST_Transform(ST_Multi(r.geom), 4326) AS geom,
       jsonb_build_object('source', '{SOURCE}', 'kind', r.kind, 'area_m2', round(ST_Area(r.geom))) AS register
  FROM _r r LEFT JOIN entity_xref x ON x.scheme = '{SCHEME}' AND x.code = r.code
"""
_XREF = f"""
INSERT INTO entity_xref (entity_id, scheme, code) SELECT entity_id, '{SCHEME}', code FROM _new ON CONFLICT (scheme, code) DO NOTHING
"""
# a gauge that names a water, and the named lakes in reach; the names are compared in Python
_NEAR = """
SELECT g.entity_id, g.attrs->>'water_body', l.entity_id, l.name, ST_Distance(l.geom::geography, g.geom::geography) AS dist, g.geom_quality
  FROM entity g JOIN entity l ON l.type = 'water_body' AND ST_DWithin(l.geom, g.geom, 0.03)
 WHERE g.type = 'monitoring_station' AND g.attrs->>'kind' = 'hydro' AND g.attrs ? 'water_body' AND g.valid_to IS NULL
   AND NOT (g.attrs ? 'merged_into') AND ST_Distance(l.geom::geography, g.geom::geography) <= CASE WHEN g.geom_quality = 'exact' THEN %s ELSE %s END
 ORDER BY g.entity_id, dist, l.entity_id
"""


def read(path: Path) -> list[tuple[Any, ...]]:
    """(kind, code, name, WKB) of the standing waters that are lakes of some kind."""
    with zipfile.ZipFile(path) as z:
        return [
            (KINDS[s.attrs["TIPSV_ID"]], s.attrs["HOBMPV_ID"], s.attrs["IME"], polygons_wkb(s.parts))
            for s in read_polygons(z, STEM, keep=("HOBMPV_ID", "VRSTA_ID", "TIPSV_ID", "IME"))
            if s.attrs["VRSTA_ID"] == STANDING and s.attrs["TIPSV_ID"] in KINDS
        ]


def gauges(conn: Conn) -> int:
    """Write which gauges measure a lake; remove what no longer holds. Returns how many do."""
    found: dict[int, tuple[int, float, str]] = {}
    for gauge, water, lake, name, dist, quality in conn.execute(_NEAR, [GAUGE, SETTLEMENT]):
        if gauge not in found and textutil.slug(water) == textutil.slug(name):
            found[gauge] = (lake, float(dist), quality)
    pairs = [(g, lake) for g, (lake, _, _) in found.items()]
    conn.execute(
        "DELETE FROM relation WHERE source = %s AND NOT (src_id, dst_id) IN (SELECT * FROM unnest(%s::bigint[], %s::bigint[]))",
        [DERIVED, [g for g, _ in pairs], [lake for _, lake in pairs]],
    )
    for g, (lake, dist, quality) in found.items():
        conn.execute(
            """INSERT INTO relation (src_id, dst_id, type, attrs, source)
               VALUES (%s, %s, 'measures', jsonb_strip_nulls(jsonb_build_object('confidence', 'derived', 'distance_m', %s::int,
                                                                                'position', %s::text)), %s)
               ON CONFLICT (src_id, dst_id, type) DO UPDATE SET attrs = EXCLUDED.attrs, source = EXCLUDED.source""",
            [g, lake, round(dist), None if quality == "exact" else quality, DERIVED],
        )
    return len(found)


def run(conn: Conn, data_dir: Path) -> dict[str, Any]:
    path = newest(data_dir, "areas")
    if path is None:
        raise FileNotFoundError("no areas on disk: run `python -m soca_fm.ingest drsv_hidro --layers areas` first")
    rows = read(path)
    if not rows:
        raise ValueError(f"{path.name} holds no lake: has the register changed its kinds?")
    with conn.transaction():
        conn.execute(_STAGE)
        db.copy_rows(conn, "_piece", ["kind", "code", "name", "wkb"], rows)
        for statement in _JOIN.split(";\n"):  # one at a time: a statement with a parameter stands alone
            conn.execute(statement, {"words": WORDS} if "%(words)s" in statement else None)
        total = conn.execute("SELECT count(*) FROM _new").fetchone()
        counts: dict[str, Any] = {"lakes": total[0] if total else 0}
        counts["created"] = conn.execute(_CREATE).rowcount
        counts["updated"] = conn.execute(_UPDATE).rowcount
        conn.execute(_XREF)
        missing = conn.execute(
            f"SELECT count(*) FROM entity_xref x WHERE scheme = '{SCHEME}' AND NOT EXISTS (SELECT 1 FROM _new WHERE code = x.code)"
        ).fetchone()
        counts["missing"] = missing[0] if missing else 0
        conn.execute("DROP TABLE _piece, _r, _new")
        counts["gauges"] = gauges(conn)
    return counts


def check(conn: Conn) -> dict[str, Any]:
    """How many of each kind, how many with a name, their area, and the gauges on them."""
    rows = conn.execute(
        """SELECT attrs->'register'->>'kind', count(*), count(*) FILTER (WHERE name NOT LIKE 'Unnamed %%'),
                  round(sum((attrs->'register'->>'area_m2')::numeric) / 1e6, 1)::float
             FROM entity WHERE type = 'water_body' AND attrs->'register'->>'source' = %s GROUP BY 1 ORDER BY 1""",
        [SOURCE],
    ).fetchall()
    on = conn.execute("SELECT count(*) FROM relation WHERE source = %s", [DERIVED]).fetchone()
    return {**{k: {"n": n, "named": m, "km2": a} for k, n, m, a in rows}, "gauges": on[0] if on else 0}
