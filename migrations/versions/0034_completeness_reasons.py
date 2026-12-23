"""Why data are missing: what our own files and the journal of our jobs say about a gap (D-204).

Revision ID: 0034
Revises: 0033
"""

from alembic import op

from soca_fm.store import grants

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE completeness_check (               -- a gap of a day looked up in the files we received
          series_id  integer NOT NULL REFERENCES series ON DELETE CASCADE,
          start      date NOT NULL,
          came       integer NOT NULL,                  -- as in completeness_gap then; another number: to be looked up again
          in_files   integer NOT NULL,                  -- values of the day in the files
          checked_at timestamptz NOT NULL,
          PRIMARY KEY (series_id, start)
        );
        CREATE TABLE completeness_runs (                -- the runs of our own job while the values of a day were due
          source_id smallint NOT NULL REFERENCES source ON DELETE CASCADE,
          start     date NOT NULL,
          planned   integer NOT NULL,
          ran       integer NOT NULL,
          failed    integer NOT NULL,                   -- of those that ran
          PRIMARY KEY (source_id, start)
        )
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("DROP TABLE completeness_runs; DROP TABLE completeness_check;")
