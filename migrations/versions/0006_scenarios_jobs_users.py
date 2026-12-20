"""Scenarios and their results, the job queue, users, tokens, the audit log, dashboards.

Revision 0006, after 0005.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE scenario (
  scenario_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  type         text NOT NULL,
  title        text NOT NULL,
  description  text,
  spec         jsonb NOT NULL,                 -- assumptions; schema per type (plan 14)
  owner        text NOT NULL,
  access_class text NOT NULL DEFAULT 'internal'
               CHECK (access_class IN ('public','restricted','internal')),
  created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE scenario_run (
  scenario_run_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  scenario_id bigint NOT NULL REFERENCES scenario ON DELETE CASCADE,
  status      text NOT NULL DEFAULT 'queued'
              CHECK (status IN ('queued','running','done','failed','cancelled')),
  started_at  timestamptz,
  finished_at timestamptz,
  base_time   timestamptz NOT NULL,            -- the state of the world the run starts from
  code_commit text,
  error       text,
  summary     jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX scenario_run_scenario_ix ON scenario_run (scenario_id);

CREATE TABLE scenario_result (
  scenario_run_id bigint NOT NULL REFERENCES scenario_run ON DELETE CASCADE,
  indicator text NOT NULL,                     -- 'people_affected', 'assets_exposed', 'detour_minutes', 'cost_eur', ...
  entity_id bigint REFERENCES entity,
  ts        timestamptz,
  value     double precision,
  attrs     jsonb NOT NULL DEFAULT '{}',
  geom      geometry(Geometry, 4326)
);
CREATE INDEX scenario_result_run_ix ON scenario_result (scenario_run_id, indicator);

-- A forecast made inside a scenario goes with its run. Its values have no key (0003):
-- whoever deletes a scenario run deletes them from forecast_value first.
ALTER TABLE forecast_run ADD CONSTRAINT forecast_run_scenario_run_fk
  FOREIGN KEY (scenario_run_id) REFERENCES scenario_run ON DELETE CASCADE;
CREATE INDEX forecast_run_scenario_ix ON forecast_run (scenario_run_id) WHERE scenario_run_id IS NOT NULL;

CREATE TABLE job (
  job_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  queue        text NOT NULL,
  kind         text NOT NULL,
  payload      jsonb NOT NULL,
  status       text NOT NULL DEFAULT 'queued'
               CHECK (status IN ('queued','running','done','failed','cancelled')),
  priority     smallint NOT NULL DEFAULT 5,    -- smaller runs first
  run_after    timestamptz NOT NULL DEFAULT now(),
  attempts     smallint NOT NULL DEFAULT 0,
  max_attempts smallint NOT NULL DEFAULT 3,
  locked_by    text,
  locked_at    timestamptz,
  finished_at  timestamptz,
  error        text,
  result       jsonb,
  dedupe_key   text,
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX job_claim_ix ON job (queue, priority, job_id) WHERE status = 'queued';
CREATE UNIQUE INDEX job_dedupe_ix ON job (dedupe_key) WHERE status IN ('queued','running');
CREATE INDEX job_running_ix ON job (locked_at) WHERE status = 'running';

CREATE TABLE app_user (
  user_id       integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  login         text NOT NULL UNIQUE,
  name          text,
  email         text,
  org           text,
  role          text NOT NULL CHECK (role IN ('viewer','analyst','operator','admin')),
  password_hash text,
  oidc_sub      text UNIQUE,
  enabled       boolean NOT NULL DEFAULT true,
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE api_token (
  token_hash text PRIMARY KEY,
  user_id    integer NOT NULL REFERENCES app_user ON DELETE CASCADE,
  label      text,
  scopes     text[] NOT NULL DEFAULT '{}',
  expires_at timestamptz,
  last_used  timestamptz
);
CREATE INDEX api_token_user_ix ON api_token (user_id);

CREATE TABLE audit_log (
  at      timestamptz NOT NULL DEFAULT now(),
  user_id integer,                             -- no key: the log outlives the account
  action  text NOT NULL,
  object  text,
  detail  jsonb,
  ip      inet
);
CREATE INDEX audit_log_at_ix ON audit_log (at DESC);

CREATE TABLE dashboard (
  dashboard_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  slug         text NOT NULL UNIQUE,
  title_en     text,
  title_sl     text,
  audience     text,
  spec         jsonb NOT NULL,
  access_class text NOT NULL DEFAULT 'internal'
               CHECK (access_class IN ('public','restricted','internal')),
  updated_at   timestamptz NOT NULL DEFAULT now(),
  updated_by   text
);
"""

DOWN = """
DROP TABLE dashboard;
DROP TABLE audit_log;
DROP TABLE api_token;
DROP TABLE app_user;
DROP TABLE job;
DROP INDEX forecast_run_scenario_ix;
ALTER TABLE forecast_run DROP CONSTRAINT forecast_run_scenario_run_fk;
DROP TABLE scenario_result;
DROP TABLE scenario_run;
DROP TABLE scenario;
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(UP)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
