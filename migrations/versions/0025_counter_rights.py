"""The application role may read the counters of ids, for the check that warns before one is used up.

Revision 0025, after 0024. This right and no other: SELECT on the sequences. It cannot move or set them.
"""

from alembic import op

from soca_fm.store.grants import APP_ROLE

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

_RUN = """
DO $do$ BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
    EXECUTE format('{what} SELECT ON ALL SEQUENCES IN SCHEMA %%I {to} {role}', current_schema());
  END IF;
END $do$
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(_RUN.format(role=APP_ROLE, what="GRANT", to="TO"))


def downgrade() -> None:
    op.get_bind().exec_driver_sql(_RUN.format(role=APP_ROLE, what="REVOKE", to="FROM"))
