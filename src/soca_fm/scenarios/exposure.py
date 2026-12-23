"""Type 1: what lies inside a footprint (docs/SCENARIOS.md §6).

The footprint is a zone of the flood map, a shape drawn by the user, or the surroundings of an entity.
Buildings, residents and entities are counted as ``infra/exposure.py`` counts them in advance for the
zones, so that both give the same numbers (a test compares them):

- a **building** counts where its point lies inside, once, with its whole floor area;
- **residents** are the estimate of ``infra/buildings.py``. Those of 65 and over are the building's
  residents times the share of that age in its census cell, where the census publishes it;
- an **entity** counts once where it touches the shape, in the municipalities its part inside touches.
  Every class of entity is counted: scenarios are ``internal``, and hospitals are ``restricted``. (The
  counts in advance are for everybody and leave those out.) One whose position is not exact and lies up
  to 100 m outside is listed with value 0;
- of a public **road** the length inside, by class.

Results are per municipality; ``area`` keeps to some of them. Pieces of a zone may lie on each other,
so nothing is summed over pieces.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

import psycopg
from pydantic import BaseModel, ConfigDict, Field, model_validator

from soca_fm.store.existing import existing

from .base import FEW, BadSpec, Conn, Outcome, Row, common_limits, limit

MAX_KM2 = 2000.0
MAX_POINTS = 5000
NEAR_M = 100.0  # how far outside an entity without an exact position is still listed
ID_MAX = 2**53 - 1  # the largest whole number a browser holds exactly

Lon = Annotated[float, Field(ge=13.0, le=17.0)]
Lat = Annotated[float, Field(ge=45.0, le=47.5)]
Ring = Annotated[list[tuple[Lon, Lat]], Field(min_length=4, max_length=MAX_POINTS)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ShapePolygon(_Model):
    """A GeoJSON polygon in WGS 84: the outer ring, then its holes; each ring ends where it began."""

    type: Literal["Polygon"]
    coordinates: list[Ring] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _closed(self) -> ShapePolygon:
        if any(ring[0] != ring[-1] for ring in self.coordinates):
            raise ValueError("a ring ends at the point where it began")
        if sum(len(ring) for ring in self.coordinates) > MAX_POINTS:
            raise ValueError(f"a polygon has at most {MAX_POINTS} points")
        return self


class ZoneFootprint(_Model):
    """The area of the official flood map for a return period."""

    kind: Literal["zone"]
    hazard: Literal["flood"] = "flood"
    scenario: Literal["Q10", "Q100", "Q500"] = Field(description="The return period: 10, 100 or 500 years.")


class PolygonFootprint(_Model):
    """A shape drawn by the user, at most 2000 km2."""

    kind: Literal["polygon"]
    polygon: ShapePolygon


class BufferFootprint(_Model):
    """Everything within a distance of an entity, at most 2000 km2."""

    kind: Literal["buffer"]
    entity_id: int = Field(ge=1, le=ID_MAX)
    metres: float = Field(ge=10, le=25_000)


class ExposureSpec(_Model):
    """The assumptions of the type `exposure`: what lies inside a footprint."""

    footprint: Annotated[ZoneFootprint | PolygonFootprint | BufferFootprint, Field(discriminator="kind")]
    area: list[Annotated[int, Field(ge=1, le=ID_MAX)]] | None = Field(
        None, min_length=1, max_length=300, description="Entity ids of municipalities; none: the whole country."
    )
    asset_types: list[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]] | None = Field(
        None, min_length=1, max_length=50, description="Types of entity to list; none: every critical type."
    )

    @property
    def drawn(self) -> bool:
        return self.footprint.kind != "zone"


# ------------------------------------------------------------------ SQL
_MUNICIPALITIES = """
CREATE TEMP TABLE _muni ON COMMIT DROP AS
SELECT entity_id AS municipality_id, geom FROM entity
 WHERE type = 'municipality' AND geom IS NOT NULL
   AND (%(area)s::bigint[] IS NULL OR entity_id = ANY(%(area)s))
