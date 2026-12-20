"""Scores of the stored forecasts against what happened (plan 13 step 13).

Revision 0013, after 0011. (0012 is taken by a migration of plan 12 that was not merged when this
was written: whichever of the two is merged second names the other as its ``down_revision``.)

One row per model, series, day of issue and bucket of lead time. Every metric of a row is made
from the ``n`` cells for which the reference model (seasonal naive) gave a forecast too;
``mae_ref`` and ``pinball_ref`` are the reference's errors on exactly those cells, so that skill
(1 - mae / mae_ref) compares like with like. ``n_all`` counts all scored cells of the model.
"""

from alembic import op

from soca_fm.store import grants

revision = "0013"
down_revision = "0011"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE forecast_score (
  model_id     smallint NOT NULL REFERENCES model,
  series_id    integer  NOT NULL,
  issue_date   date     NOT NULL,              -- UTC day of the issue time
  lead_bucket  smallint NOT NULL               -- first hour of the bucket: 1 (1-6 h), 7 (7-24), 25 (25-48), 49 (49-72), 73 (beyond)
               CHECK (lead_bucket IN (1, 7, 25, 49, 73)),
  target_group text     NOT NULL,
  n            integer  NOT NULL,              -- cells scored together with the reference
  n_all        integer  NOT NULL,              -- cells of this model that have an observation
  mae          double precision,               -- of the median
  rmse         double precision,
  pinball_avg  double precision,               -- mean pinball loss over the stored quantiles
  crps_approx  double precision,               -- 2 x pinball integrated over the quantile levels
  coverage_80  double precision,               -- share of observations between the quantiles 0.1 and 0.9
  mae_ref      double precision,               -- the reference model on the same cells
  pinball_ref  double precision,
  scored_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (model_id, series_id, issue_date, lead_bucket)
);
CREATE INDEX forecast_score_group_ix ON forecast_score (target_group, issue_date);
"""

DOWN = "DROP TABLE forecast_score;"


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(UP)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
