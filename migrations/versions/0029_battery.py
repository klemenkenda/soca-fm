"""What a battery earns with the day-ahead price, as its job works it out (D-200).

Revision ID: 0029
Revises: 0028
"""

from alembic import op

from soca_fm.store import grants

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE battery_result (
          part        text PRIMARY KEY,                   -- 'about', or 'days:<grid>:<hours>'
          body        jsonb NOT NULL,
          computed_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("DROP TABLE battery_result")
