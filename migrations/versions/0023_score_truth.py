"""What was measured, beside the errors of a forecast: its mean and spread (plan 13 and 15, D-100).

Revision 0023, after 0022.

``rmse`` alone does not say whether a forecast is good: 3 m3/s is much for a brook and nothing for
the Sava. With the mean and the variance of the measured values of the same cells, R2 and the error
in percent of the mean follow for any set of rows. Rows written before have none until
``python -m soca_fm.forecast measured`` fills them.
"""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.get_bind().exec_driver_sql("ALTER TABLE forecast_score ADD COLUMN y_mean float8, ADD COLUMN y_var float8")


def downgrade() -> None:
    op.get_bind().exec_driver_sql("ALTER TABLE forecast_score DROP COLUMN y_mean, DROP COLUMN y_var")
