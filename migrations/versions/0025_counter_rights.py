"""The application role may read the counters of ids, for the check that warns before one is used up.

Revision 0025, after 0024. Reading only: it cannot move or set them.
"""

from alembic import op

from soca_fm.store import grants

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    grants.apply(op.get_bind())


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        f"DO $do$ BEGIN IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{grants.APP_ROLE}') THEN "
        f"EXECUTE format('REVOKE SELECT ON ALL SEQUENCES IN SCHEMA %%I FROM {grants.APP_ROLE}', current_schema()); "
        "END IF; END $do$"
    )
