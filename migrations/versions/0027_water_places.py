"""Where the supply areas of drinking water are, roughly (D-197).

Not in ``entity.geom``: that would be drawn everywhere as the true position. An area without a row has no place.

Revision ID: 0027
Revises: 0026
"""

from alembic import op

from soca_fm.store import grants

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE water_place (
          entity_id       bigint PRIMARY KEY REFERENCES entity ON DELETE CASCADE,  -- type drinking_water_area
          how             text NOT NULL CHECK (how IN ('source', 'middle', 'municipality', 'name')),
          by_source       boolean NOT NULL,             -- false: by its name alone, not checked
          place_id        bigint REFERENCES entity ON DELETE CASCADE,  -- settlement or municipality; NULL for 'middle'
          municipality_id bigint REFERENCES entity ON DELETE CASCADE,  -- NULL where the area lies in several
          geom            geometry(Point, 4326) NOT NULL,  -- of the place served, never of a tap or a water source
          source_url      text,
          source_day      date,
          CHECK ((how = 'middle') = (place_id IS NULL)),
          CHECK (by_source = (source_url IS NOT NULL))
        )
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("DROP TABLE water_place")
