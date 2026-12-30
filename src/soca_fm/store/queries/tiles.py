"""Vector tiles (Mapbox Vector Tile, plan 12 step 7) of the networks, the entities, the flood zones
and the events: one layer per request, in the tile grid of web maps (EPSG:3857, z/x/y).

layer      from          what, by zoom
roads      road_edge     public roads: under z 8 motorways, expressways and main roads (class 1-4),
                         under z 10 also regional roads (to 7), from z 10 every public road, from
                         z 13 forest roads and paths too
rivers     river_edge    watercourses: under z 9 those over 10 m wide, under z 11 over 2 m, then all
entities   entity        the given types, areas too, at every zoom; without types all that are not areas,
                         under z 10 only the critical ones. Only what the caller may see. Of the road
                         sections (a hundred and fifty thousand) under z 8 motorways, expressways and
                         main roads, under z 11 also regional roads, then all
floods     hazard_zone   the zones of one flood scenario (default Q100), from z 10
events     event         events that began in the last days (default 7, at most 31), with type,
                         severity and start; only what the caller may see, as ``GET /events``

Lines and areas are simplified by about a pixel of their zoom (``ST_SimplifyPreserveTopology``)
before they are clipped to the tile (``ST_AsMVTGeom``, extent 4096, buffer 160). Things are looked for
in the tile widened by that buffer, so that a point near the edge of the next tile is in this one too:
its symbol reaches over the edge and would otherwise be cut off there.

With ``municipalities`` a tile holds only what lies in them: a line or an area that crosses the border is cut there.
"""

from __future__ import annotations

import math
from typing import Any

import psycopg

from soca_fm.store.existing import existing

from . import plants
from .access import Access
from .registry import places_in_towns

EXTENT = 4096
BUFFER = 160  # units of the tile's grid: 20 px of the web's 512 px tiles, more than half the largest symbol
SPECK = 24  # units of the tile's grid
# areas of water that are shown by a pictogram from afar, where the area would be a speck of colour:
# below this many units of the grid (16 px of the web's tiles) across, a reservoir is a point
BLOBS = ("reservoir", "water_body")
BLOB = 128
MAX_ZOOM = 16
LAYERS = ("roads", "rivers", "entities", "floods", "events")
SHAPE = {"roads": "r.geom", "rivers": "r.geom", "entities": "e.geom", "floods": "h.geom", "events": "e.geom"}
FLOOD_SCENARIOS = ("Q10", "Q100", "Q500", "valid")
FLOODS_FROM = 10
# entity types that are areas or are drawn from their own tables: in the entity layer only when asked for by name
AREAS = (
    "country",
    "statistical_region",
    "admin_unit",
    "municipality",
    "settlement",
    "watercourse",
    "catchment",
    "road_segment",
)
MEDIA_TYPE = "application/vnd.mapbox-vector-tile"
_EARTH = 2 * math.pi * 6378137


def pixel_m(z: int) -> float:
    """The size of one unit of a tile's grid at zoom z, in metres of EPSG:3857."""
    return float(_EARTH / (2**z * EXTENT))


def valid(z: int, x: int, y: int) -> bool:
    return 0 <= z <= MAX_ZOOM and 0 <= x < 2**z and 0 <= y < 2**z


def _road_classes(z: int) -> int:
    return 4 if z < 8 else 7 if z < 10 else 13 if z < 13 else 99


def _section_classes(z: int) -> int:
    """The classes of ``registry.sections`` that are drawn at a zoom."""
    return 2 if z < 8 else 3 if z < 11 else 4


def _min_width(z: int) -> int:
    return 5 if z < 9 else 3 if z < 11 else 0


