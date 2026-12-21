"""The grade of a hazard at each building and critical entity (plan 12, part E).

Revision 0020, after 0019. For hazards that are published as a raster of grades (landslides), where zones as
polygons would be millions of pieces.

Revision ID: 0020
Revises: 0019
"""

from __future__ import annotations

from alembic import op

from soca_fm.store import grants

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE hazard_at (
          hazard          text NOT NULL,
          subject         text NOT NULL CHECK (subject IN ('building', 'entity')),
          ref_id          bigint NOT NULL,             -- building_id or entity_id; no foreign key: both are replaced by imports
          municipality_id bigint NOT NULL DEFAULT 0,   -- entities: the municipality the grade holds for; 0 for buildings
          grade           smallint NOT NULL,           -- on the map's own scale; no row: the map says nothing there
          PRIMARY KEY (hazard, subject, ref_id, municipality_id)
        )
        """
    )
    grants.apply(op.get_bind())


def downgrade() -> None:
    op.execute("DROP TABLE hazard_at")
