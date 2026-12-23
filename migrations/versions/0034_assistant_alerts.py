"""The assistant can be asked about alerts too (D-203): one, or the group that stands on one line.

Revision ID: 0034
Revises: 0033
"""

from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.get_bind().exec_driver_sql("""
        ALTER TABLE assessment DROP CONSTRAINT assessment_about_check;
        ALTER TABLE assessment ADD CONSTRAINT assessment_about_check CHECK (about IN ('problem', 'state', 'alert'));
        ALTER TABLE assessment ADD COLUMN alert_ids bigint[];
        ALTER TABLE assessment ADD CONSTRAINT assessment_alerts_check CHECK ((about = 'alert') = (alert_ids IS NOT NULL));
        CREATE INDEX assessment_alerts_ix ON assessment USING gin (alert_ids) WHERE alert_ids IS NOT NULL
    """)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("""
        DELETE FROM assessment WHERE about = 'alert';
        DROP INDEX assessment_alerts_ix;
        ALTER TABLE assessment DROP CONSTRAINT assessment_alerts_check;
        ALTER TABLE assessment DROP COLUMN alert_ids;
        ALTER TABLE assessment DROP CONSTRAINT assessment_about_check;
        ALTER TABLE assessment ADD CONSTRAINT assessment_about_check CHECK (about IN ('problem', 'state'))
    """)
