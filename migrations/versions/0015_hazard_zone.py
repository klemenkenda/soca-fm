"""Hazard zones (plan 12, part E): areas where a hazard reaches, per scenario.

Revision 0015, after 0014. One row per piece of a zone: the zones of the flood map are large and
detailed, so each is cut into pieces of at most 256 points (``ST_Subdivide``) and a point is tested
against small boxes only.

Revision ID: 0015
Revises: 0014
"""

from __future__ import annotations

from alembic import op

from soca_fm.store import grants

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE hazard_zone (
          hazard_zone_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          hazard     text NOT NULL,                  -- flood, …
          scenario   text NOT NULL,                  -- Q10, Q100, Q500; 'valid' where a map's results are valid
          level      smallint,                       -- hazard class, where the map has classes
          zone_id    text NOT NULL,                  -- the zone's code in its source; its pieces share it
          source     text NOT NULL,                  -- the connector's name
          attrs      jsonb NOT NULL DEFAULT '{}',
          geom       geometry(MultiPolygon, 4326) NOT NULL
        );
        CREATE INDEX hazard_zone_gix ON hazard_zone USING gist (geom);
        CREATE INDEX hazard_zone_scenario_ix ON hazard_zone (hazard, scenario);
        """
    )
    grants.apply(op.get_bind())


def downgrade() -> None:
    op.execute("DROP TABLE hazard_zone")
