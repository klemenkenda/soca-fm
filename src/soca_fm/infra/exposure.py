"""What the zones of each hazard hold, per municipality (plan 12, step 12): ``exposure_static``.

For every scenario of ``hazard_zone``, every group of grades of ``hazard_at`` and every municipality: the buildings by main use with their estimated
residents and their area, and the entities of critical types, each beside the municipality's total. The
answer to "how many people live in the Q100 zone of Celje" is then a read of a few rows.

- A building or an entity counts where its **point** lies in a zone (a line or an area where it touches one).
  Lines are cut into short pieces first: a pipeline of the whole country against every zone took ten minutes.
- Only entities of class ``public`` are counted, so that the table's sums may be shown to anybody.
- Residents are the estimate of ``infra.buildings``: census cells spread over residential area. They
  are people registered there on 1 January 2021, not those present at some hour.
- Scenario ``valid`` counts what lies where the hazard's map holds. Outside it the map says
  nothing, so few exposed buildings in a municipality with a low ``valid`` share is no all-clear.

``refresh`` rebuilds the table; run it after an import of zones, buildings or entities (for landslides after
``infra.landslides``, which looks the buildings and entities up on the map).
"""

from __future__ import annotations

from typing import Any

import psycopg

from soca_fm.store.existing import existing

from . import landslides, wildfire

Conn = psycopg.Connection[Any]

# the grades of ``hazard_at`` that belong to a scenario: each scenario holds the worse ones too
_GRADES = {"landslide": landslides.SCENARIOS, "wildfire": wildfire.SCENARIOS}
_LEAST = ", ".join(f"('{h}', '{s}', {g})" for h, table in _GRADES.items() for s, g in table.items())
_REFRESH = f"""
CREATE TEMP TABLE _least (hazard text, scenario text, grade smallint) ON COMMIT DROP;
INSERT INTO _least VALUES {_LEAST};
DELETE FROM _least l WHERE NOT EXISTS (SELECT 1 FROM hazard_at a WHERE a.hazard = l.hazard);
CREATE TEMP TABLE _scn ON COMMIT DROP AS
SELECT DISTINCT hazard, scenario, coalesce(level, 0)::smallint AS level FROM hazard_zone
 UNION SELECT hazard, scenario, 0::smallint FROM _least;
CREATE TEMP TABLE _hit_b ON COMMIT DROP AS
SELECT DISTINCT h.hazard, h.scenario, coalesce(h.level, 0)::smallint AS level, b.building_id
  FROM hazard_zone h JOIN building b ON ST_Intersects(h.geom, b.geom)
 UNION ALL
SELECT a.hazard, l.scenario, 0::smallint, a.ref_id
  FROM hazard_at a JOIN _least l ON l.hazard = a.hazard AND a.grade >= l.grade WHERE a.subject = 'building';
CREATE TEMP TABLE _e ON COMMIT DROP AS
SELECT e.entity_id, e.type, e.geom, m.entity_id AS municipality_id
  FROM entity e JOIN entity_type t ON t.code = e.type AND t.critical
  JOIN entity m ON m.type = 'municipality' AND ST_Intersects(m.geom, e.geom)
 WHERE e.access_class = 'public' AND {existing("e")};
CREATE INDEX ON _e USING gist (geom); ANALYZE _e; ANALYZE _hit_b;
CREATE TEMP TABLE _piece ON COMMIT DROP AS
SELECT entity_id, municipality_id, geom FROM _e WHERE GeometryType(geom) = 'POINT'
 UNION ALL
SELECT e.entity_id, e.municipality_id,
       ST_Subdivide(CASE WHEN ST_CoveredBy(e.geom, m.geom) THEN e.geom ELSE ST_Intersection(e.geom, m.geom) END, 64)
  FROM _e e JOIN entity m ON m.entity_id = e.municipality_id WHERE GeometryType(e.geom) <> 'POINT';
CREATE INDEX ON _piece USING gist (geom); ANALYZE _piece;
CREATE TEMP TABLE _hit_e ON COMMIT DROP AS
SELECT DISTINCT h.hazard, h.scenario, coalesce(h.level, 0)::smallint AS level, p.entity_id, p.municipality_id
  FROM hazard_zone h JOIN _piece p ON ST_Intersects(h.geom, p.geom)
 UNION ALL
SELECT a.hazard, l.scenario, 0::smallint, a.ref_id, a.municipality_id
  FROM hazard_at a JOIN _least l ON l.hazard = a.hazard AND a.grade >= l.grade WHERE a.subject = 'entity';
DELETE FROM exposure_static;
INSERT INTO exposure_static (hazard, scenario, level, municipality_id, subject, category, n, n_all, people, people_all,
                             area_m2, area_all_m2)
SELECT s.hazard, s.scenario, s.level, a.municipality_id, 'building', a.use, coalesce(i.n, 0), a.n, coalesce(i.people, 0), a.people,
       coalesce(i.area, 0), a.area
  FROM _scn s
 CROSS JOIN (SELECT municipality_id, use, count(*) AS n, sum(people) AS people, coalesce(sum(area_m2), 0) AS area
               FROM building WHERE municipality_id IS NOT NULL GROUP BY 1, 2) a
  LEFT JOIN (SELECT h.hazard, h.scenario, h.level, b.municipality_id, b.use, count(*) AS n, sum(b.people) AS people,
                    sum(b.area_m2) AS area
               FROM _hit_b h JOIN building b USING (building_id) GROUP BY 1, 2, 3, 4, 5) i
    ON (i.hazard, i.scenario, i.level, i.municipality_id, i.use) = (s.hazard, s.scenario, s.level, a.municipality_id, a.use);
INSERT INTO exposure_static (hazard, scenario, level, municipality_id, subject, category, n, n_all)
SELECT s.hazard, s.scenario, s.level, a.municipality_id, 'entity', a.type, coalesce(i.n, 0), a.n
  FROM _scn s
 CROSS JOIN (SELECT municipality_id, type, count(*) AS n FROM _e GROUP BY 1, 2) a
  LEFT JOIN (SELECT h.hazard, h.scenario, h.level, h.municipality_id, e.type, count(*) AS n
               FROM _hit_e h JOIN _e e USING (entity_id, municipality_id) GROUP BY 1, 2, 3, 4, 5) i
    ON (i.hazard, i.scenario, i.level, i.municipality_id, i.type) = (s.hazard, s.scenario, s.level, a.municipality_id, a.type);
DROP TABLE _hit_b, _hit_e, _e, _piece, _least, _scn
"""


def refresh(conn: Conn) -> dict[str, Any]:
    with conn.transaction():
        conn.execute(_REFRESH)
    return check(conn)


def check(conn: Conn) -> dict[str, Any]:
    """The country's sums per scenario: buildings, estimated residents, critical entities in the zones."""
    rows = conn.execute(
        """SELECT hazard, scenario, coalesce(sum(n) FILTER (WHERE subject = 'building'), 0),
                  round(sum(people)::numeric)::int, coalesce(sum(n) FILTER (WHERE subject = 'entity'), 0)
             FROM exposure_static GROUP BY 1, 2 ORDER BY 1, 2"""
    ).fetchall()
    return {f"{h} {s}": {"buildings": int(n), "people": p, "critical": int(c)} for h, s, n, p, c in rows}
