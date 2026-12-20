"""Events (plan 10): what the severity of each type means; the index the lists by source use.

Revision 0010, after 0009.
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE event_type ADD COLUMN severity_scale text;     -- what 0 to 4 mean for this type, in words
CREATE INDEX event_source_ix ON event (source_id, t_start DESC);
"""

DOWN = """
DROP INDEX event_source_ix;
ALTER TABLE event_type DROP COLUMN severity_scale;
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(UP)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
