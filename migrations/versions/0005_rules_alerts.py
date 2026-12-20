"""Rules, alerts with a life cycle, notifications, subscriptions.

Revision 0005, after 0004.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE rule (
  rule_id   integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  code      text NOT NULL UNIQUE,
  class     text NOT NULL CHECK (class IN ('system','data','hazard')),
  kind      text NOT NULL,                     -- threshold | forecast_exceedance | stale | flatline | spike | range | gap | custom
  level     text NOT NULL CHECK (level IN ('info','warning','alarm')),
  selector  jsonb NOT NULL,                    -- which series: {"quantity":"pm10","official":true,"sources":[...]}
  params    jsonb NOT NULL,                    -- value, period, persist, max_age_h, probability, ...
  label_en  text,
  label_sl  text,
  basis     text,
  basis_url text,
  enabled   boolean NOT NULL DEFAULT true      -- rules are switched off, never deleted: alerts point to them
);

CREATE TABLE alert (
  alert_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  rule_id    integer NOT NULL REFERENCES rule,
  class      text NOT NULL CHECK (class IN ('system','data','hazard')),
  level      text NOT NULL CHECK (level IN ('info','warning','alarm')),
  series_id  integer REFERENCES series,
  entity_id  bigint REFERENCES entity,
  subject    text NOT NULL,                    -- stable key of what the alert is about: 'series:1234', 'job:nap'
  state      text NOT NULL DEFAULT 'open' CHECK (state IN ('open','acknowledged','closed')),
  opened_at  timestamptz NOT NULL,             -- time of the data, not of the machine
  closed_at  timestamptz,
  ack_by     text,
  ack_at     timestamptz,
  ack_note   text,
  peak_value double precision,
  peak_ts    timestamptz,
  last_value double precision,
  last_ts    timestamptz,
  evidence   jsonb NOT NULL DEFAULT '{}',
  title      text NOT NULL,
  text       text
);
-- The guard against two evaluators opening the same alert:
CREATE UNIQUE INDEX alert_one_open ON alert (rule_id, subject) WHERE state <> 'closed';
CREATE INDEX alert_open_ix   ON alert (class, level) WHERE state <> 'closed';
CREATE INDEX alert_opened_ix ON alert (opened_at DESC);
CREATE INDEX alert_series_ix ON alert (series_id, opened_at DESC);
CREATE INDEX alert_entity_ix ON alert (entity_id, opened_at DESC);

CREATE TABLE notification (
  notification_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  alert_id  bigint NOT NULL REFERENCES alert,
  channel   text NOT NULL,
  recipient text NOT NULL,
  what      text NOT NULL,                     -- opened | escalated | reminder | closed
  sent_at   timestamptz,
  status    text NOT NULL DEFAULT 'pending',
  error     text
);
-- One notification per change of an alert and recipient; only reminders repeat.
CREATE UNIQUE INDEX notification_once ON notification (alert_id, what, channel, recipient) WHERE what <> 'reminder';
CREATE INDEX notification_pending_ix ON notification (notification_id) WHERE status = 'pending';

CREATE TABLE subscription (
  subscription_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  recipient text NOT NULL,
  channel   text NOT NULL,                     -- mail | webhook | sms
  filter    jsonb NOT NULL,                    -- classes, min level, region polygon id, quantities
  quiet     jsonb,
  enabled   boolean NOT NULL DEFAULT true
);
"""

DOWN = """
DROP TABLE subscription;
DROP TABLE notification;
DROP TABLE alert;
DROP TABLE rule;
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(UP)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
