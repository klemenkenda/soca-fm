"""Spatial units of the GURS register as entities: municipalities, administrative units,
settlements, and the official codes of the statistical regions.

Input: ``raw/gurs_rpe/files/<layer>.geojson.gz`` as the connector ``gurs_rpe`` wrote them, in
D96/TM (EPSG:3794). The outlines are transformed and repaired in the database.

Which entity a unit is:

1. the one that already carries its register identifier (``gurs_eid``), else
2. the one the series of other sources already made: a municipality under the name the 112
   series use (``obcina:<slug>``), an administrative unit under the name of the police files
   (``upravna_enota:<slug>``), a statistical region by its name; else
3. a new one.

So the 212 municipalities that existed without an outline get one, and nothing is made twice.
What the register says goes into ``attrs.register`` (the registry's own sync keeps that key) and
into ``entity_xref``:

    gurs_eid                 the 18-digit identifier, every unit
    gurs_obcina              the municipality's code (1 to 213)
    gurs_obcina_mid          its older eight-digit identifier, which the 112 reports carry
    gurs_upravna_enota       the administrative unit's code
    gurs_statisticna_regija  the statistical region's code (1 to 12)
    gurs_naselje             municipality code times 1000 plus the settlement's code within it

A statistical region keeps the outline the registry gave it (``registry.entities.sync_regions``
writes that one at every sync); the register's outline is only used to find the region of a
municipality. Parents: settlement → municipality (as the register says), municipality →
statistical region (where its inner point lies), administrative unit → country.

Idempotent: a second run over the same files changes no row. A unit that a later download no
longer has is left alone and counted (``missing``).
"""

from __future__ import annotations

import dataclasses
import gzip
import json
import logging
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from soca_fm.ingest import textutil
from soca_fm.store import db

log = logging.getLogger(__name__)
SOURCE = "gurs_rpe"
SRID = 3794
Conn = psycopg.Connection[Any]


@dataclasses.dataclass(frozen=True)
class Layer:
    type: str  # entity_type.code
    eid: str  # the property with the unit's identifier
    scheme: str  # entity_xref.scheme of its code
    known_as: str | None = None  # the scheme under which other sources already know it, by slug of the name
    outline: bool = True  # False: the entity keeps the outline it has


LAYERS = {
    "statistical_regions": Layer("statistical_region", "EID_STATISTICNA_REGIJA", "gurs_statisticna_regija", outline=False),
    "municipalities": Layer("municipality", "EID_OBCINA", "gurs_obcina", known_as="obcina"),
    "admin_units": Layer("admin_unit", "EID_UPRAVNA_ENOTA", "gurs_upravna_enota", known_as="upravna_enota"),
    "settlements": Layer("settlement", "EID_NASELJE", "gurs_naselje"),
}  # fmt: skip


def path_of(data_dir: Path, layer: str) -> Path:
    return data_dir / "raw" / SOURCE / "files" / f"{layer}.geojson.gz"


def read(path: Path, layer: str) -> list[dict[str, Any]]:
    """The units of one file: identifier, codes, name, what the register says, outline as GeoJSON text."""
    spec = LAYERS[layer]
    with gzip.open(path, "rt", encoding="utf-8") as f:
        fc = json.load(f)
    crs = str(((fc.get("crs") or {}).get("properties") or {}).get("name") or "")
    if not crs.endswith(f":{SRID}"):
        raise ValueError(f"{path.name}: coordinates in {crs or 'an unnamed grid'}, expected EPSG:{SRID}")
    out = []
    for f_ in fc["features"]:
        p = f_["properties"]
        eid, name = str(p[spec.eid]), str(p["NAZIV"]).strip()
        code = str(p["SESTAVLJENA_SIFRA"] if layer == "settlements" else p["SIFRA"])
        codes = [("gurs_eid", eid), (spec.scheme, code)]
        register: dict[str, Any] = {
            "source": SOURCE,
            "eid": eid,
            "code": int(p["SIFRA"]),
            "changed": p.get("DATUM_SYS"),
        }
        if layer == "municipalities":
            codes.append(("gurs_obcina_mid", eid[9:17]))
            register["mid"] = eid[9:17]
            register["urban"] = bool(p.get("OZNAKA_MESTNE_OBCINE"))
        if p.get("NAZIV_DJ"):
            register["name_second_language"] = p["NAZIV_DJ"]
        out.append(
            {
                "layer": layer,
                "eid": eid,
                "name": name,
                "slug": textutil.slug(name),
                "parent_eid": str(p["EID_OBCINA"]) if layer == "settlements" else None,
                "codes": codes,
                "register": register,
                "geojson": json.dumps(f_["geometry"], separators=(",", ":")),
            }
        )
    if len({u["eid"] for u in out}) != len(out):
        raise ValueError(f"{path.name}: an identifier occurs twice")
    return out


