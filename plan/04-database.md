# 04 Database: PostgreSQL + TimescaleDB + PostGIS

**Phase 1.** The store everything else stands on. Depends on 01 (backup) and 02 (settings).

**Suggested model:** Sonnet for the migrations, the access layer and the tests (the DDL below is given in full). Opus for the installation and tuning on sentinel and for the backup and restore rehearsal. Have Fable or Opus review the schema once more against plans 05–14 before the first migration is applied to the real database: changing it later is the expensive part.

## State (2026-12-20)

Done and deployed (pull request #5), and the last check, the reboot, is met since 2026-12-21. What differs from the text below:

- **Where it runs.** In Docker on sentinel, not as a Windows service (owner's decision, PLAN.md O-2). The data is in a Docker volume, not in a folder on E: a folder on E: was measured about 80 times slower (D-027). The dumps go to E:.
- **The schema** was reviewed against plans 05–14 before the first migration; the changes are in D-028 and in the section "Schema review" below. **The migrations in `migrations/versions/` are the truth**; the DDL in this file is the design as first written.
- **How to operate it** is in DEPLOYMENT.md §3.8.

## Goal

A running, backed-up database with the full schema under migrations, a Python access layer and a test fixture. No data yet (plans 05 and 06 load it).

## Read first

- PLAN.md §3.2, §3.3; plan 00 §4 "Database"
- `src/soca_fm/semantics.csv`, `thresholds.csv` (column meanings)
- `docs/DECISIONS.md` D-003, D-004, D-005, D-016, D-021

## Installation on sentinel (interim host)

**As built (2026-12-20):** one container from `deploy/compose.dev.yml` with `deploy/compose.sentinel.yml` on top, started with `python -m soca_fm.store.admin compose up -d`: image `timescale/timescaledb-ha:pg17` (PostgreSQL 17.12, TimescaleDB 2.32.3, PostGIS 3.7.0; pgRouting is in the image for plan 12), port 5432 on `127.0.0.1` only, data in the Docker volume `soca-fm-twin_pgdata`, restart policy `unless-stopped`. Settings as in step 3, except `effective_cache_size = 64GB` (Docker's Linux machine has half of the memory) and `max_worker_processes = 32`. Roles, databases and passwords as in steps 4 and 5, made by `python -m soca_fm.store.admin secrets` and `… bootstrap`. Steps 1 and 2 below (the native service) were not carried out and stay here as the way back if Docker proves unfit.

*As first planned:* Docker Desktop and WSL stop when nobody is logged in, so the database runs as a **native Windows service**.

1. Install PostgreSQL 17 (EDB installer) with data directory `D:\pgdata\17` (SSD, 660 GB free), service account default, port 5432, **listen on `localhost` only**.
2. PostGIS through StackBuilder. TimescaleDB from its Windows release zip matching the PostgreSQL major version (run its `setup.exe`, which edits `shared_preload_libraries`).
   **Check first** that a TimescaleDB Windows build exists for the chosen PostgreSQL major version; if not, use the newest major version that has one. If none is usable, stop and use the fallback in §"Without TimescaleDB".
3. `postgresql.conf` (machine has 256 GB RAM, 16 threads, shares it with downloads and the GPU work): `shared_buffers = 16GB`, `effective_cache_size = 96GB`, `work_mem = 64MB`, `maintenance_work_mem = 2GB`, `max_wal_size = 16GB`, `wal_compression = on`, `random_page_cost = 1.1`, `timescaledb.max_background_workers = 8`, `max_worker_processes = 24`, `max_connections = 100`, `timezone = 'UTC'`, `log_min_duration_statement = 500ms`.
4. Roles and databases: database `twin`; roles `twin_owner` (migrations), `twin_app` (read/write data, no DDL), `twin_ro` (read only: Grafana, analysts). Passwords generated on the machine and stored in `configs\secrets.env` as `SOCA_FM_DATABASE_URL=postgresql://twin_app:…@localhost:5432/twin` (plus `…_OWNER_URL`, `…_RO_URL`). `pg_hba.conf`: `scram-sha-256`, local addresses only.
5. A second database `twin_test` owned by `twin_owner` for the test suite on sentinel. CI uses a service container (`timescale/timescaledb-ha:pg17`, which includes PostGIS).
6. Local development and the later production host use the same image through `deploy/compose.dev.yml` (database only). Document both in DEPLOYMENT.md.

## Schema

Managed by **Alembic** in `migrations/` with plain SQL in the revisions (`op.execute`), no ORM models. One revision per group below. Extensions: `timescaledb`, `postgis`, `pg_trgm`, `btree_gist`.

```sql
-- 0001 registry -----------------------------------------------------------------
CREATE TABLE source (
  source_id     smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name          text NOT NULL UNIQUE,          -- ingest NAME, e.g. 'arso_live'
  title         text NOT NULL,
  domain        text NOT NULL,                 -- hydro | aq | meteo | nwp | energy | mobility | safety | ...
  publisher     text, landing_url text,
  licence       text, licence_url text, attribution text,
  access_class  text NOT NULL DEFAULT 'restricted'   -- public | restricted | internal
                CHECK (access_class IN ('public','restricted','internal')),
  watch         text,                          -- licence condition still to settle (D-021)
  meta          jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE quantity (
  quantity_id   smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  code          text NOT NULL UNIQUE,          -- 'air_temperature', 'discharge', 'pm10', ...
  name_en       text NOT NULL, name_sl text,
  unit          text NOT NULL,                 -- canonical unit, UCUM-like: 'Cel', 'm3/s', 'ug/m3'
  setting       text,                          -- air | surface water | ground water | sea | road surface | power grid | ...
  valid_min     double precision, valid_max double precision,   -- plausible range for Slovenia
  meta          jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE entity_type (
  code text PRIMARY KEY, name_en text NOT NULL, name_sl text,
  geom_kind text NOT NULL CHECK (geom_kind IN ('point','line','polygon','any')),
  critical boolean NOT NULL DEFAULT false       -- counts as critical infrastructure
);

CREATE TABLE entity (
  entity_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  type          text NOT NULL REFERENCES entity_type,
  name          text NOT NULL,
  geom          geometry(Geometry, 4326),
  geom_quality  text NOT NULL DEFAULT 'exact'   -- exact | approximate | settlement | unknown
                CHECK (geom_quality IN ('exact','approximate','settlement','unknown')),
  elevation_m   real,
  parent_id     bigint REFERENCES entity,       -- administrative or structural parent
  valid_from    date, valid_to date,
  access_class  text NOT NULL DEFAULT 'public' CHECK (access_class IN ('public','restricted','internal')),
  attrs         jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX entity_geom_gix ON entity USING gist (geom);
CREATE INDEX entity_type_ix  ON entity (type);
CREATE INDEX entity_name_trgm ON entity USING gin (name gin_trgm_ops);

CREATE TABLE entity_xref (                     -- the same thing under its providers' identifiers
  entity_id bigint NOT NULL REFERENCES entity ON DELETE CASCADE,
  scheme    text NOT NULL,                     -- 'arso_hydro', 'arso_meteo', 'eea_sampling_point', 'nap_counter', 'osm', ...
  code      text NOT NULL,
  PRIMARY KEY (scheme, code)
);
CREATE INDEX entity_xref_entity_ix ON entity_xref (entity_id);

CREATE TABLE relation (
  src_id bigint NOT NULL REFERENCES entity ON DELETE CASCADE,
  dst_id bigint NOT NULL REFERENCES entity ON DELETE CASCADE,
  type   text NOT NULL,                        -- upstream_of | located_in | supplies | depends_on | connects | measures
  weight real, attrs jsonb NOT NULL DEFAULT '{}',
  source text,                                 -- where the relation comes from: 'derived:river_network', 'manual', ...
  PRIMARY KEY (src_id, dst_id, type)
);
CREATE INDEX relation_dst_ix ON relation (dst_id, type);

CREATE TABLE series (
  series_id   integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  key         text NOT NULL UNIQUE,            -- the string id used in the raw files, unchanged
  source_id   smallint NOT NULL REFERENCES source,
  entity_id   bigint REFERENCES entity,
  quantity_id smallint REFERENCES quantity,
  variable    text,                            -- the provider's variable token
  unit        text,                            -- unit the values are stored in
  statistic   text NOT NULL DEFAULT 'instant'  -- instant | mean | sum | min | max | count | median
              ,
  period      interval,                        -- averaging / sampling period; NULL = irregular
  time_label  text NOT NULL DEFAULT 'instant'  -- instant | period_start | period_end | local_day
              ,
  time_source text NOT NULL DEFAULT 'feed'     -- feed | fetch (machine clock)
              ,
  kind        text NOT NULL DEFAULT 'measured' -- measured | model | forecast | satellite | derived | statistic
              ,
  official    boolean NOT NULL DEFAULT false,  -- measurement by the responsible authority (may raise alerts)
  access_class text NOT NULL DEFAULT 'restricted' CHECK (access_class IN ('public','restricted','internal')),
  backend     text NOT NULL DEFAULT 'db' CHECK (backend IN ('db','lake','forecast')),
  first_ts    timestamptz, last_ts timestamptz, n_obs bigint,   -- maintained by the loader
  needs_review boolean NOT NULL DEFAULT false, -- auto-registered, not yet matched to quantity/entity
  meta        jsonb NOT NULL DEFAULT '{}'      -- everything else from series.jsonl, verbatim
);
CREATE INDEX series_entity_ix   ON series (entity_id);
CREATE INDEX series_source_ix   ON series (source_id);
CREATE INDEX series_quantity_ix ON series (quantity_id);
CREATE INDEX series_key_trgm    ON series USING gin (key gin_trgm_ops);

-- 0002 observations ---------------------------------------------------------------
CREATE TABLE flag (flag_id smallint PRIMARY KEY, code text NOT NULL UNIQUE, meaning text, masks boolean NOT NULL DEFAULT false);
-- seeded: 0 ok, 1 provisional, 2 suspect, 3 gap_filled, 4 invalid, 5 estimated, 9 other (provider's text kept in obs_flag_text)

CREATE TABLE obs (
  series_id integer     NOT NULL,
  ts        timestamptz NOT NULL,
  value     double precision,
  flag      smallint    NOT NULL DEFAULT 0,
  PRIMARY KEY (series_id, ts)
);
SELECT create_hypertable('obs', 'ts', chunk_time_interval => INTERVAL '3 months');           -- timescale
ALTER TABLE obs SET (timescaledb.compress, timescaledb.compress_segmentby = 'series_id',     -- timescale
                     timescaledb.compress_orderby = 'ts');
-- the compression POLICY is added by plan 06 after the backfill, not here.

CREATE TABLE series_latest (                   -- one row per series, kept by the loader
  series_id integer PRIMARY KEY REFERENCES series ON DELETE CASCADE,
  ts timestamptz NOT NULL, value double precision, flag smallint NOT NULL DEFAULT 0,
  prev_ts timestamptz, prev_value double precision,
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ingest_file (                     -- one row per bronze file the loader has seen
  file_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  path      text NOT NULL,                     -- relative to data/, forward slashes
  source_id smallint NOT NULL REFERENCES source,
  sha256    text, bytes bigint, mtime timestamptz,
  rows_read bigint, rows_loaded bigint, series_new integer,
  first_ts timestamptz, last_ts timestamptz,
  status    text NOT NULL CHECK (status IN ('loaded','skipped','failed','superseded')),
  error     text, host text,
  loaded_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (path, sha256)
);

-- 0003 forecasts --------------------------------------------------------------------
CREATE TABLE model (
  model_id smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name text NOT NULL, version text NOT NULL, kind text NOT NULL,   -- nwp | baseline | tsfm | hydrological | ...
  params jsonb NOT NULL DEFAULT '{}', UNIQUE (name, version)
);
CREATE TABLE forecast_run (
  run_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  model_id   smallint NOT NULL REFERENCES model,
  issue_time timestamptz NOT NULL,             -- when the forecast was issued (provider) or started (ours)
  scenario_run_id bigint,                      -- set when produced inside a scenario
  status     text NOT NULL DEFAULT 'done',
  inputs     jsonb NOT NULL DEFAULT '{}',      -- context window, covariate runs used, code commit
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (model_id, issue_time, scenario_run_id)
);
CREATE TABLE forecast_value (
  run_id    bigint      NOT NULL,
  series_id integer     NOT NULL,              -- the series being forecast
  valid_ts  timestamptz NOT NULL,
  q         smallint    NOT NULL,              -- quantile × 1000 (500 = median); -1 = deterministic value
  value     double precision,
  PRIMARY KEY (series_id, valid_ts, run_id, q)
);
SELECT create_hypertable('forecast_value', 'valid_ts', chunk_time_interval => INTERVAL '1 month');  -- timescale
CREATE INDEX forecast_value_run_ix ON forecast_value (run_id);

-- 0004 events -----------------------------------------------------------------------
CREATE TABLE event_type (code text PRIMARY KEY, name_en text NOT NULL, name_sl text, parent text REFERENCES event_type);
CREATE TABLE event (
  event_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  type       text NOT NULL REFERENCES event_type,
  source_id  smallint NOT NULL REFERENCES source,
  ext_id     text,                             -- provider's id; with source_id it makes upserts idempotent
  t_start    timestamptz NOT NULL, t_end timestamptz,
  geom       geometry(Geometry, 4326), geom_quality text NOT NULL DEFAULT 'exact',
  entity_id  bigint REFERENCES entity,         -- road segment, municipality, station ...
  severity   smallint,                         -- 0–4 on the type's own scale, documented per type
  magnitude  double precision,                 -- type-specific number: ML, casualties, units, cost in EUR
  access_class text NOT NULL DEFAULT 'restricted' CHECK (access_class IN ('public','restricted','internal')),
  attrs      jsonb NOT NULL DEFAULT '{}',
  first_seen timestamptz NOT NULL DEFAULT now(), last_seen timestamptz NOT NULL DEFAULT now(),
  UNIQUE (source_id, ext_id)
);
CREATE INDEX event_time_ix ON event (type, t_start DESC);
CREATE INDEX event_geom_gix ON event USING gist (geom);

-- 0005 rules and alerts -------------------------------------------------------------
CREATE TABLE rule (
  rule_id   integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  code      text NOT NULL UNIQUE,
  class     text NOT NULL CHECK (class IN ('system','data','hazard')),
  kind      text NOT NULL,                     -- threshold | forecast_exceedance | stale | flatline | spike | range | gap | custom
  level     text NOT NULL CHECK (level IN ('info','warning','alarm')),
  selector  jsonb NOT NULL,                    -- which series: {"quantity":"pm10","official":true,"sources":[...]}
  params    jsonb NOT NULL,                    -- value, period, persist, max_age_h, probability, ...
  label_en text, label_sl text, basis text, basis_url text,
  enabled   boolean NOT NULL DEFAULT true
);
CREATE TABLE alert (
  alert_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  rule_id   integer NOT NULL REFERENCES rule,
  class text NOT NULL, level text NOT NULL,
  series_id integer REFERENCES series, entity_id bigint REFERENCES entity,
  subject   text NOT NULL,                     -- stable key of what the alert is about, e.g. 'series:1234' or 'job:nap'
  state     text NOT NULL DEFAULT 'open' CHECK (state IN ('open','acknowledged','closed')),
  opened_at timestamptz NOT NULL, closed_at timestamptz,
  ack_by text, ack_at timestamptz, ack_note text,
  peak_value double precision, peak_ts timestamptz, last_value double precision, last_ts timestamptz,
  evidence  jsonb NOT NULL DEFAULT '{}',
  title text NOT NULL, text text
);
CREATE UNIQUE INDEX alert_one_open ON alert (rule_id, subject) WHERE state <> 'closed';
CREATE INDEX alert_open_ix ON alert (class, level) WHERE state <> 'closed';
CREATE TABLE notification (
  notification_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  alert_id bigint NOT NULL REFERENCES alert, channel text NOT NULL, recipient text NOT NULL,
  what text NOT NULL,                          -- opened | escalated | reminder | closed
  sent_at timestamptz, status text NOT NULL DEFAULT 'pending', error text
);
CREATE TABLE subscription (
  subscription_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  recipient text NOT NULL, channel text NOT NULL,     -- mail | webhook | sms
  filter jsonb NOT NULL,                              -- classes, min level, region polygon id, quantities
  quiet jsonb, enabled boolean NOT NULL DEFAULT true
);

-- 0006 scenarios, jobs, users --------------------------------------------------------
CREATE TABLE scenario (
  scenario_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  type text NOT NULL, title text NOT NULL, description text,
  spec jsonb NOT NULL,                         -- assumptions; schema per type (plan 14)
  owner text NOT NULL, access_class text NOT NULL DEFAULT 'internal',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE scenario_run (
  scenario_run_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  scenario_id bigint NOT NULL REFERENCES scenario ON DELETE CASCADE,
  status text NOT NULL DEFAULT 'queued', started_at timestamptz, finished_at timestamptz,
  base_time timestamptz NOT NULL,              -- the state of the world the run starts from
  code_commit text, error text, summary jsonb NOT NULL DEFAULT '{}'
);
CREATE TABLE scenario_result (
  scenario_run_id bigint NOT NULL REFERENCES scenario_run ON DELETE CASCADE,
  indicator text NOT NULL,                     -- 'people_affected', 'assets_exposed', 'detour_minutes', 'cost_eur', ...
  entity_id bigint REFERENCES entity, ts timestamptz,
  value double precision, attrs jsonb NOT NULL DEFAULT '{}', geom geometry(Geometry, 4326)
);
CREATE INDEX scenario_result_run_ix ON scenario_result (scenario_run_id, indicator);

CREATE TABLE job (
  job_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  queue text NOT NULL, kind text NOT NULL, payload jsonb NOT NULL,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed','cancelled')),
  priority smallint NOT NULL DEFAULT 5, run_after timestamptz NOT NULL DEFAULT now(),
  attempts smallint NOT NULL DEFAULT 0, max_attempts smallint NOT NULL DEFAULT 3,
  locked_by text, locked_at timestamptz, finished_at timestamptz, error text, result jsonb,
  dedupe_key text, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX job_claim_ix ON job (queue, priority, run_after) WHERE status = 'queued';
CREATE UNIQUE INDEX job_dedupe_ix ON job (dedupe_key) WHERE status IN ('queued','running');

CREATE TABLE app_user (user_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY, login text NOT NULL UNIQUE,
  name text, email text, org text, role text NOT NULL CHECK (role IN ('viewer','analyst','operator','admin')),
  password_hash text, oidc_sub text UNIQUE, enabled boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE api_token (token_hash text PRIMARY KEY, user_id integer NOT NULL REFERENCES app_user ON DELETE CASCADE,
  label text, scopes text[] NOT NULL DEFAULT '{}', expires_at timestamptz, last_used timestamptz);
CREATE TABLE audit_log (at timestamptz NOT NULL DEFAULT now(), user_id integer, action text NOT NULL, object text, detail jsonb, ip inet);
CREATE TABLE dashboard (dashboard_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY, slug text NOT NULL UNIQUE,
  title_en text, title_sl text, audience text, spec jsonb NOT NULL, access_class text NOT NULL DEFAULT 'internal',
  updated_at timestamptz NOT NULL DEFAULT now(), updated_by text);
```

Grants: `twin_app` gets `SELECT, INSERT, UPDATE, DELETE` on all tables; `twin_ro` gets `SELECT` on everything except `app_user`, `api_token`, `audit_log`, `subscription`, `notification`.

### Schema review (2026-12-20, before the first migration)

Read against plans 05–14. What was changed, and why (D-028):

| Change | Because |
|---|---|
| `forecast_run`: `UNIQUE NULLS NOT DISTINCT (model_id, issue_time, scenario_run_id)`; a foreign key to `scenario_run` (`ON DELETE CASCADE`) | With plain `UNIQUE`, two runs outside a scenario (`NULL`) never collide, so "idempotent on model and issue time" (plan 13) would not hold |
| `relation.access_class` added | Plan 12 writes `supplies` and `depends_on` as `internal`; there was no column for it |
| `event.ext_id NOT NULL` | `UNIQUE (source_id, ext_id)` is what makes a second import change nothing; a `NULL` id would slip through it (plan 10 already asks for a hash where the provider has no id) |
| `obs`, `forecast_value`: `create_default_indexes => false` | TimescaleDB would add an index on time alone to tables of 400 M rows that nothing reads by time alone |
| `forecast_value.q`: `CHECK (q = -1 OR q BETWEEN 1 AND 999)` | One spelling of quantiles (× 1000) for every writer |
| `series` fill factor 85, `series_latest` fill factor 70 | The loader rewrites `last_ts`, `n_obs` and the latest value at every poll; room on the page keeps these updates off the indexes |
| `job_claim_ix (queue, priority, job_id)` instead of `(queue, priority, run_after)` | The claim orders by priority and id; the index now gives that order |
| `notification`: unique on `(alert_id, what, channel, recipient)` except reminders | "Once per transition and recipient" (plan 11) guarded by the database, as `alert_one_open` guards alerts |
| `CHECK`s on `series.time_label`, `series.time_source`, `event.geom_quality`, `alert.class`, `alert.level`, `scenario.access_class`, `dashboard.access_class`, `scenario_run.status` | The plans fix these word lists; `statistic` and `kind` stay free text because the plans still add to them |
| Indexes: `entity (parent_id)`, `event (t_start)`, `event (entity_id)`, `alert (opened_at)`, `alert (series_id, opened_at)`, `alert (entity_id, opened_at)`, `ingest_file (source_id, loaded_at)`, `ingest_file (loaded_at)`, `scenario_run (scenario_id)`, `api_token (user_id)`, `audit_log (at)`, `job (locked_at)` while running | Queries named in plans 08, 10, 11, 12 and the queue's `reap_stale` |
| Flag 9 `other`: no `obs_flag_text` table | Plan 06 only counts unknown flag texts; the text stays in the bronze file |
| `flag.masks` is true for `invalid` only | A provider's "suspect" or "provisional" still shows; plan 05 owns the list. Continuous aggregates must repeat it as a literal (plan 06) |
| `bucket(interval, timestamptz)` exists from revision 0002 | The one place that calls `time_bucket` (see the fallback below) |
| No table names a schema; extensions are created `WITH SCHEMA public` | The same migrations build a throw-away schema: tests today, rule replays (plan 11) and back-tests (plan 13) later: `alembic -x schema=NAME upgrade head` |
| Grants are revision 0007, through `store/grants.py` | One list of private tables (`PRIVATE`); later revisions call it again, and a test fails for a table without rights |

Left as designed, after checking: the keys and column types of `obs` and `forecast_value` (the expensive part), 3-month and 1-month chunks (changeable later with `set_chunk_time_interval`; measure rows per chunk after the backfill), 4-byte `series_id`. Tables that later plans add themselves: `forecast_score` (13), `hazard_zone`, `building`, `pop_grid`, `road_edge`, `unit_cost` (12), sessions and grants per institution (17), dashboard history (15), `metrics` and `deployment` (18). Plan 11 needs a secret per webhook subscription and plan 14 an access class per scenario run: one `ALTER TABLE` each, in their own revisions.

### Without TimescaleDB (fallback)

`obs` and `forecast_value` become `PARTITION BY RANGE (ts)` with yearly partitions created by a small function called from the loader, plus a BRIN index on `ts`. No compression (expect about 60 GB instead of about 15 GB). Everything else is unchanged because no other code uses TimescaleDB functions directly: put `time_bucket` use behind one SQL function `bucket(interval, timestamptz)` that falls back to `date_bin`.

## Python access layer (`src/soca_fm/store/`)

*Built as described, plus:* `store/admin.py` (`python -m soca_fm.store.admin secrets | compose … | bootstrap | check`), `store/grants.py`, `store/queries/system.py`. Every function of `store/jobs.py` also takes `conn=` to take part in the caller's transaction.

- Driver: `psycopg[binary,pool]` version 3. New extra in `pyproject.toml`: `db = ["psycopg[binary,pool]>=3.2", "alembic>=1.13", "sqlalchemy>=2"]` (SQLAlchemy only because Alembic needs it).
- `store/db.py`: `pool()` (a `ConnectionPool` from settings, `min_size=1`, `max_size=10`), `connect()` context manager, `copy_rows(conn, table, columns, rows)` using `cursor.copy`, `fetch_df(sql, params)` returning a DataFrame through `cursor.fetchall` and column names (do not add a pandas-SQLAlchemy dependency for this).
- `store/jobs.py`: `enqueue(queue, kind, payload, dedupe_key=None, run_after=None)`, `claim(queue, worker)` (`UPDATE … WHERE job_id = (SELECT job_id FROM job WHERE queue=%s AND status='queued' AND run_after<=now() ORDER BY priority, job_id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *`), `finish`, `fail` (re-queues with back-off until `max_attempts`), `reap_stale(minutes)`.
- Queries live as functions in `store/queries/*.py`, each a parameterised SQL string. No query strings in `api/`.

## Tests

*Built as described; the tests are in `tests/test_schema.py` and `tests/test_store.py`. In CI's database job a missing database fails instead of skipping (`SOCA_FM_REQUIRE_DATABASE`).*

- `tests/conftest.py`: fixture `db` that skips when `SOCA_FM_TEST_DATABASE_URL` is unset, otherwise creates a schema with a random name, runs the migrations into it (`SET search_path`), yields a connection and drops the schema. Hypertable creation works inside a non-public schema.
- `tests/test_schema.py`: migrations apply from empty; downgrade to base and upgrade again; the partial unique index on `alert` rejects a second open alert for the same rule and subject; `job` claim returns each job to exactly one of two concurrent claimers.

## Backup

*Built as described (`jobs/backup.py`: `database`, `offsite_database`; `pg_dump` runs inside the container, setting `SOCA_FM_PG_DUMP`). Rehearsed on 2026-12-20 with 2 million rows in five chunks: dump 5.4 s (25.6 MB), restore into a new database 7.9 s, counts and sums identical, owner and rights intact. The steps are in DEPLOYMENT.md §3.8. The rehearsal used a database of its own instead of `twin_test`, which the tests use.*

Extend the backup service of plan 01: nightly `pg_dump -Fc -Z 6 twin` to `E:\Backup\soca-fm\db\twin-<date>.dump`, keep 14; weekly copy to atena. Rehearse `pg_restore` into `twin_test` once and time it. (The observations can also be rebuilt from bronze; alerts, scenarios, users and manual registry edits cannot.)

## Acceptance checks

- [x] `SELECT extname, extversion FROM pg_extension` lists `timescaledb`, `postgis`, `pg_trgm`. *(2026-12-20 on sentinel: timescaledb 2.32.3, postgis 3.7.0, pg_trgm 1.6, btree_gist 1.7.)*
- [x] `alembic upgrade head` on an empty database succeeds; `alembic downgrade base` too. *(2026-12-20: `twin` on sentinel is at revision 0007; up, down and up again run in the tests there (19 passed in 8 s) and in CI.)*
- [x] The service starts after a reboot without a login (covered by plan 01's reboot test if done after; otherwise restart the service and check). *(2026-12-21, by an unplanned one: sentinel went down without a clean shutdown between 06:57:58 and 07:04:50, for a cause not known. Windows started at 07:04:50, signed the account in by itself at 07:05:27, and Docker Desktop, set to start at sign-in, brought the container back at 07:06:27. After the unclean stop the database took connections again by itself; the loader wrote into it at 07:07:27, and what had waited in the outbox was loaded. No person was needed, but the sign-in is: without it the database stays down. Before, 2026-12-20: `docker stop` 0.9 s with a clean shutdown, ready 8 s after `docker start`.)*
- [x] `netstat` shows 5432 bound to 127.0.0.1 only. *(2026-12-20: `TCP 127.0.0.1:5432 … LISTENING`, nothing else on 5432.)*
- [x] CI runs the database tests against the service container. *(Job `database` in `.github/workflows/ci.yml`: bootstrap, migrations up, down and up, `tests/test_schema.py` and `tests/test_store.py` with skipping forbidden.)*
- [x] A dump exists on `E:` and a restore was rehearsed. *(2026-12-20: `E:\Backup\soca-fm\db\twin-2026-12-20.dump`; rehearsal under "Backup".)*
- [x] Scheduler has a `database` check: a failed `SELECT 1` opens a critical system alert. *(`supervisor.check_database`: asked once a minute, critical after three failures in a row. Tried on sentinel with the container stopped: "The database does not answer". Live since the supervisor reloaded at 06:12.)*
- [x] Definition of done (plan 00 §5): CI green on pull request #5; `jobs status` on sentinel and atena shows every service ok after the deployment; the scheduled `backup` run wrote the dump and sent the weekly copy to atena; decisions D-027 and D-028; DEPLOYMENT.md §3.8.

## Pitfalls

- Hypertables require the partition column in every unique index: keep `ts` / `valid_ts` in the primary keys as written.
- Do not add foreign keys from `obs` or `forecast_value` to `series`: they slow bulk loads and are not needed (the loader only writes ids it resolved).
- `series_id` is a 4-byte integer on purpose (row width); `entity_id` and `event_id` are 8-byte.
- Windows antivirus scanning `D:\pgdata` cripples PostgreSQL: add an exclusion (ask the owner; it is a machine setting). *(In Docker the data is inside Docker's disk image; whether the antivirus scans that file was not looked at. Check it if the backfill of plan 06 is slower than its first measurement suggests.)*
- **A Windows folder as the container's data folder is unusable**: about 80 times slower, and a restart ended in crash recovery (D-027). Use the Docker volume.
- On Windows name the database `127.0.0.1`, not `localhost`: every new connection to `localhost` first waits about two seconds for an address that nobody listens on.
- Never run migrations as part of application start. They are a deliberate deployment step: `alembic upgrade head` with the owner URL.

## Out of scope

Loading data (05, 06). Continuous aggregates (06). Tile functions (12, 15).
