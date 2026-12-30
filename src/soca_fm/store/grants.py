"""Rights of the two roles that are not the owner. Idempotent: it looks at the tables that exist now.

    application role   SELECT, INSERT, UPDATE, DELETE on every table but those in OWNERS, where it
                       only reads; SELECT on the counters of ids; no DDL
    read-only role     SELECT on every table that is not in PRIVATE (Grafana, analysts)

The roles are those of the settings (``admin.ROLES``); where a role does not exist (a developer's
throw-away database) its part is skipped. The Alembic version table belongs to the owner alone.
"""

from __future__ import annotations

from typing import Any

APP_ROLE = "twin_app"
RO_ROLE = "twin_ro"
# accounts, tokens, who did what, and who is told about alerts
PRIVATE = (
    "app_user",
    "api_token",
    "audit_log",
    "subscription",
    "notification",
    "user_identity",
    "invitation",
    "user_session",
    "login_state",
    "source_grant",
    "user_group",
    "user_group_member",
    "dashboard_version",  # who saved what
    "road_break_run",
    "road_break",  # a list of weak points
    "org",  # who has a portal of their own
    "org_grant",
    "org_area",
    "org_part",
    "org_place",
    "org_event",
    "news",  # some of it is about things that are not public
    "news_seen",
    "assessment",  # words of operators, and who asked
    "problem_case",
    "chat_turn",  # what people asked
    "chat_use",
    "training_series",  # names and dates also of series that are not public
    "training_beside",
)
# written by the owner alone, on the machine itself: the application cannot send a message to everybody
OWNERS = ("news",)

_SQL = """
DO $do$
DECLARE
  s text := current_schema();
  t text;
  app boolean := EXISTS (SELECT FROM pg_roles WHERE rolname = '{app}');
  ro  boolean := EXISTS (SELECT FROM pg_roles WHERE rolname = '{ro}');
BEGIN
  IF app THEN EXECUTE format('GRANT USAGE ON SCHEMA %I TO {app}', s); END IF;
  IF ro  THEN EXECUTE format('GRANT USAGE ON SCHEMA %I TO {ro}', s); END IF;
  FOR t IN
    SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = s AND c.relkind IN ('r', 'p', 'v', 'm') AND c.relname <> 'alembic_version'
      AND pg_get_userbyid(c.relowner) = current_user
  LOOP
    IF app AND t = ANY ({owners}) THEN
      EXECUTE format('REVOKE ALL ON %I.%I FROM {app}', s, t);
      EXECUTE format('GRANT SELECT ON %I.%I TO {app}', s, t);
    ELSIF app THEN EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I.%I TO {app}', s, t);
    END IF;
    IF ro AND t = ANY ({private}) THEN EXECUTE format('REVOKE ALL ON %I.%I FROM {ro}', s, t);
    ELSIF ro THEN EXECUTE format('GRANT SELECT ON %I.%I TO {ro}', s, t);
    END IF;
  END LOOP;
  FOR t IN  -- to read how far a counter is, not to move it
    SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = s AND c.relkind = 'S' AND pg_get_userbyid(c.relowner) = current_user
  LOOP
    IF app THEN EXECUTE format('GRANT SELECT ON SEQUENCE %I.%I TO {app}', s, t); END IF;
  END LOOP;
END
$do$;
"""


def statement() -> str:
    private, owners = ("ARRAY[" + ", ".join(f"'{t}'" for t in names) + "]" for names in (PRIVATE, OWNERS))
    return _SQL.format(app=APP_ROLE, ro=RO_ROLE, private=private, owners=owners).replace("%", "%%")


def apply(bind: Any) -> None:
    """Grant on everything the current role owns in the current schema. ``bind``: a SQLAlchemy connection."""
    bind.exec_driver_sql(statement())
