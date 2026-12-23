"""Which substation might feed what: assumed supply areas (docs/DEPENDENCY-MODEL.md §4.1).

Nobody publishes which substation feeds which village. The rule: a place belongs to the nearest
substation of its distribution company, by straight line. It is a guess and is kept as one:
every link written here has ``attrs.confidence = 'assumed'`` and class ``internal``.

1. **Territory.** A settlement belongs to the company that runs most of the poles, cabinets and
   transformer stations in it, by the GURS cadastre; one without any follows the nearest settlement.
2. **Suppliers** are the substations of 110 kV and more with an object run by a distribution company
   (``infra.utilities``), without switchyards of power plants (``NOT_SUPPLIER``).
3. **Contested** is what lies less than ``FACTOR`` times as far from another substation of the company as
   from the nearest: there the rule is close to a coin toss. The rest of an area is its **core**. For two
   stations that border is a circle (of Apollonius), so the core is an intersection of circles.
4. **People** are counted from the homes of ``building``: ``supply_cell`` holds the residents by the set
   of stations that might feed them, from which any set of failed stations gives a range.

Written: entities ``supply_area`` with ``supplies`` from the station; ``depends_on`` from every critical
asset (``ASSETS``) to its station; ``connects`` between lines that meet; the tables ``supply_area`` and
``supply_cell``. ``run`` rebuilds all of it; an area keeps its entity as long as its station does.
"""

from __future__ import annotations

import math
import re
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import psycopg

from soca_fm.store import db
from soca_fm.store.existing import existing

from . import utilities

Conn = psycopg.Connection[Any]
Stations = dict[str, dict[int, tuple[float, float]]]  # {company: {substation: its place in D96/TM}}
SCHEME = "supply_area_of"  # code: the entity_id of the substation
SOURCE = "assumed:nearest_substation"
JOINTS = "derived:gurs_kgi_line_joints"
FACTOR = 1.25
JOINT = 30  # metres between the end of a line and another line of the same voltage that count as joined
SRID = 3794
KINDS = ("Transformatorska postaja", "Steber ali drog", "Priključna omarica")
# run by the distribution company on paper, yet they feed no distribution network
NOT_SUPPLIER = re.compile(r"^HE 110|^TE-TOL|NEAKTIVEN|BERIČEVO", re.I)
ASSETS = (
    "hospital",
    "health_centre",
    "care_home",
    "wastewater_plant",
    "gas_point",
    "airport",
    "fire_station",
    "police_station",
)


def territories(conn: Conn, path: Path) -> int:
    """Temp table ``_territory (entity_id, company, geom)``: every settlement with its company."""
    conn.execute("CREATE TEMP TABLE _obj (company text, wkb bytea) ON COMMIT DROP")
    with tempfile.TemporaryDirectory() as tmp:
        archive = utilities.Archive(path, tmp)
        try:
            runs = archive.managers("tocke")
            names = utilities.DISTRIBUTION

            def rows() -> Any:
                for eid, _k, _a1, _a2, _n, g in archive.objects("tocke", KINDS):
                    for number in runs.get(eid, set()) & names.keys():
                        yield names[number], g

            n = db.copy_rows(conn, "_obj", ["company", "wkb"], rows())
        finally:
            archive.zip.close()
    if not n:
        raise ValueError(f"{path.name}: no object of a distribution company")
    conn.execute(f"""
        CREATE TEMP TABLE _s ON COMMIT DROP AS
        SELECT entity_id, ST_Transform(geom, {SRID}) AS geom FROM entity WHERE type = 'settlement' AND geom IS NOT NULL;
        CREATE TEMP TABLE _piece ON COMMIT DROP AS  -- small pieces: a point is found in them a hundred times faster
        SELECT entity_id, ST_Subdivide(geom, 32) AS geom FROM _s;
        CREATE INDEX ON _piece USING gist (geom); ANALYZE _piece;
        CREATE TEMP TABLE _p ON COMMIT DROP AS
        SELECT company, ST_Force2D(ST_GeomFromWKB(wkb, {SRID})) AS geom FROM _obj;
        CREATE TEMP TABLE _territory ON COMMIT DROP AS
        SELECT s.entity_id, c.company, s.geom, ST_PointOnSurface(s.geom) AS p FROM _s s LEFT JOIN (
          SELECT DISTINCT ON (entity_id) entity_id, company FROM (
            SELECT s.entity_id, p.company, count(*) AS n FROM _p p JOIN _piece s ON ST_Intersects(s.geom, p.geom)
             GROUP BY 1, 2) k
           ORDER BY entity_id, n DESC, company) c USING (entity_id);
        CREATE INDEX ON _territory USING gist (p); ANALYZE _territory;
        UPDATE _territory t SET company = (SELECT o.company FROM _territory o WHERE o.company IS NOT NULL
                                            ORDER BY o.p <-> t.p LIMIT 1) WHERE company IS NULL;
        CREATE INDEX ON _territory USING gist (geom); CREATE INDEX ON _territory (entity_id); ANALYZE _territory
    """)
    return n


