"""The kind of each message of news: a dashboard, a source of data, a fix or a feature (D-190).

The messages sent before get theirs from the page they lead to.

Revision ID: 0027
Revises: 0026
"""

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.get_bind().exec_driver_sql("""
        ALTER TABLE news ADD COLUMN kind text CHECK (kind IN ('dashboard', 'source', 'fix', 'feature'));
        UPDATE news SET kind = CASE WHEN link ~ '^/dashboards/[^/?#]' THEN 'dashboard'
                                    WHEN link ~ '^/catalogue/sources/[^/?#]' THEN 'source'
                                    ELSE 'feature' END;
        ALTER TABLE news ALTER COLUMN kind SET NOT NULL
    """)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("ALTER TABLE news DROP COLUMN kind")