_TILE = """
WITH b AS (SELECT ST_TileEnvelope(%(z)s, %(x)s, %(y)s) AS env,
                  ST_Transform(ST_Expand(ST_TileEnvelope(%(z)s, %(x)s, %(y)s), %(margin)s), 4326) AS env4326),
f AS (
  SELECT ST_AsMVTGeom({geom}, b.env, {extent}, {buffer}) AS geom, {props}
    FROM {source}, b
   WHERE {where}
)
SELECT ST_AsMVT(f.*, %(layer)s, {extent}, 'geom') FROM f WHERE f.geom IS NOT NULL
"""


# the municipalities %(towns)s as one area, and the part of it in the tile: a border has thousands of points, the part
# only a few, and every line is compared with it. Without rows, or empty, nothing is drawn
_TOWN = """,
w AS MATERIALIZED (
  SELECT ST_Union(o.geom) AS whole FROM entity o WHERE o.entity_id = ANY(%(towns)s) AND o.type = 'municipality' AND {seen}
),
n AS MATERIALIZED (SELECT ST_Intersection(w.whole, b.env4326) AS near FROM w, b),
f AS ("""


def _cut(column: str, small: str | None) -> str:
    """The part of a geometry in the municipalities, of its own dimension: a line that only touches the border is gone.
    What is ``small`` enough for a point is cut by the whole area, so that its point is the same in every tile."""
    valid = f"CASE WHEN ST_IsValid({column}) THEN {column} ELSE ST_MakeValid({column}) END"
    by = f"CASE WHEN {small} THEN w.whole ELSE n.near END" if small else "n.near"
    return (
        f"CASE WHEN ST_CoveredBy({column}, n.near) THEN {column} "
        f"ELSE ST_CollectionExtract(ST_Intersection({valid}, {by}), ST_Dimension({column}) + 1) END"
    )


def _simplified(column: str) -> str:
    return f"ST_SimplifyPreserveTopology(ST_Transform({column}, 3857), %(tol)s)"


