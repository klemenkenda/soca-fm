"""How much of the data came against how much was due (D-204): counts per feed and day, or month of history.

Revision ID: 0033
Revises: 0032
"""

from alembic import op

from soca_fm.store import grants

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE completeness (                     -- counts only, never a value
          source_id    smallint NOT NULL REFERENCES source ON DELETE CASCADE,
          feed         text NOT NULL DEFAULT '',        -- the second word of the key where a source has several feeds
          access_class text NOT NULL,                   -- of the series counted: a public source may have restricted ones
          unit         text NOT NULL CHECK (unit IN ('day', 'month')),
          start        date NOT NULL,                   -- local day, or the first of the month
          series       integer NOT NULL,                -- judged or waited for
          usual        bigint NOT NULL,                 -- what they usually bring
          came         bigint NOT NULL,                 -- of it, also where it is not due yet
          due          bigint NOT NULL,
          missing      bigint NOT NULL,
          short        integer NOT NULL,                -- series with something missing
          silent       integer NOT NULL,                -- series with nothing
          places       integer NOT NULL,                -- places of which nothing came at all
          untold       integer NOT NULL,                -- series too new to tell
          once         bigint NOT NULL,                 -- what the series of the last year brought at their best
          doubtful     bigint NOT NULL,                 -- values by their flags
          hidden       bigint NOT NULL,
          seen_at      timestamptz NOT NULL DEFAULT now(),
          done_at      timestamptz,                     -- when it was first found complete: teaches the delay
          PRIMARY KEY (source_id, feed, access_class, unit, start)
        );
        CREATE TABLE completeness_gap (                 -- the series with something missing
          series_id integer NOT NULL REFERENCES series ON DELETE CASCADE,
          unit      text NOT NULL CHECK (unit IN ('day', 'month')),
          start     date NOT NULL,
          due       integer NOT NULL,
          came      integer NOT NULL,
          PRIMARY KEY (series_id, unit, start)
        );
        CREATE INDEX completeness_gap_start_ix ON completeness_gap (unit, start);
        CREATE TABLE completeness_series (              -- what the night's run learned, for the hourly one
          series_id integer PRIMARY KEY REFERENCES series ON DELETE CASCADE,
          access_class text NOT NULL,                    -- as which it was counted
          usual     integer,                            -- NULL: too new to tell
          step      integer,                            -- the usual days from one with values to the next
          best      integer,                            -- the most that was usual within a year
          best_day  date,
          last_day  date,                               -- the last day with values
          season    boolean NOT NULL DEFAULT false      -- silent now as in the years before
        );
        CREATE TABLE completeness_feed (
          source_id  smallint NOT NULL REFERENCES source ON DELETE CASCADE,
          feed       text NOT NULL DEFAULT '',
          delay_s    integer NOT NULL,                  -- after the end of a day until its values are usually here
          delay_from text NOT NULL CHECK (delay_from IN ('published', 'learned', 'guess')),
          PRIMARY KEY (source_id, feed)
        );
        CREATE TABLE completeness_history (             -- how far the count of the months of a source is
          source_id  smallint PRIMARY KEY REFERENCES source ON DELETE CASCADE,
          tried_at   timestamptz NOT NULL,              -- the one tried longest ago has its turn next
          until      date NOT NULL,                     -- the parts count the months before this one
          at_entity  bigint,                            -- the last series of the parts counted; NULL: none yet
          at_series  integer,
          counted_at timestamptz                        -- when all its parts were last done
        );
        CREATE TABLE completeness_part (                -- the sums of the parts done, until all are
          source_id    smallint NOT NULL REFERENCES source ON DELETE CASCADE,
          feed         text NOT NULL,
          access_class text NOT NULL,
          start        date NOT NULL,
          sums         bigint[] NOT NULL,
          PRIMARY KEY (source_id, feed, access_class, start)
        )
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        "DROP TABLE completeness_part; DROP TABLE completeness_history; DROP TABLE completeness_feed; DROP TABLE completeness_series; DROP TABLE completeness_gap; DROP TABLE completeness"
    )
