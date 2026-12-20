"""Who may do what: the application role reads and writes data, the read-only role reads what is not private.

Revision 0007, after 0006.

Every later revision that creates a table calls ``grants.apply`` again at its end; a test fails for
a table that nobody may read.
"""

from alembic import op

from soca_fm.store import grants

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    grants.apply(op.get_bind())


def downgrade() -> None:  # rights go with the tables that the earlier revisions drop
    pass