"""
_MUNI_PIECES = """
CREATE TEMP TABLE _muni_piece ON COMMIT DROP AS
SELECT municipality_id, ST_Subdivide(geom, 256) AS geom FROM _muni;
CREATE INDEX ON _muni_piece USING gist (geom);
CREATE INDEX ON _muni USING gist (geom);
ANALYZE _muni; ANALYZE _muni_piece
"""
# with a list of municipalities only the pieces that touch them are needed
_SHAPE = {
    "zone": """CREATE TEMP TABLE _shape ON COMMIT DROP AS
               SELECT h.geom::geometry AS geom FROM hazard_zone h
                WHERE h.hazard = %(hazard)s AND h.scenario = %(scenario)s
                  AND (%(area)s::bigint[] IS NULL OR EXISTS (
                       SELECT 1 FROM entity m WHERE m.entity_id = ANY(%(area)s) AND ST_Intersects(m.geom, h.geom)))""",
    "polygon": """CREATE TEMP TABLE _shape ON COMMIT DROP AS SELECT ST_Subdivide(g, 256) AS geom FROM (
               SELECT ST_CollectionExtract(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%(polygon)s), 4326)), 3) AS g) q
               WHERE NOT ST_IsEmpty(g)""",
    "buffer": """CREATE TEMP TABLE _shape ON COMMIT DROP AS SELECT ST_Subdivide(g, 256) AS geom FROM (
               SELECT ST_Transform(ST_Buffer(ST_Transform(geom, 3794), %(metres)s, 16), 4326) AS g
                 FROM entity WHERE entity_id = %(entity_id)s AND geom IS NOT NULL) q""",
}
_SHAPE_READY = "CREATE INDEX ON _shape USING gist (geom); ANALYZE _shape"
_LOADED = "SELECT 1 FROM hazard_zone WHERE hazard = %(hazard)s AND scenario = %(scenario)s LIMIT 1"

_BUILDINGS = """
CREATE TEMP TABLE _hit ON COMMIT DROP AS
SELECT b.building_id, b.municipality_id, b.use, b.people, coalesce(b.area_m2, 0) AS area_m2, b.geom
  FROM building b
 WHERE b.building_id IN (SELECT c.building_id FROM _shape s JOIN building c ON ST_Intersects(s.geom, c.geom))
"""
_BY_USE = """
SELECT h.municipality_id, h.use, count(*), sum(h.area_m2::float8)
  FROM _hit h JOIN _muni m USING (municipality_id) GROUP BY 1, 2 ORDER BY 1, 2
"""
# the age of a building's residents: that of its census cell; no share where the census withholds it
_PEOPLE = """
SELECT h.municipality_id, sum(h.people::float8), sum(h.people::float8 * c.share),
       coalesce(sum(h.people::float8) FILTER (WHERE c.share IS NULL), 0)
  FROM _hit h JOIN _muni m USING (municipality_id)
  LEFT JOIN LATERAL (SELECT p.age_65_plus::float8 / nullif(p.total, 0) AS share FROM pop_grid p
                      WHERE p.year = %(year)s AND ST_Intersects(p.geom, h.geom)
                      ORDER BY p.cell_id LIMIT 1) c ON true
 WHERE h.people > 0 GROUP BY 1 ORDER BY 1
"""
_NO_MUNICIPALITY = "SELECT count(*) FROM _hit WHERE municipality_id IS NULL"
_ASSETS = f"""
WITH kind AS (SELECT code FROM entity_type
               WHERE CASE WHEN %(types)s::text[] IS NULL THEN critical ELSE code = ANY(%(types)s) END),
-- first the facilities asked for, then the shape: from the shape's thousands of pieces the database would
-- compare each with every entity of any type (minutes instead of half a second)
asked AS MATERIALIZED (
  SELECT e.entity_id, e.geom, e.geom_quality FROM entity e JOIN kind k ON k.code = e.type
   WHERE {existing("e")} AND e.geom IS NOT NULL  -- with municipalities chosen, only what touches them can be in the answer
     AND (%(area)s::bigint[] IS NULL OR EXISTS (SELECT 1 FROM _muni m WHERE ST_Intersects(m.geom, e.geom)))),
cut AS MATERIALIZED (SELECT entity_id, ST_Subdivide(geom, 64) AS geom FROM asked),  -- long lines in short pieces
near AS (
  SELECT q.entity_id, bool_or(q.inside) AS inside, ST_Union(q.geom) FILTER (WHERE q.inside) AS shape FROM (
    SELECT DISTINCT c.entity_id, true AS inside, s.geom FROM cut c JOIN _shape s ON ST_Intersects(c.geom, s.geom)
     UNION ALL
    SELECT a.entity_id, false, NULL FROM asked a
     WHERE a.geom_quality <> 'exact'
       AND EXISTS (SELECT 1 FROM _shape s
                    WHERE s.geom && ST_Expand(a.geom, 0.002)
                      AND ST_DWithin(a.geom::geography, s.geom::geography, %(near)s))) q
   GROUP BY 1),
