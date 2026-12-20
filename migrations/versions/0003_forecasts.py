"""Forecasts as issued: models, runs, values (D-005).

Revision 0003, after 0002.
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE model (
  model_id smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name     text NOT NULL,
  version  text NOT NULL,
  kind     text NOT NULL,                      -- nwp | baseline | tsfm | hydrological | ...
  params   jsonb NOT NULL DEFAULT '{}',
  UNIQUE (name, version)
);

CREATE TABLE forecast_run (
  run_id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  model_id        smallint NOT NULL REFERENCES model,
  issue_time      timestamptz NOT NULL,        -- when the forecast was issued (provider) or started (ours)
  scenario_run_id bigint,                      -- set when produced inside a scenario (key added in 0006)
  status          text NOT NULL DEFAULT 'done',
  inputs          jsonb NOT NULL DEFAULT '{}', -- context window, covariate runs used, code commit
  created_at      timestamptz NOT NULL DEFAULT now(),
  -- NULLS NOT DISTINCT: outside a scenario there is one run per model and issue time
  UNIQUE NULLS NOT DISTINCT (model_id, issue_time, scenario_run_id)
);

-- No foreign keys, as for obs. A run's values are never overwritten by a later run.
CREATE TABLE forecast_value (
  run_id    bigint      NOT NULL,
  series_id integer     NOT NULL,              -- the series being forecast
  valid_ts  timestamptz NOT NULL,
  q         smallint    NOT NULL               -- quantile x 1000 (500 = median); -1 = a single value
            CHECK (q = -1 OR q BETWEEN 1 AND 999),
  value     double precision,
  PRIMARY KEY (series_id, valid_ts, run_id, q)
);
SELECT create_hypertable('forecast_value', 'valid_ts', chunk_time_interval => INTERVAL '1 month',  -- timescale
                         create_default_indexes => false);                                        -- timescale
CREATE INDEX forecast_value_run_ix ON forecast_value (run_id);
"""

DOWN = """
DROP TABLE forecast_value;
DROP TABLE forecast_run;
DROP TABLE model;
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(UP)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