def suppliers(conn: Conn) -> Stations:
    out: Stations = defaultdict(dict)
    for eid, name, companies, x, y in conn.execute(f"""
        SELECT entity_id, name, attrs->'register'->'operators',
               ST_X(ST_Transform(geom, {SRID})), ST_Y(ST_Transform(geom, {SRID}))
          FROM entity WHERE type = 'substation' AND attrs->'register' ? 'operators' AND geom IS NOT NULL
         ORDER BY entity_id
    """).fetchall():
        if not NOT_SUPPLIER.search(name):
            for company in set(companies) & set(utilities.DISTRIBUTION.values()):
                out[company][eid] = (x, y)
    return dict(out)


def nearest(points: np.ndarray, stations: np.ndarray, factor: float = FACTOR) -> tuple[np.ndarray, np.ndarray]:
    """For points (n, 2) and stations (m, 2): the index of the nearest station, and an (n, m) mask of
    the stations less than ``factor`` times as far as it."""
    d = np.hypot(points[:, None, 0] - stations[None, :, 0], points[:, None, 1] - stations[None, :, 1])
    first = d.argmin(axis=1)
    mask = d < factor * d.min(axis=1)[:, None]
    mask[np.arange(len(points)), first] = True  # also for a point at the station itself
    return first, mask


def circle(a: tuple[float, float], b: tuple[float, float], factor: float = FACTOR) -> tuple[float, float, float]:
    """(x, y, radius): inside, b is more than ``factor`` times as far as a."""
    q = factor * factor
    return ((q * a[0] - b[0]) / (q - 1), (q * a[1] - b[1]) / (q - 1), factor * math.dist(a, b) / (q - 1))


_VORONOI = f"""
INSERT INTO _part (station, geom)
WITH p AS (SELECT i, ST_SetSRID(ST_MakePoint(x, y), {SRID}) AS g
             FROM unnest(%(i)s::bigint[], %(x)s::float[], %(y)s::float[]) u(i, x, y)),
     v AS (SELECT (ST_Dump(ST_VoronoiPolygons(ST_Collect(g), 0, (SELECT ST_Expand(geom, 200000) FROM _land)))).geom AS g
             FROM p),
     cell AS (SELECT p.i, CASE WHEN %(n)s = 1 THEN (SELECT ST_Expand(geom, 1) FROM _land) ELSE v.g END AS g
                FROM p LEFT JOIN v ON %(n)s > 1 AND ST_Intersects(v.g, p.g))
SELECT i, ST_CollectionExtract(ST_Intersection(cell.g, l.geom), 3) FROM cell, _land l
"""


def _areas(conn: Conn, stations: Stations) -> None:
    """Temp table ``_area (station, geom, core)`` in D96/TM."""
    conn.execute(f"""
        CREATE TEMP TABLE _part (station bigint, geom geometry(Geometry, {SRID}), core geometry(Geometry, {SRID}))
        ON COMMIT DROP
    """)
    disc = f"ST_Buffer(ST_SetSRID(ST_MakePoint(%s, %s), {SRID}), %s, 64)"
    for company, places in stations.items():
        conn.execute(
            "CREATE TEMP TABLE _land AS SELECT ST_Union(geom) AS geom FROM _territory WHERE company = %s", [company]
        )
        ids, xs, ys = list(places), [p[0] for p in places.values()], [p[1] for p in places.values()]
        conn.execute(_VORONOI, {"i": ids, "x": xs, "y": ys, "n": len(ids)})
        for station, place in places.items():
            conn.execute("CREATE TEMP TABLE _core AS SELECT ST_Expand(geom, 200000) AS g FROM _land")
            for c in sorted((circle(place, p) for s, p in places.items() if s != station), key=lambda c: c[2]):
                conn.execute(f"UPDATE _core SET g = ST_Intersection(g, {disc})", c)
            conn.execute(
                "UPDATE _part p SET core = ST_CollectionExtract(ST_Intersection(p.geom, c.g), 3) FROM _core c "
                "WHERE p.station = %s AND p.core IS NULL",
                [station],
            )
            conn.execute("DROP TABLE _core")
        conn.execute("DROP TABLE _land")
    # a station of two companies has a part in each territory
    conn.execute("""
        CREATE TEMP TABLE _area ON COMMIT DROP AS
        SELECT station, ST_Multi(ST_Union(geom)) AS geom, ST_Multi(ST_Union(core)) AS core FROM _part
         WHERE NOT ST_IsEmpty(geom) GROUP BY station
    """)


