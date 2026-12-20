"""Registry: sources, quantities, entities and their relations, series.

Revision 0001, the first.
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# Extensions always go to "public", also when the tables are built in another schema.
# For an extension that exists this is a notice, so a role that may not create them can still migrate.
EXTENSIONS = """
CREATE EXTENSION IF NOT EXISTS timescaledb WITH SCHEMA public;                                -- timescale
CREATE EXTENSION IF NOT EXISTS postgis     WITH SCHEMA public;
CREATE EXTENSION IF NOT EXISTS pg_trgm     WITH SCHEMA public;
CREATE EXTENSION IF NOT EXISTS btree_gist  WITH SCHEMA public;
"""

UP = """
CREATE TABLE source (
  source_id     smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name          text NOT NULL UNIQUE,          -- ingest NAME, e.g. 'arso_live'
  title         text NOT NULL,
  domain        text NOT NULL,                 -- hydro | aq | meteo | nwp | energy | mobility | safety | ...
  publisher     text,
  landing_url   text,
  licence       text,
  licence_url   text,
  attribution   text,
  access_class  text NOT NULL DEFAULT 'restricted'
                CHECK (access_class IN ('public','restricted','internal')),
  watch         text,                          -- licence condition still to settle (D-021)
  meta          jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE quantity (
  quantity_id   smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  code          text NOT NULL UNIQUE,          -- 'air_temperature', 'discharge', 'pm10', ...
  name_en       text NOT NULL,
  name_sl       text,
  unit          text NOT NULL,                 -- canonical unit, UCUM-like: 'Cel', 'm3/s', 'ug/m3'
  setting       text,                          -- air | surface water | ground water | sea | road surface | ...
  valid_min     double precision,              -- plausible range for Slovenia
  valid_max     double precision,
  meta          jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE entity_type (
  code      text PRIMARY KEY,
  name_en   text NOT NULL,
  name_sl   text,
  geom_kind text NOT NULL CHECK (geom_kind IN ('point','line','polygon','any')),
  critical  boolean NOT NULL DEFAULT false     -- counts as critical infrastructure
);

CREATE TABLE entity (
  entity_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  type          text NOT NULL REFERENCES entity_type,
  name          text NOT NULL,
  geom          geometry(Geometry, 4326),
  geom_quality  text NOT NULL DEFAULT 'exact'
                CHECK (geom_quality IN ('exact','approximate','settlement','unknown')),
  elevation_m   real,
  parent_id     bigint REFERENCES entity,      -- administrative or structural parent
  valid_from    date,
  valid_to      date,
  access_class  text NOT NULL DEFAULT 'public'
                CHECK (access_class IN ('public','restricted','internal')),
  attrs         jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX entity_geom_gix   ON entity USING gist (geom);
CREATE INDEX entity_type_ix    ON entity (type);
CREATE INDEX entity_parent_ix  ON entity (parent_id);
CREATE INDEX entity_name_trgm  ON entity USING gin (name gin_trgm_ops);

CREATE TABLE entity_xref (                     -- the same thing under its providers' identifiers
  entity_id bigint NOT NULL REFERENCES entity ON DELETE CASCADE,
  scheme    text NOT NULL,                     -- 'arso_hydro', 'arso_meteo', 'eea_sampling_point', 'osm', ...
  code      text NOT NULL,
  PRIMARY KEY (scheme, code)
);
CREATE INDEX entity_xref_entity_ix ON entity_xref (entity_id);

CREATE TABLE relation (
  src_id bigint NOT NULL REFERENCES entity ON DELETE CASCADE,
  dst_id bigint NOT NULL REFERENCES entity ON DELETE CASCADE,
  type   text NOT NULL,                        -- upstream_of | located_in | supplies | depends_on | connects | measures
  weight real,
  attrs  jsonb NOT NULL DEFAULT '{}',          -- attrs.confidence: declared | derived | assumed
  source text,                                 -- where the relation comes from: 'derived:river_network', 'manual'
  access_class text NOT NULL DEFAULT 'public'  -- supplies and depends_on are written as 'internal'
         CHECK (access_class IN ('public','restricted','internal')),
  PRIMARY KEY (src_id, dst_id, type)
);
CREATE INDEX relation_dst_ix ON relation (dst_id, type);

CREATE TABLE series (
  series_id    integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  key          text NOT NULL UNIQUE,           -- the string id used in the raw files, unchanged
  source_id    smallint NOT NULL REFERENCES source,
  entity_id    bigint REFERENCES entity,
  quantity_id  smallint REFERENCES quantity,
  variable     text,                           -- the provider's variable token
  unit         text,                           -- unit the values are stored in
  statistic    text NOT NULL DEFAULT 'instant',  -- instant | mean | sum | min | max | count | median
  period       interval,                       -- averaging or sampling period; NULL = irregular
  time_label   text NOT NULL DEFAULT 'instant'
               CHECK (time_label IN ('instant','period_start','period_end','local_day')),
  time_source  text NOT NULL DEFAULT 'feed'    -- fetch: the collecting machine's clock
               CHECK (time_source IN ('feed','fetch')),
  kind         text NOT NULL DEFAULT 'measured',  -- measured | model | forecast | satellite | derived | statistic
  official     boolean NOT NULL DEFAULT false, -- measurement by the responsible authority (may raise alerts)
  access_class text NOT NULL DEFAULT 'restricted'
               CHECK (access_class IN ('public','restricted','internal')),
  backend      text NOT NULL DEFAULT 'db' CHECK (backend IN ('db','lake','forecast')),
  first_ts     timestamptz,                    -- first_ts, last_ts, n_obs: kept by the loader
  last_ts      timestamptz,
  n_obs        bigint,
  needs_review boolean NOT NULL DEFAULT false, -- registered automatically, not yet matched
  meta         jsonb NOT NULL DEFAULT '{}'     -- everything else from series.jsonl, verbatim
) WITH (fillfactor = 85);                      -- the loader updates last_ts and n_obs all the time
CREATE INDEX series_entity_ix   ON series (entity_id);
CREATE INDEX series_source_ix   ON series (source_id);
CREATE INDEX series_quantity_ix ON series (quantity_id);
CREATE INDEX series_key_trgm    ON series USING gin (key gin_trgm_ops);
"""

DOWN = """
DROP TABLE series;
DROP TABLE relation;
DROP TABLE entity_xref;
DROP TABLE entity;
DROP TABLE entity_type;
DROP TABLE quantity;
DROP TABLE source;
"""


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(EXTENSIONS)
    bind.exec_driver_sql(UP)


def downgrade() -> None:  # the extensions stay: other schemas of this database may use them
    op.get_bind().exec_driver_sql(DOWN)