def query(
    layer: str,
    access: Access,
    z: int,
    types: list[str] | None = None,
    scenario: str = "Q100",
    days: int = 7,
    municipalities: list[int] | None = None,
) -> tuple[str | None, dict[str, Any]]:
    """The SQL of one layer's tile and its parameters (without z/x/y); None when the layer has
    nothing at this zoom. ``municipalities``: only what lies in one of them, without the water supply for all but
    admins, as in the lists (``registry.places_in_towns``)."""
    params: dict[str, Any] = {"layer": layer, "tol": pixel_m(z), "margin": BUFFER * pixel_m(z)}
    point: str | None = None  # when a thing is drawn as a point
    if layer == "roads":
        params["classes"] = _road_classes(z)
        source, props = "road_edge r", "r.class, r.name, r.section"
        where = "r.geom && b.env4326 AND r.class <= %(classes)s" + ("" if z >= 13 else " AND r.public_road")
    elif layer == "rivers":
        params["width"] = _min_width(z)
        source, props = "river_edge r", "r.name, r.width_class, r.permanent"
        where = "r.geom && b.env4326 AND NOT r.virtual" + (
            " AND coalesce(r.width_class, 0) >= %(width)s" if params["width"] else ""
        )
    elif layer == "entities":
        source = "entity e JOIN entity_type t ON t.code = e.type"
        props = "e.entity_id AS id, e.type, e.name, e.geom_quality AS quality"
        # a lake that comes and goes: its shape is only the largest extent
        props += ", CASE WHEN e.attrs @> '{\"water_today\": true}' THEN true END AS changes"
        # what makes the electricity in a power plant, and how much of it at most
        props += f", {plants.kind()} AS plant, {plants.power()} AS mw"
        where = f"e.geom && b.env4326 AND {existing('e')} AND {access.clause('e.access_class', place='e.entity_id')}"
        if types:  # asked for by name: also areas, also from afar
            where += " AND e.type = ANY(%(types)s)"
            params["types"] = types
            if "road_segment" in types and _section_classes(z) < 4:
                where += (
                    " AND (e.type <> 'road_segment'"
                    " OR coalesce((e.attrs->'register'->>'class')::int, 1) <= %(sections)s)"
                )
                params["sections"] = _section_classes(z)
        else:
            where += " AND e.type <> ALL(%(areas)s)" + (" AND t.critical" if z < 10 else "")
            params["areas"] = list(AREAS)
        # what is smaller than about three pixels of the screen (a bridge, a hamlet) is drawn as a point:
        # as a line or an area it would vanish in the grid of the tile. A piece of a river or a pipeline is not:
        # it belongs to a longer line
        # (a reservoir or a lake from further: ``BLOBS``)
        params["speck"] = SPECK * pixel_m(z) / 111320
        params["blob"] = BLOB * pixel_m(z) / 111320
        params["blobs"] = list(BLOBS)
        small = "(CASE WHEN e.type = ANY(%(blobs)s) THEN %(blob)s ELSE %(speck)s END)"
        point = f"(t.geom_kind <> 'line' OR e.type = 'tunnel') AND ST_XMax(e.geom) - ST_XMin(e.geom) < {small} AND ST_YMax(e.geom) - ST_YMin(e.geom) < {small}"
    elif layer == "floods":
        if z < FLOODS_FROM:
            return None, params
        params["scenario"] = scenario
        source, props = "hazard_zone h", "h.scenario, h.zone_id AS zone"
        where = "h.geom && b.env4326 AND h.hazard = 'flood' AND h.scenario = %(scenario)s"
    elif layer == "events":
        params["days"] = days
        source = "event e"
        props = "e.event_id AS id, e.type, e.severity, extract(epoch FROM e.t_start)::bigint AS t_start"
        where = (f"e.geom && b.env4326 AND e.t_start >= now() - make_interval(days => %(days)s) "
                 f"AND {access.clause('e.access_class', 'e.source_id', event='e')}")  # fmt: skip
    else:
        raise ValueError(f"not a layer: {layer!r}")
    template, column = _TILE, SHAPE[layer]
    if municipalities is not None:
        params["towns"] = municipalities
        template = _TILE.replace(",\nf AS (", _TOWN.format(seen=access.clause("o.access_class", place="o.entity_id")))
        # OFFSET 0: made once for a row, not each time it is named
        source += f" CROSS JOIN w CROSS JOIN n CROSS JOIN LATERAL (SELECT {_cut(column, point)} AS geom OFFSET 0) c"
        where += f" AND ST_Intersects({column}, n.near)"
        if layer == "entities":
            where += f" AND {places_in_towns('e', access)}"
        column = "c.geom"
    geom = f"ST_Transform({column}, 3857)" if layer == "events" else _simplified(column)
    if point:
        geom = f"CASE WHEN {point} THEN ST_Transform(ST_PointOnSurface({column}), 3857) ELSE {geom} END"
    sql = template.format(geom=geom, extent=EXTENT, buffer=BUFFER, props=props, source=source, where=where)
    return sql, params


def tile(conn: psycopg.Connection[Any], access: Access, layer: str, z: int, x: int, y: int, **kw: Any) -> bytes:
    """One layer's tile as MVT bytes; empty bytes for a tile with nothing in it."""
    if not valid(z, x, y):
        raise ValueError(f"no tile {z}/{x}/{y}")
    sql, params = query(layer, access, z, **kw)
    if sql is None:
        return b""
    row = conn.execute(sql, {**params, "z": z, "x": x, "y": y}).fetchone()
    return bytes(row[0]) if row and row[0] else b""


def covering(z: int, west: float, south: float, east: float, north: float) -> list[tuple[int, int]]:
    """(x, y) of the tiles of zoom z that cover a box in degrees."""

    def xy(lon: float, lat: float) -> tuple[int, int]:
        n = 2**z
        r = math.radians(lat)
        return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(r)) / math.pi) / 2 * n)

    x0, y0 = xy(west, north)
    x1, y1 = xy(east, south)
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
