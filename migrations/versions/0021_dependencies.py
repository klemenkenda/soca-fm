"""Assumed supply areas and single road accesses (plan 12 part D, docs/DEPENDENCY-MODEL.md).

The links themselves are rows of ``relation``. These tables hold what a link cannot: how certain an
assumed supply area is in each of its parts, and how many people live behind a road.

They are not for the public: whoever serves them asks for class ``internal``.

Revision ID: 0021
Revises: 0020
"""

from alembic import op

from soca_fm.store import grants

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE supply_area (
          entity_id   bigint PRIMARY KEY REFERENCES entity ON DELETE CASCADE,  -- type supply_area; its geom is the whole area
          supplier_id bigint NOT NULL REFERENCES entity ON DELETE CASCADE,     -- the substation
          core        geometry(MultiPolygon, 4326),  -- where no other substation is nearly as near; NULL when nowhere
          people_low  real NOT NULL,                 -- residents of the core
          people      real NOT NULL,                 -- residents of the area as drawn
          people_high real NOT NULL                  -- residents of every place this substation might feed
        );
        CREATE TABLE supply_cell (                   -- residents by the substations that might feed them
          nearest_id  bigint NOT NULL REFERENCES entity ON DELETE CASCADE,
          candidates  bigint[] NOT NULL,             -- sorted; holds nearest_id
          people      real NOT NULL,
          PRIMARY KEY (nearest_id, candidates)
        );
        CREATE TABLE road_access (
          entity_id   bigint PRIMARY KEY REFERENCES entity ON DELETE CASCADE,  -- type road_segment
          parent_id   bigint REFERENCES entity ON DELETE SET NULL,  -- the next such road on the way to the main network
          people      real NOT NULL,                 -- residents behind it
          minor_road  boolean NOT NULL,              -- a forest or uncategorised road leads round it
          structures  bigint[] NOT NULL DEFAULT '{}' -- the bridges and tunnels (entity) on it
        )
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.execute("DROP TABLE road_access, supply_cell, supply_area")
