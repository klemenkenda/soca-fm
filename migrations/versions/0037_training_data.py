"""Which series the data set for fine-tuning holds, and what stands beside each (D-207).

Revision ID: 0037
Revises: 0036
"""

from alembic import op

from soca_fm.store import grants

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE training_run (                -- one row: the last judgement
          judged_at timestamptz PRIMARY KEY,
          version   smallint NOT NULL,             -- of configs/corpus
          series    integer NOT NULL,
          taken     integer NOT NULL
        );
        CREATE TABLE training_series (             -- counts and dates only, never a value
          series_id integer PRIMARY KEY REFERENCES series ON DELETE CASCADE,
          step      text NOT NULL CHECK (step IN ('1h', '1d')),
          first_day date NOT NULL,
          last_day  date NOT NULL,
          reason    text,                          -- why it is left out; NULL: in the data set
          reason_n  double precision,
          reason_of double precision,
          copy_of   integer,                       -- the one that is kept in its place
          stretches jsonb NOT NULL,                -- [[first day, last day]] that can be used
          month0    smallint NOT NULL,             -- months since January 1970 of the first number below
          have      integer[] NOT NULL,            -- values by month
          used      integer[] NOT NULL,            -- of them inside the stretches
          stuck     real NOT NULL,                 -- share taken out because the sensor stood still
          soon      date                           -- when a young one will be long enough
        );
        CREATE TABLE training_beside (             -- the context of a target
          target    integer NOT NULL REFERENCES training_series ON DELETE CASCADE,
          place     smallint NOT NULL,
          series_id integer REFERENCES series ON DELETE CASCADE,  -- NULL: calendar, weather as issued
          known     text NOT NULL CHECK (known IN ('past', 'ahead')),
          why       text NOT NULL,
          code      text,
          km        real,
          PRIMARY KEY (target, place)
        )
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("DROP TABLE training_beside; DROP TABLE training_series; DROP TABLE training_run")
