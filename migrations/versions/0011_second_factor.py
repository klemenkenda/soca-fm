"""The second factor (plan 17 step 9): when a key was confirmed, the last code used, and which
sessions gave a code.

Revision 0011, after 0010. ``app_user.totp_secret`` exists since 0009.
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE app_user
  ADD COLUMN totp_confirmed timestamptz,   -- when the person first gave a code of this key; NULL: not enrolled
  ADD COLUMN totp_step bigint;             -- time step of the last accepted code: a code works once
ALTER TABLE user_session
  ADD COLUMN second_factor timestamptz;    -- when the code was given in this session; NULL: not given
"""

DOWN = """
ALTER TABLE user_session DROP COLUMN second_factor;
ALTER TABLE app_user DROP COLUMN totp_confirmed, DROP COLUMN totp_step;
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(UP)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