def _cells(conn: Conn, stations: Stations) -> dict[tuple[int, tuple[int, ...]], float]:
    """{(nearest station, all that might feed the place): residents}, from the homes."""
    homes: dict[str, list[tuple[float, float, float]]] = defaultdict(list)
    for company, x, y, n in conn.execute(f"""
        SELECT t.company, ST_X(b.g), ST_Y(b.g), b.people
          FROM (SELECT DISTINCT ON (h.building_id) h.g, h.people, c.entity_id  -- once, also on the edge of two pieces
                  FROM (SELECT building_id, ST_Transform(geom, {SRID}) AS g, people FROM building WHERE people > 0) h
                  JOIN _piece c ON ST_Intersects(c.geom, h.g) ORDER BY h.building_id, c.entity_id) b
          JOIN _territory t USING (entity_id)
    """):
        homes[company].append((x, y, n))
    out: dict[tuple[int, tuple[int, ...]], float] = defaultdict(float)
    for company, rows in homes.items():
        if company not in stations:
            continue
        ids = np.array(list(stations[company]))
        got = np.array(rows, dtype=float)
        first, mask = nearest(got[:, :2], np.array(list(stations[company].values())))
        pattern, which = np.unique(np.column_stack([first, mask]), axis=0, return_inverse=True)
        sums = np.bincount(which.ravel(), weights=got[:, 2])
        for row, total in zip(pattern, sums, strict=True):
            candidates = tuple(sorted(int(i) for i in ids[row[1:].astype(bool)]))
            out[int(ids[row[0]]), candidates] += float(total)
    return dict(out)


def _to_wgs(column: str) -> str:
    simple = f"ST_Transform(ST_SimplifyPreserveTopology({column}, 5), 4326)"
    return f"ST_Multi(ST_CollectionExtract(ST_MakeValid({simple}), 3))"