_STAGE = """
CREATE TEMP TABLE _unit (
  layer text, eid text PRIMARY KEY, type text, name text, parent_eid text, register jsonb, outline boolean,
  gj text, geom geometry, entity_id bigint
) ON COMMIT DROP;
CREATE TEMP TABLE _unit_code (eid text, scheme text, code text, PRIMARY KEY (scheme, code)) ON COMMIT DROP;
"""
# Polygons only, valid, in WGS 84. A ring that touches itself becomes valid without moving a point.
_GEOM = f"""
UPDATE _unit SET geom = ST_Multi(ST_CollectionExtract(ST_MakeValid(
         ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(gj), {SRID}), 4326)), 3))
"""
_CREATE = """
WITH made AS (
  INSERT INTO entity (type, name, geom, geom_quality, access_class, attrs)
  SELECT u.type, u.name, u.geom, 'exact',
         'public', jsonb_build_object('origin', 'gurs_rpe:' || u.eid, 'register', u.register)
    FROM _unit u WHERE u.entity_id IS NULL ORDER BY u.eid
  RETURNING entity_id, attrs->'register'->>'eid' AS eid
)
UPDATE _unit u SET entity_id = made.entity_id FROM made WHERE made.eid = u.eid
"""
# The name stays as the registry or an earlier run wrote it: for an entity that series of other
# sources made, the registry's sync owns the name.
_UPDATE = """
UPDATE entity e
   SET geom = CASE WHEN u.outline THEN u.geom ELSE e.geom END,
       geom_quality = CASE WHEN u.outline THEN 'exact' ELSE e.geom_quality END,
       attrs = e.attrs || jsonb_build_object('register', u.register)
  FROM _unit u
 WHERE e.entity_id = u.entity_id AND NOT coalesce((e.attrs->>'locked')::boolean, false)
   AND (e.attrs->'register' IS DISTINCT FROM u.register
        OR (u.outline AND (e.geom IS NULL OR e.geom_quality <> 'exact' OR NOT ST_Equals(e.geom, u.geom))))
"""
_XREF = """
INSERT INTO entity_xref (entity_id, scheme, code)
SELECT u.entity_id, c.scheme, c.code FROM _unit_code c JOIN _unit u USING (eid)
ON CONFLICT (scheme, code) DO UPDATE SET entity_id = EXCLUDED.entity_id
 WHERE entity_xref.entity_id <> EXCLUDED.entity_id
"""
_PARENTS = """
UPDATE entity e SET parent_id = p.parent_id
  FROM (
    SELECT u.entity_id, m.entity_id AS parent_id
      FROM _unit u JOIN _unit m ON m.eid = u.parent_eid WHERE u.layer = 'settlements'
    UNION ALL
    SELECT u.entity_id, (SELECT r.entity_id FROM _unit r
                          WHERE r.layer = 'statistical_regions' AND ST_Covers(r.geom, ST_PointOnSurface(u.geom))
                          ORDER BY r.eid LIMIT 1)
      FROM _unit u WHERE u.layer = 'municipalities'
       AND EXISTS (SELECT 1 FROM _unit r WHERE r.layer = 'statistical_regions')
    UNION ALL
    SELECT u.entity_id, (SELECT entity_id FROM entity_xref WHERE scheme = 'iso3166' AND code = 'SI')
      FROM _unit u WHERE u.layer = 'admin_units'
  ) p
 WHERE e.entity_id = p.entity_id AND p.parent_id IS NOT NULL AND e.parent_id IS DISTINCT FROM p.parent_id
"""
_MISSING = """
SELECT count(*) FROM entity e
 WHERE e.attrs->'register'->>'source' = %s AND e.type = ANY(%s)
   AND NOT EXISTS (SELECT 1 FROM _unit u WHERE u.entity_id = e.entity_id)
"""


def _resolve(conn: Conn, units: list[dict[str, Any]]) -> dict[str, int]:
    """{eid: entity_id} of the units that are an entity already."""
    by_code: dict[tuple[str, str], int] = {}
    for scheme, code, eid in conn.execute("SELECT scheme, code, entity_id FROM entity_xref"):
        by_code[(scheme, code)] = eid
    regions = {
        textutil.slug(name): eid
        for eid, name in conn.execute("SELECT entity_id, name FROM entity WHERE type = 'statistical_region'")
    }
    found: dict[str, int] = {}
    taken: set[int] = set()
    for u in units:
        spec = LAYERS[u["layer"]]
        ids = [by_code.get(("gurs_eid", u["eid"]))]
        if spec.known_as:
            ids.append(by_code.get((spec.known_as, u["slug"])))
        if u["layer"] == "statistical_regions":
            ids.append(regions.get(u["slug"]))
        eid = next((i for i in ids if i is not None and i not in taken), None)
        if eid is not None:
            found[u["eid"]] = eid
            taken.add(eid)
    return found


