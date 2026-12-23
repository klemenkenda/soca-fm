"""Why data are missing: what our own files and the journal of our jobs say about a gap (D-204).

Revision ID: 0035
Revises: 0034
"""

from alembic import op

from soca_fm.store import grants

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE completeness_check (               -- a gap of a day looked up in the files we received
          series_id  integer NOT NULL REFERENCES series ON DELETE CASCADE,
          start      date NOT NULL,
          came       integer NOT NULL,                  -- as in completeness_gap then; another number: not looked up
          in_files   integer,                           -- values of the day in the files; NULL: a file could not be read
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
        );
        CREATE TABLE completeness_hour (                -- the last 24 hours, as completeness has the days
          source_id    smallint NOT NULL REFERENCES source ON DELETE CASCADE,
          feed         text NOT NULL,
          access_class text NOT NULL,
          start        timestamptz NOT NULL,
          series       integer NOT NULL,
          short        integer NOT NULL,
          silent       integer NOT NULL,
          due          bigint NOT NULL,                 -- 0: not due yet
          came         bigint NOT NULL,
          missing      bigint NOT NULL,
          PRIMARY KEY (source_id, feed, access_class, start)
        );
        CREATE TABLE completeness_hour_gap (            -- the series with something missing in an hour
          series_id integer NOT NULL REFERENCES series ON DELETE CASCADE,
          start     timestamptz NOT NULL,
          due       integer NOT NULL,
          came      integer NOT NULL,
          PRIMARY KEY (series_id, start)
        );
        CREATE TABLE completeness_behind (              -- how old the newest value of a feed was at a run: its delay
          source_id smallint NOT NULL REFERENCES source ON DELETE CASCADE,
          feed      text NOT NULL,
          at        timestamptz NOT NULL,
          behind_s  integer NOT NULL,
          PRIMARY KEY (source_id, feed, at)
        )
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        "DROP TABLE completeness_behind; DROP TABLE completeness_hour_gap; DROP TABLE completeness_hour; DROP TABLE completeness_runs; DROP TABLE completeness_check;"
    )