placed AS (  -- the part inside; of a point, and of what is only near, the thing itself
  SELECT n.entity_id, n.inside, CASE WHEN n.inside AND GeometryType(e.geom) <> 'POINT'
                                     THEN ST_Intersection(e.geom, n.shape) ELSE e.geom END AS part
    FROM near n JOIN entity e USING (entity_id))
SELECT e.entity_id, e.type, e.name, e.geom_quality, n.inside, array_agg(m.municipality_id ORDER BY m.municipality_id),
       ST_AsBinary(e.geom)
  FROM placed n JOIN entity e USING (entity_id) JOIN _muni m ON ST_Intersects(m.geom, n.part)
 GROUP BY e.entity_id, n.inside ORDER BY e.type, e.entity_id
"""
_UNPLACED = f"""
SELECT e.type, count(*) FROM entity e JOIN entity_type t ON t.code = e.type
 WHERE {existing("e")} AND e.geom IS NULL
   AND CASE WHEN %(types)s::text[] IS NULL THEN t.critical ELSE e.type = ANY(%(types)s) END
   AND (%(area)s::bigint[] IS NULL OR e.parent_id IS NULL OR e.parent_id = ANY(%(area)s))
 GROUP BY 1 ORDER BY 1
"""
# also where none lies inside: one that OpenStreetMap lacks is missing from the count
_FROM_OSM = f"""
SELECT EXISTS (SELECT 1 FROM entity e JOIN entity_type t ON t.code = e.type
                WHERE {existing("e")} AND e.attrs->>'origin' LIKE 'osm:%%'
                  AND CASE WHEN %(types)s::text[] IS NULL THEN t.critical ELSE e.type = ANY(%(types)s) END)
"""
_ROADS = """
WITH touched AS (
  SELECT r.edge_id, r.class, ST_Intersection(r.geom, ST_Union(s.geom)) AS geom
    FROM _shape s JOIN road_edge r ON r.public_road AND ST_Intersects(r.geom, s.geom) GROUP BY r.edge_id),
part AS (
  SELECT p.municipality_id, t.class, ST_Length(ST_Intersection(t.geom, p.geom)::geography) AS m
    FROM touched t JOIN _muni_piece p ON ST_Intersects(t.geom, p.geom))
SELECT municipality_id, class, sum(m) / 1000 FROM part WHERE m > 0 GROUP BY 1, 2 ORDER BY 1, 2
"""
_OUTLINE = """
SELECT ST_AsBinary(g), ST_Area(g::geography) / 1e6 FROM (SELECT ST_Multi(ST_Union(geom)) AS g FROM _shape) q
 WHERE g IS NOT NULL
"""
_NOT_MAPPED = """
SELECT coalesce(sum(n_all - n), 0)::bigint, coalesce(sum(people_all - people), 0)::float8 FROM exposure_static
 WHERE hazard = %(hazard)s AND scenario = 'valid' AND subject = 'building'
   AND (%(area)s::bigint[] IS NULL OR municipality_id = ANY(%(area)s))
"""
# whose data the numbers are made of, to credit them: zones, buildings, residents, roads, facilities, municipalities
_SOURCES = ("gurs_kn", "census_grid", "gurs_kgi", "zzzs_rizddz", "gurs_rpe", "osm")
# the files behind the tables (register_import): zones, buildings, residents, roads and structures, facilities
_REGISTERS = """
SELECT register, file, rows FROM register_import
 WHERE split_part(register, ':', 1) IN ('drsv_hidro', 'gurs_kn', 'census_grid', 'gurs_kgi', 'zzzs_rizddz', 'osm') ORDER BY register