def load(conn: Conn, units: list[dict[str, Any]]) -> dict[str, int]:
    """Write the units. The caller's transaction decides when it is final. Returns counts."""
    if not units:
        return {"units": 0, "created": 0, "updated": 0, "xrefs": 0, "parents": 0, "missing": 0}
    found = _resolve(conn, units)
    conn.execute(_STAGE)
    db.copy_rows(
        conn,
        "_unit",
        ["layer", "eid", "type", "name", "parent_eid", "register", "outline", "gj", "entity_id"],
        (
            (
                u["layer"],
                u["eid"],
                LAYERS[u["layer"]].type,
                u["name"],
                u["parent_eid"],
                Jsonb(u["register"]),
                LAYERS[u["layer"]].outline,
                u["geojson"],
                found.get(u["eid"]),
            )
            for u in units
        ),
    )
    db.copy_rows(
        conn, "_unit_code", ["eid", "scheme", "code"], ((u["eid"], s, c) for u in units for s, c in u["codes"])
    )
    conn.execute(_GEOM)
    empty = conn.execute("SELECT count(*) FROM _unit WHERE geom IS NULL OR ST_IsEmpty(geom)").fetchone()
    if empty and empty[0]:
        raise ValueError(f"{empty[0]} unit(s) without a usable outline")
    created = conn.execute(_CREATE).rowcount
    updated = conn.execute(_UPDATE).rowcount  # an entity made just now is equal already: not counted
    xrefs = conn.execute(_XREF).rowcount
    parents = conn.execute(_PARENTS).rowcount
    types = sorted({LAYERS[u["layer"]].type for u in units})
    row = conn.execute(_MISSING, [SOURCE, types]).fetchone()
    missing = int(row[0]) if row else 0
    if missing:
        log.warning("[units] %d entities of the register are not in this download; they are left as they are", missing)
    conn.execute("DROP TABLE _unit, _unit_code")
    return {"units": len(units), "created": created, "updated": updated, "xrefs": xrefs, "parents": parents, "missing": missing}  # fmt: skip


def run(conn: Conn, data_dir: Path, layers: list[str] | None = None) -> dict[str, int]:
    """Read the layers that are on disk and write them in one go (parents need them together)."""
    units: list[dict[str, Any]] = []
    for layer in layers or list(LAYERS):
        if layer not in LAYERS:
            raise ValueError(f"unknown layer {layer!r} (known: {', '.join(LAYERS)})")
        p = path_of(data_dir, layer)
        if not p.exists():
            log.warning("[units] %s is not on disk: run `python -m soca_fm.ingest gurs_rpe` first", p.name)
            continue
        units += read(p, layer)
    return load(conn, units)


_CHECK = """
SELECT (SELECT count(*) FROM entity WHERE type = 'municipality'),
       (SELECT count(*) FROM entity e WHERE type = 'municipality' AND geom IS NOT NULL
           AND EXISTS (SELECT 1 FROM entity_xref x WHERE x.entity_id = e.entity_id AND x.scheme = 'gurs_obcina')),
       (SELECT ST_Area(ST_Union(geom)::geography) / 1e6 FROM entity WHERE type = 'municipality'),
       (SELECT sum(ST_Area(geom::geography)) / 1e6 FROM entity WHERE type = 'municipality'),
       (SELECT count(*) FROM entity WHERE type = 'settlement'),
       (SELECT count(*) FROM entity WHERE type = 'settlement' AND parent_id IS NULL),
       (SELECT count(*) FROM entity WHERE type = 'admin_unit' AND geom IS NOT NULL)
"""


def check(conn: Conn) -> dict[str, Any]:
    """The numbers of the plan's acceptance check, from the database."""
    r = conn.execute(_CHECK).fetchone()
    assert r is not None
    return {
        "municipalities": r[0],
        "with_outline_and_code": r[1],
        "union_km2": round(r[2], 2) if r[2] is not None else None,
        "sum_km2": round(r[3], 2) if r[3] is not None else None,
        "settlements": r[4],
        "settlements_without_municipality": r[5],
        "admin_units_with_outline": r[6],
    }
