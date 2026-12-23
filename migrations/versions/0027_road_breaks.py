"""The state roads on which one break does the most (plan 14, D-196).

Revision 0027, after 0025. The lists of the last computation, whole; an older one is deleted with it.

Not for the public: whoever serves them asks for class ``internal``.
"""

from alembic import op

from soca_fm.store import grants

revision = "0027"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE road_break_run (
          run_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          computed_at timestamptz NOT NULL DEFAULT now(),
          fingerprint text NOT NULL,                 -- of all it was computed from
          inputs      jsonb NOT NULL                 -- registers, speeds, the winter roads, who had no way before
        );
        CREATE TABLE road_break (
          run_id      bigint NOT NULL REFERENCES road_break_run ON DELETE CASCADE,
          reading     text NOT NULL CHECK (reading IN ('summer', 'winter')),
          facility    text NOT NULL CHECK (facility IN ('hospital', 'fire_station')),
          list        text NOT NULL CHECK (list IN ('none', 'longer')),
          rank        smallint NOT NULL,
          name        text NOT NULL,                 -- of the section
          km          real NOT NULL,                 -- of the closed place
          people      integer NOT NULL,              -- residents, to the nearest ten
          attrs       jsonb NOT NULL,
          geom        geometry(MultiLineString, 4326),
          PRIMARY KEY (run_id, reading, facility, list, rank)
        )
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.execute("DROP TABLE road_break, road_break_run")