"""


def _params(spec: ExposureSpec) -> dict[str, Any]:
    f = spec.footprint
    p: dict[str, Any] = {"area": spec.area, "types": spec.asset_types, "near": NEAR_M}
    if isinstance(f, ZoneFootprint):
        p |= {"hazard": f.hazard, "scenario": f.scenario}
    elif isinstance(f, PolygonFootprint):
        p["polygon"] = f.polygon.model_dump_json()
    else:
        p |= {"entity_id": f.entity_id, "metres": f.metres}
    return p


def _outline(conn: Conn, spec: ExposureSpec, params: dict[str, Any]) -> tuple[bytes, float] | None:
    """Make ``_shape``. The outline and its km2 when it was drawn; ``BadSpec`` when nothing comes of it."""
    if not spec.drawn:
        if conn.execute(_LOADED, params).fetchone() is None:
            raise BadSpec("The flood map for this return period is not loaded.")
        conn.execute(_SHAPE["zone"], params)
        conn.execute(_SHAPE_READY)
        return None
    conn.execute(_SHAPE[spec.footprint.kind], params)
    found = conn.execute(_OUTLINE).fetchone()
    if found is None:
        buffer = spec.footprint.kind == "buffer"
        raise BadSpec("The entity is not known or has no place." if buffer else "The shape is empty.")
    if found[1] > MAX_KM2:
        raise BadSpec(f"The shape covers {found[1]:.0f} km2; at most {MAX_KM2:.0f} km2 can be computed.")
    conn.execute(_SHAPE_READY)
    return bytes(found[0]), float(found[1])


class Exposure:
    code = "exposure"
    version = "1"
    claim = "count"
    experimental = True
    name_en = "What lies inside a flood area or a drawn outline"
    name_sl = "Kaj leži na poplavnem območju ali znotraj narisanega obrisa"
    spec_model: type[BaseModel] = ExposureSpec

    def check(self, conn: Conn, spec: ExposureSpec) -> None:
        if spec.area is not None:
            found = conn.execute(
                "SELECT count(*) FROM entity WHERE type = 'municipality' AND entity_id = ANY(%s)",
                [spec.area],
            ).fetchone()
            if found is None or found[0] != len(set(spec.area)):
                raise BadSpec("area: not every id is a municipality.")
        if spec.asset_types is not None:
            known = {r[0] for r in conn.execute("SELECT code FROM entity_type").fetchall()}
            if unknown := sorted(set(spec.asset_types) - known):
                raise BadSpec(f"asset_types: not a type of entity: {', '.join(unknown)}.")
        if spec.drawn:
            try:
                with conn.transaction(force_rollback=True):  # the shape is only tried
                    _outline(conn, spec, _params(spec))
            except psycopg.InternalError:  # PostGIS could not make a shape of it
                raise BadSpec("The shape cannot be used.") from None

    def run(self, conn: Conn, spec: ExposureSpec, base_time: dt.datetime) -> Outcome:
        params = _params(spec)
        conn.execute(_MUNICIPALITIES, params)
        conn.execute(_MUNI_PIECES)
        outline = _outline(conn, spec, params)
        year = (conn.execute("SELECT max(year) FROM pop_grid").fetchone() or [None])[0]
        rows: list[Row] = []
        excluded: list[dict[str, Any]] = []

        conn.execute(_BUILDINGS)
        for municipality, use, n, area in conn.execute(_BY_USE).fetchall():
            rows.append(Row("buildings_in_area", n, municipality, {"use": use}))
            rows.append(Row("building_area_m2", round(area, 1), municipality, {"use": use}))
        no_age = 0.0
        for municipality, people, old, unknown in conn.execute(_PEOPLE, {"year": year}).fetchall():
            rows.append(Row("people_in_area", round(people, 2), municipality))
            rows.append(Row("people_65_plus_in_area", round(old or 0.0, 2), municipality))
            no_age += unknown
        lost = conn.execute(_NO_MUNICIPALITY).fetchone()
        if spec.area is None and lost and lost[0]:
            excluded.append({"code": "building_without_municipality", "n": lost[0]})

        for entity_id, type_, name, quality, inside, municipalities, wkb in conn.execute(_ASSETS, params).fetchall():
            attrs = {"type": type_, "name": name, "municipalities": municipalities, "position": quality}
            rows.append(Row("assets_in_area", int(inside), entity_id, {**attrs, "inside": inside}, bytes(wkb)))
        for type_, n in conn.execute(_UNPLACED, params).fetchall():
            excluded.append({"code": "asset_without_position", "type": type_, "n": n})

        for municipality, class_, km in conn.execute(_ROADS).fetchall():
            rows.append(Row("road_km_in_area", round(km, 4), municipality, {"class": class_}))
        if outline is not None:
            rows.append(Row("footprint_km2", round(outline[1], 4), wkb=outline[0]))

        registers = [dict(zip(("register", "file", "rows"), r, strict=True)) for r in conn.execute(_REGISTERS)]
        limits = [
            *common_limits(base_time, dt.datetime.now(dt.UTC), excluded),
            *self._limits(conn, spec, params, year, no_age),
        ]
        tiles = ["people_in_area", "people_65_plus_in_area", "buildings_in_area", "assets_in_area", "road_km_in_area"]
        if outline is not None:
            tiles.append("footprint_km2")
        sources = [*_SOURCES, *([] if spec.drawn else ["drsv_hidro"])]
        inputs = {"sources": sources, "registers": registers, "population_year": year}
        return Outcome(rows, limits, inputs, excluded, tuple(tiles))

    def _limits(
        self, conn: Conn, spec: ExposureSpec, params: dict[str, Any], year: int | None, no_age: float
    ) -> list[dict[str, str]]:
        out = [
            limit(
                "L-EXP-STATIC",
                "The result says what lies inside the outline. It does not say how deep, how fast or for how long, "
                "nor which of these things would be damaged.",
                "Rezultat pove, kaj leži znotraj obrisa. Ne pove globine, hitrosti ali trajanja, niti kaj od tega bi "
                "bilo poškodovano.",
            )
        ]
        if (conn.execute(_FROM_OSM, params).fetchone() or (False,))[0]:
            out.append(
                limit(
                    "L-OSM",
                    "Some facilities come from OpenStreetMap and may be missing, out of date or slightly misplaced.",
                    "Del objektov je iz OpenStreetMap; lahko manjkajo, so zastareli ali nekoliko zamaknjeni.",
                )
            )
        if isinstance(spec.footprint, ZoneFootprint):
            years = spec.footprint.scenario[1:]
            out.append(
                limit(
                    "L-EXP-MAP",
                    f"The outline is the official flood hazard map of DRSV for a return period of {years} years. A real "
                    "event does not follow it exactly.",
                    f"Obris je uradna karta poplavne nevarnosti DRSV za povratno dobo {years} let. Dejanski dogodek mu "
                    "ne sledi natančno.",
                )
            )
            n, people = conn.execute(_NOT_MAPPED, params).fetchone() or (0, 0.0)
            how_many = (f" In the chosen area these are {n} buildings with about {people:.0f} residents.",
                        f" Na izbranem območju je takih stavb {n}, v njih pa približno {people:.0f} prebivalcev.")  # fmt: skip
            out.append(
                limit(
                    "L-EXP-UNMAPPED",
                    "The flood map does not cover the whole country. Where it was not made it says nothing, and few "
                    "results there are no all-clear." + (how_many[0] if n else ""),
                    "Karta poplavne nevarnosti ne pokriva vse države. Kjer ni izdelana, ne pove ničesar; malo zadetkov "
                    "tam ne pomeni varnosti." + (how_many[1] if n else ""),
                )
            )
        else:
            out.append(
                limit(
                    "L-EXP-DRAWN",
                    "The outline was drawn by the user; it is not a hazard map.",
                    "Obris je narisal uporabnik; ni karta nevarnosti.",
                )
            )
        out.append(
            limit(
                "L-POP-ESTIMATE",
                f"Residents are an estimate: those of the {year} census, counted per square kilometre, spread over the "
                "residential area of the buildings there. They are people registered as living there, not those present: "
                "workplaces, schools, tourists and the time of day are not taken into account.",
                f"Število prebivalcev je ocena: prebivalci po popisu {year}, šteti na kvadratni kilometer, so "
                "porazdeljeni po stanovanjski površini tamkajšnjih stavb. Šteti so po prijavljenem prebivališču, ne po "
                "dejanski prisotnosti: delovna mesta, šole, turisti in ura dneva niso upoštevani.",
            )
        )
        if no_age > 0:
            some = "" if spec.drawn and no_age < FEW else f" ({no_age:.0f})"
            out.append(
                limit(
                    "L-POP-AGE",
                    f"For some of these residents{some} the census does not publish the age; they are missing from the "
                    "number of people aged 65 and over.",
                    f"Za nekatere od teh prebivalcev{some} popis ne objavlja starosti; v številu starih 65 let in več "
                    "manjkajo.",
                )
            )
        out.append(
            limit(
                "L-EXP-POINT",
                "A building counts when the point that marks it lies inside the outline, with its whole floor area. One "
                "whose edge alone is inside is missed.",
                "Stavba je šteta, če točka, ki jo označuje, leži znotraj obrisa, in sicer s celotno površino. Stavba, ki "
                "sega v obris samo z robom, ni zajeta.",
            )
        )
        out.append(
            limit(
                "L-EXP-ROADS",
                "Only categorised public roads are counted. A road on a bridge above the area counts as inside.",
                "Štete so samo kategorizirane javne ceste. Cesta na mostu nad območjem šteje, kot da je znotraj.",
            )
        )
        return out
