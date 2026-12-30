"""How long high water takes between two gauges (D-235).

Revision ID: 0044
Revises: 0043
"""

from alembic import op

from soca_fm.store import grants

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE river_travel (                -- counts and hours, never a measured value
          place       smallint NOT NULL,           -- the order along the rivers
          from_id     integer NOT NULL REFERENCES entity ON DELETE CASCADE,
          to_id       integer NOT NULL REFERENCES entity ON DELETE CASCADE,
          waves       integer NOT NULL,
          lower_first integer,                     -- of them: the lower gauge did not rise later; NULL: cannot be told
          median_h    real,                        -- NULL: it cannot be told
          low_h       real,
          high_h      real,
          below_h     real,                        -- all that can be told is that it is less than this
          spans       jsonb NOT NULL,              -- [[first day, last day]] of the values used
          reckoned_at timestamptz NOT NULL,
          PRIMARY KEY (from_id, to_id)
        )
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("DROP TABLE river_travel")
