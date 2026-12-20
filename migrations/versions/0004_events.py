"""Events: things that happen at a time and a place.

Revision 0004, after 0003.
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE event_type (
  code    text PRIMARY KEY,
  name_en text NOT NULL,
  name_sl text,
  parent  text REFERENCES event_type
);

CREATE TABLE event (
  event_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  type         text NOT NULL REFERENCES event_type,
  source_id    smallint NOT NULL REFERENCES source,
  ext_id       text NOT NULL,                  -- the provider's id, or a hash where it has none:
                                               -- with source_id it is what makes a second import change nothing
  t_start      timestamptz NOT NULL,
  t_end        timestamptz,
  geom         geometry(Geometry, 4326),
  geom_quality text NOT NULL DEFAULT 'exact'
               CHECK (geom_quality IN ('exact','approximate','settlement','unknown')),
  entity_id    bigint REFERENCES entity,       -- road segment, municipality, station ...
  severity     smallint,                       -- 0 to 4 on the type's own scale, documented per type
  magnitude    double precision,               -- type-specific number: ML, casualties, units, cost in EUR
  access_class text NOT NULL DEFAULT 'restricted'
               CHECK (access_class IN ('public','restricted','internal')),
  attrs        jsonb NOT NULL DEFAULT '{}',
  first_seen   timestamptz NOT NULL DEFAULT now(),
  last_seen    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (source_id, ext_id)
);
CREATE INDEX event_time_ix   ON event (type, t_start DESC);
CREATE INDEX event_start_ix  ON event (t_start DESC);
CREATE INDEX event_entity_ix ON event (entity_id);
CREATE INDEX event_geom_gix  ON event USING gist (geom);
"""

DOWN = """
DROP TABLE event;
DROP TABLE event_type;
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(UP)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
