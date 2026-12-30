"""Sources that a portal opens in its own area only (D-236).

``org_grant`` says which sources, ``org_area`` where. ``org_place`` and ``org_event`` list what lies there, so that
``auth.Access.clause`` can ask by number. Triggers keep them fresh within the transaction that changes a place, an
event or a portal.

Revision ID: 0043
Revises: 0041
"""

from alembic import op

from soca_fm.store import grants

revision = "0043"
down_revision = "0041"
branch_labels = None
depends_on = None

# not told to members, whichever source knows of them (D-233)
WATER_SUPPLY = "('water_source', 'water_treatment', 'reservoir')"

UP = f"""
CREATE TABLE org_grant (
  org_id    integer NOT NULL REFERENCES org ON DELETE CASCADE,
  source_id smallint NOT NULL REFERENCES source ON DELETE CASCADE,
  PRIMARY KEY (org_id, source_id)
);
CREATE TABLE org_area (                          -- the municipality and its neighbours, as one
  org_id  integer PRIMARY KEY REFERENCES org ON DELETE CASCADE,
  box     geometry(Geometry, 4326) NOT NULL,
  made_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE org_part (                          -- the area cut into small pieces: a border has thousands of points
  org_id  integer NOT NULL REFERENCES org ON DELETE CASCADE,
  part    integer NOT NULL,
  geom    geometry(Geometry, 4326) NOT NULL,
  PRIMARY KEY (org_id, part)
);
CREATE INDEX org_part_gix ON org_part USING gist (geom);
CREATE TABLE org_place (
  org_id    integer NOT NULL REFERENCES org ON DELETE CASCADE,
  entity_id bigint NOT NULL REFERENCES entity ON DELETE CASCADE,
  PRIMARY KEY (org_id, entity_id)
);
CREATE INDEX org_place_entity_ix ON org_place (entity_id);
CREATE TABLE org_event (                         -- events with a geometry that are not public
  org_id   integer NOT NULL REFERENCES org ON DELETE CASCADE,
  event_id bigint NOT NULL REFERENCES event ON DELETE CASCADE,
  PRIMARY KEY (org_id, event_id)
);
CREATE INDEX org_event_event_ix ON org_event (event_id);

-- points: all of them in it; lines: also when they cross the border (some 20 m of them); areas: more than half in it, so that the region
-- around a municipality is not one of its places. What cannot be reckoned is not in it: an import must not fail here
CREATE FUNCTION org_covers(which integer, g geometry) RETURNS boolean LANGUAGE plpgsql STABLE AS $f$
BEGIN
  IF g IS NULL THEN RETURN false; END IF;
  IF EXISTS (SELECT FROM org_part p WHERE p.org_id = which AND p.geom && g AND ST_Covers(p.geom, g)) THEN RETURN true; END IF;
  IF ST_Dimension(g) = 0 THEN
    RETURN NOT EXISTS (SELECT FROM ST_DumpPoints(g) d WHERE NOT EXISTS (
      SELECT FROM org_part p WHERE p.org_id = which AND ST_Intersects(p.geom, d.geom)));
  ELSIF ST_Dimension(g) = 1 THEN
    RETURN (SELECT sum(ST_Length(ST_Intersection(p.geom, g))) FROM org_part p WHERE p.org_id = which AND ST_Intersects(p.geom, g))
           > least(0.0002, 0.9 * ST_Length(g));
  END IF;
  g := ST_MakeValid(g);
  RETURN (SELECT sum(ST_Area(ST_Intersection(p.geom, g))) FROM org_part p WHERE p.org_id = which AND ST_Intersects(p.geom, g))
         > 0.5 * ST_Area(g);
EXCEPTION WHEN OTHERS THEN
  RETURN false;
END $f$;

CREATE FUNCTION org_refresh(which integer) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $f$
BEGIN
  DELETE FROM org_area WHERE org_id = which;
  DELETE FROM org_place WHERE org_id = which;
  DELETE FROM org_event WHERE org_id = which;
  DELETE FROM org_part WHERE org_id = which;
  INSERT INTO org_part (org_id, part, geom)
    SELECT which, row_number() OVER (), u.geom FROM (SELECT ST_Subdivide(w.geom, 64) AS geom FROM (
      SELECT ST_Union(ST_MakeValid(e.geom)) AS geom FROM org o
        JOIN entity e ON e.type = 'municipality' AND (e.entity_id = o.municipality_id OR e.entity_id = ANY (o.neighbour_ids))
       WHERE o.org_id = which) w WHERE w.geom IS NOT NULL) u;
  INSERT INTO org_area (org_id, box)
    SELECT which, ST_SetSRID(ST_Extent(p.geom)::geometry, 4326) FROM org_part p WHERE p.org_id = which HAVING count(*) > 0;
  INSERT INTO org_place (org_id, entity_id)
    SELECT which, e.entity_id FROM org_area a JOIN entity e ON e.geom && a.box
     WHERE a.org_id = which AND e.type NOT IN {WATER_SUPPLY} AND org_covers(a.org_id, e.geom);
  INSERT INTO org_event (org_id, event_id)
    SELECT which, e.event_id FROM org_area a JOIN event e ON e.geom && a.box
     WHERE a.org_id = which AND e.access_class <> 'public' AND org_covers(a.org_id, e.geom);
END $f$;

CREATE FUNCTION org_changed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $f$
BEGIN
  PERFORM org_refresh(NEW.org_id);
  RETURN NULL;
END $f$;
CREATE TRIGGER org_changed AFTER INSERT OR UPDATE ON org FOR EACH ROW EXECUTE FUNCTION org_changed();

-- once per statement, not per row: one look at the portals for a whole import
CREATE FUNCTION org_place_changed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $f$
DECLARE
  one integer;
  moved bigint[];
BEGIN
  IF NOT EXISTS (SELECT FROM org) THEN RETURN NULL; END IF;
  IF TG_OP = 'UPDATE' THEN
    SELECT array_agg(n.entity_id) INTO moved FROM new_rows n JOIN old_rows o USING (entity_id)
     WHERE n.type <> o.type OR n.geom IS DISTINCT FROM o.geom;
    IF moved IS NULL THEN RETURN NULL; END IF;
    DELETE FROM org_place WHERE entity_id = ANY (moved);
    FOR one IN SELECT org_id FROM org WHERE municipality_id = ANY (moved) OR neighbour_ids && moved LOOP
      PERFORM org_refresh(one);
    END LOOP;
    INSERT INTO org_place (org_id, entity_id)
      SELECT a.org_id, n.entity_id FROM org_area a JOIN new_rows n ON a.box && n.geom
       WHERE n.entity_id = ANY (moved) AND n.type NOT IN {WATER_SUPPLY} AND org_covers(a.org_id, n.geom)
      ON CONFLICT DO NOTHING;
  ELSE
    INSERT INTO org_place (org_id, entity_id)
      SELECT a.org_id, n.entity_id FROM org_area a JOIN new_rows n ON a.box && n.geom
       WHERE n.type NOT IN {WATER_SUPPLY} AND org_covers(a.org_id, n.geom)
      ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END $f$;
CREATE TRIGGER org_place_added AFTER INSERT ON entity
  REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION org_place_changed();
CREATE TRIGGER org_place_changed AFTER UPDATE ON entity
  REFERENCING OLD TABLE AS old_rows NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION org_place_changed();

CREATE FUNCTION org_event_changed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $f$
DECLARE
  moved bigint[];
BEGIN
  IF NOT EXISTS (SELECT FROM org) THEN RETURN NULL; END IF;
  IF TG_OP = 'UPDATE' THEN
    SELECT array_agg(n.event_id) INTO moved FROM new_rows n JOIN old_rows o USING (event_id)
     WHERE n.access_class <> o.access_class OR n.geom IS DISTINCT FROM o.geom;
    IF moved IS NULL THEN RETURN NULL; END IF;
    DELETE FROM org_event WHERE event_id = ANY (moved);
    INSERT INTO org_event (org_id, event_id)
      SELECT a.org_id, n.event_id FROM org_area a JOIN new_rows n ON a.box && n.geom
       WHERE n.event_id = ANY (moved) AND n.access_class <> 'public' AND org_covers(a.org_id, n.geom)
      ON CONFLICT DO NOTHING;
  ELSE
    INSERT INTO org_event (org_id, event_id)
      SELECT a.org_id, n.event_id FROM org_area a JOIN new_rows n ON a.box && n.geom
       WHERE n.access_class <> 'public' AND org_covers(a.org_id, n.geom)
      ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END $f$;
CREATE TRIGGER org_event_added AFTER INSERT ON event
  REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION org_event_changed();
CREATE TRIGGER org_event_changed AFTER UPDATE ON event
  REFERENCING OLD TABLE AS old_rows NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION org_event_changed();

REVOKE EXECUTE ON FUNCTION org_refresh(integer), org_changed(), org_place_changed(), org_event_changed() FROM PUBLIC;
SELECT org_refresh(org_id) FROM org;
"""

DOWN = """
DROP TRIGGER org_event_added ON event;
DROP TRIGGER org_event_changed ON event;
DROP TRIGGER org_place_added ON entity;
DROP TRIGGER org_place_changed ON entity;
DROP TRIGGER org_changed ON org;
DROP FUNCTION org_event_changed(), org_place_changed(), org_changed(), org_refresh(integer), org_covers(integer, geometry);
DROP TABLE org_event, org_place, org_part, org_area, org_grant
"""


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(UP)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
