"""Series from satellites are judged by the week (D-219).

Revision ID: 0038
Revises: 0037
"""

from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.get_bind().exec_driver_sql("""
        ALTER TABLE training_series DROP CONSTRAINT training_series_step_check;
        ALTER TABLE training_series ADD CONSTRAINT training_series_step_check CHECK (step IN ('1h', '1d', '1w'))
    """)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("""
        DELETE FROM training_series WHERE step = '1w';
        ALTER TABLE training_series DROP CONSTRAINT training_series_step_check;
        ALTER TABLE training_series ADD CONSTRAINT training_series_step_check CHECK (step IN ('1h', '1d'))
    """)
