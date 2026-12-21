"""The last versions of every dashboard (plan 15 step 21).

Revision 0018, after 0017.

``dashboard.version`` counts the saves; whoever saves says which version was edited, so that two
people do not overwrite each other. ``dashboard_version`` keeps what was saved, the last 20 a
dashboard (``store.queries.dashboards`` deletes the older ones).
"""

from alembic import op

from soca_fm.store import grants

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE dashboard ADD COLUMN version integer NOT NULL DEFAULT 1;
CREATE TABLE dashboard_version (
  dashboard_id integer NOT NULL REFERENCES dashboard ON DELETE CASCADE,
  version      integer NOT NULL,
  title_en     text,
  title_sl     text,
  spec         jsonb NOT NULL,
  saved_at     timestamptz NOT NULL DEFAULT now(),
  saved_by     text,
  PRIMARY KEY (dashboard_id, version)
);
"""

DOWN = """
DROP TABLE dashboard_version;
ALTER TABLE dashboard DROP COLUMN version;
"""


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(UP)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
