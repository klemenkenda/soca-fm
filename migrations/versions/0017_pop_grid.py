"""Population on a grid (plan 12, B6): residents per cell of 1 km, by age group.

Revision 0017, after 0016. A table of its own, not entities: a cell is a count on a square.

Revision ID: 0017
Revises: 0016
"""

from __future__ import annotations

from alembic import op

from soca_fm.store import grants

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE pop_grid (
          cell_id     text NOT NULL,        -- the cell's code in its grid: CRS3035RES1000mN…E…
          year        smallint NOT NULL,    -- of the census
          total       integer NOT NULL,     -- residents; cells without any are not in the table
          age_0_14    integer,              -- NULL: not published for the cell
          age_15_64   integer,
          age_65_plus integer,
          source      text NOT NULL,        -- the connector's name
          geom        geometry(Polygon, 4326) NOT NULL,
          PRIMARY KEY (year, cell_id)
        );
        CREATE INDEX pop_grid_gix ON pop_grid USING gist (geom);
        """
    )
    grants.apply(op.get_bind())


def downgrade() -> None:
    op.execute("DROP TABLE pop_grid")