_ENTITIES = f"""
INSERT INTO entity (type, name, geom, geom_quality, access_class, attrs)
SELECT 'supply_area', s.name, NULL, 'approximate', 'internal', jsonb_build_object('origin', '{SCHEME}:' || a.station)
  FROM _area a JOIN entity s ON s.entity_id = a.station
 WHERE NOT EXISTS (SELECT 1 FROM entity_xref x WHERE x.scheme = '{SCHEME}' AND x.code = a.station::text)
 ORDER BY a.station;
INSERT INTO entity_xref (entity_id, scheme, code)
SELECT entity_id, '{SCHEME}', split_part(attrs->>'origin', ':', 2) FROM entity WHERE type = 'supply_area'
ON CONFLICT (scheme, code) DO NOTHING;
DELETE FROM entity e WHERE e.type = 'supply_area'
   AND NOT EXISTS (SELECT 1 FROM _area a WHERE e.attrs->>'origin' = '{SCHEME}:' || a.station);
UPDATE entity e SET geom = {_to_wgs("a.geom")}, name = s.name,
       attrs = e.attrs || jsonb_build_object('confidence', 'assumed', 'rule', 'nearest substation of the distribution company')
  FROM _area a JOIN entity s ON s.entity_id = a.station
 WHERE e.type = 'supply_area' AND e.attrs->>'origin' = '{SCHEME}:' || a.station
"""
_TABLE = f"""
INSERT INTO supply_area (entity_id, supplier_id, core, people_low, people, people_high)
SELECT e.entity_id, a.station, CASE WHEN NOT ST_IsEmpty(a.core) THEN {_to_wgs("a.core")} END,
       coalesce((SELECT sum(people) FROM supply_cell c WHERE c.candidates = ARRAY[a.station]), 0),
       coalesce((SELECT sum(people) FROM supply_cell c WHERE c.nearest_id = a.station), 0),
       coalesce((SELECT sum(people) FROM supply_cell c WHERE a.station = ANY(c.candidates)), 0)
  FROM _area a JOIN entity e ON e.type = 'supply_area' AND e.attrs->>'origin' = '{SCHEME}:' || a.station
"""
_SUPPLIES = f"""
INSERT INTO relation (src_id, dst_id, type, attrs, source, access_class)
SELECT supplier_id, entity_id, 'supplies',
       jsonb_build_object('confidence', 'assumed', 'resource', 'power', 'origin_date', %s::text), '{SOURCE}', 'internal'
  FROM supply_area
"""
_ASSETS = f"""
INSERT INTO relation (src_id, dst_id, type, attrs, source, access_class)
SELECT e.entity_id, n.station, 'depends_on', jsonb_build_object('confidence', 'assumed', 'resource', 'power',
         'contested', coalesce(n.d2 < {FACTOR} * n.d1, false), 'distance_km', round((n.d1 / 1000)::numeric, 1),
         'origin_date', %(date)s::text), '{SOURCE}', 'internal'
  FROM (SELECT entity_id, ST_Transform(geom, {SRID}) AS g FROM entity
         WHERE type = ANY(%(types)s) AND {existing("entity")} AND GeometryType(geom) = 'POINT') e
  JOIN _territory t ON ST_Intersects(t.geom, e.g)
  CROSS JOIN LATERAL (
    SELECT (array_agg(station ORDER BY d, station))[1] AS station, min(d) AS d1, (array_agg(d ORDER BY d))[2] AS d2
      FROM (SELECT s.station, ST_Distance(s.g, e.g) AS d FROM _station s WHERE s.company = t.company) k) n
 WHERE n.station IS NOT NULL
ON CONFLICT (src_id, dst_id, type) DO NOTHING
"""
_LINE = "attrs->'register'->>'voltage_kv' AS kv FROM entity WHERE type = 'power_line' AND attrs ? 'register'"
_JOINTS = f"""
INSERT INTO relation (src_id, dst_id, type, attrs, source)
SELECT DISTINCT least(a.entity_id, b.entity_id), greatest(a.entity_id, b.entity_id), 'connects',
       '{{"confidence": "derived", "completeness": "transmission only, from open data"}}'::jsonb, '{JOINTS}'
  FROM (SELECT entity_id, ST_Boundary(ST_Transform(geom, {SRID})) AS ends, {_LINE}) a
  JOIN (SELECT entity_id, ST_Transform(geom, {SRID}) AS g, {_LINE}) b
    ON a.entity_id <> b.entity_id AND a.kv = b.kv AND ST_DWithin(a.ends, b.g, {JOINT})
ON CONFLICT (src_id, dst_id, type) DO NOTHING
"""


def run(conn: Conn, data_dir: Path) -> dict[str, Any]:
    """Rebuild the assumed supply areas and what depends on them. One transaction of the caller."""
    path = utilities.newest(data_dir, "power")
    if path is None:
        raise FileNotFoundError(
            "no power_<date>.zip on disk: run `python -m soca_fm.ingest gurs_kgi --layers power` first"
        )
    stations = suppliers(conn)
    if not stations:
        raise ValueError(
            "no substation of a distribution company: `python -m soca_fm.infra utilities --layers power --again`"
        )
    day = re.sub(r".*_(\d{4})(\d\d)(\d\d)\.zip", r"\1-\2-\3", path.name)
    out: dict[str, Any] = {"file": path.name, "objects": territories(conn, path)}
    out["suppliers"] = {c: len(s) for c, s in sorted(stations.items())}
    _areas(conn, stations)
    cells = _cells(conn, stations)
    conn.execute(_ENTITIES)
    conn.execute("DELETE FROM relation WHERE source = ANY(%s)", [[SOURCE, JOINTS]])
    conn.execute("DELETE FROM supply_cell")
    conn.execute("DELETE FROM supply_area")
    conn.execute(f"CREATE TEMP TABLE _station (company text, station bigint, g geometry(Point, {SRID})) ON COMMIT DROP")
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO supply_cell VALUES (%s, %s, %s)", [(n, list(c), p) for (n, c), p in cells.items()])
        cur.executemany(
            f"INSERT INTO _station VALUES (%s, %s, ST_SetSRID(ST_MakePoint(%s, %s), {SRID}))",
            [(c, s, *p) for c, of in stations.items() for s, p in of.items()],
        )
    out["areas"] = conn.execute(_TABLE).rowcount
    conn.execute(_SUPPLIES, [day])
    out["assets"] = conn.execute(_ASSETS, {"types": list(ASSETS), "date": day}).rowcount
    out["joints"] = conn.execute(_JOINTS).rowcount
    row = conn.execute("SELECT coalesce(sum(people), 0), coalesce(sum(people_low), 0) FROM supply_area").fetchone()
    assert row is not None
    out["people"], out["people_in_cores"] = round(row[0]), round(row[1])
    return out
