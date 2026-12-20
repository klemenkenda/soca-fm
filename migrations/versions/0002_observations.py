"""Observations: flags, the obs hypertable, the latest value per series, the loader's file ledger.

Revision 0002, after 0001.
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE flag (
  flag_id smallint PRIMARY KEY,
  code    text NOT NULL UNIQUE,
  meaning text,
  masks   boolean NOT NULL DEFAULT false       -- true: readers leave the value out (the row stays)
);
-- Continuous aggregates cannot ask this table: plan 06 writes the masking ids into its views as a list.
-- Whoever changes "masks" must rebuild those views.
INSERT INTO flag (flag_id, code, meaning, masks) VALUES
  (0, 'ok',          'no remark from the provider', false),
  (1, 'provisional', 'not yet checked by the provider', false),
  (2, 'suspect',     'the provider or the connector doubts the value', false),
  (3, 'gap_filled',  'filled in by the provider, not measured', false),
  (4, 'invalid',     'marked as wrong by the provider', true),
  (5, 'estimated',   'estimated by the provider', false),
  (9, 'other',       'a remark outside this list; its text stays in the raw file', false);

-- No foreign key to series: it slows bulk loads, and the loader writes only ids it has resolved.
CREATE TABLE obs (
  series_id integer     NOT NULL,
  ts        timestamptz NOT NULL,
  value     double precision,
  flag      smallint    NOT NULL DEFAULT 0,
  PRIMARY KEY (series_id, ts)
);
SELECT create_hypertable('obs', 'ts', chunk_time_interval => INTERVAL '3 months',             -- timescale
                         create_default_indexes => false);                                   -- timescale
ALTER TABLE obs SET (timescaledb.compress, timescaledb.compress_segmentby = 'series_id',      -- timescale
                     timescaledb.compress_orderby = 'ts');                                   -- timescale
-- The compression POLICY is added by plan 06 after the backfill, not here.

-- Buckets of time behind one name, so that only this function knows about TimescaleDB.
CREATE FUNCTION bucket(width interval, ts timestamptz) RETURNS timestamptz
  LANGUAGE sql IMMUTABLE PARALLEL SAFE
  RETURN public.time_bucket(width, ts);                                                      -- timescale

CREATE TABLE series_latest (                   -- one row per series, kept by the loader
  series_id  integer PRIMARY KEY REFERENCES series ON DELETE CASCADE,
  ts         timestamptz NOT NULL,
  value      double precision,
  flag       smallint NOT NULL DEFAULT 0,
  prev_ts    timestamptz,
  prev_value double precision,
  updated_at timestamptz NOT NULL DEFAULT now()
) WITH (fillfactor = 70);                      -- every poll rewrites its rows: leave room on the page

CREATE TABLE ingest_file (                     -- one row per bronze file the loader has seen
  file_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  path        text NOT NULL,                   -- relative to data/, forward slashes
  source_id   smallint NOT NULL REFERENCES source,
  sha256      text,
  bytes       bigint,
  mtime       timestamptz,
  rows_read   bigint,
  rows_loaded bigint,
  series_new  integer,
  first_ts    timestamptz,
  last_ts     timestamptz,
  status      text NOT NULL CHECK (status IN ('loaded','skipped','failed','superseded')),
  error       text,
  host        text,
  loaded_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (path, sha256)
);
CREATE INDEX ingest_file_source_ix ON ingest_file (source_id, loaded_at DESC);
CREATE INDEX ingest_file_loaded_ix ON ingest_file (loaded_at DESC);
"""

DOWN = """
DROP TABLE ingest_file;
DROP TABLE series_latest;
DROP FUNCTION bucket(interval, timestamptz);
DROP TABLE obs;
DROP TABLE flag;
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(UP)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
