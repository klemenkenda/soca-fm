"""A station without a position belongs to a portal by its municipality (D-239).

``org_place`` (0043) goes by geometry. A station whose owner told the municipality and not the position has that one as
``entity.parent_id`` and is a place of the portal too, so that a source opened there is seen.

Revision ID: 0046
Revises: 0045
"""

from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None

# The triggers of 0043 come first, by their names: what they empty and fill anew is made whole here.
UP = """
CREATE FUNCTION org_named_places() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $f$
BEGIN
  IF NOT EXISTS (SELECT FROM org) THEN RETURN NULL; END IF;
  IF TG_TABLE_NAME = 'entity' AND TG_OP = 'UPDATE' THEN
    DELETE FROM org_place p USING new_rows n, org o
     WHERE n.geom IS NULL AND n.type = 'monitoring_station' AND p.entity_id = n.entity_id AND o.org_id = p.org_id
       AND (n.parent_id = ANY (o.neighbour_ids || o.municipality_id)) IS NOT TRUE;
  END IF;
  INSERT INTO org_place (org_id, entity_id)
    SELECT o.org_id, e.entity_id FROM org o JOIN entity e ON e.parent_id = ANY (o.neighbour_ids || o.municipality_id)
     WHERE e.geom IS NULL AND e.type = 'monitoring_station'
    ON CONFLICT DO NOTHING;
  RETURN NULL;
END $f$;
CREATE TRIGGER org_place_named_added AFTER INSERT ON entity
  FOR EACH STATEMENT EXECUTE FUNCTION org_named_places();
CREATE TRIGGER org_place_named_changed AFTER UPDATE ON entity
  REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION org_named_places();
CREATE TRIGGER org_named AFTER INSERT OR UPDATE ON org FOR EACH ROW EXECUTE FUNCTION org_named_places();
REVOKE EXECUTE ON FUNCTION org_named_places() FROM PUBLIC;
"""

DOWN = """
DROP TRIGGER org_named ON org;
DROP TRIGGER org_place_named_changed ON entity;
DROP TRIGGER org_place_named_added ON entity;
DROP FUNCTION org_named_places();
DELETE FROM org_place p USING entity e WHERE e.entity_id = p.entity_id AND e.geom IS NULL;
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(UP)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
