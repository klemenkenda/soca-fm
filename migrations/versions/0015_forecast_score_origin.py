"""Scores of back-tests beside the scores of live runs (plan 13, D-057).

Revision 0015, after 0014.

A model that starts today has no live scores yet, but years of history to be tested on. A back-test
may now keep its scores (never its forecasts) in ``forecast_score`` with ``origin = 'backtest'``, so
that the evaluation of a model over history can be shown beside its forecast. Live scores keep
``origin = 'live'``; the two are never added together.

The lead buckets for horizons beyond a week (169: 8 to 30 days, 721: beyond) are admitted too:
the daily groups on the archives reach them.
"""

from alembic import op

from soca_fm.store import grants

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE forecast_score
  ADD COLUMN origin text NOT NULL DEFAULT 'live' CHECK (origin IN ('live', 'backtest')),
  DROP CONSTRAINT forecast_score_pkey,
  ADD PRIMARY KEY (model_id, series_id, issue_date, lead_bucket, origin),
  DROP CONSTRAINT forecast_score_lead_bucket_check,
  ADD CONSTRAINT forecast_score_lead_bucket_check CHECK (lead_bucket IN (1, 7, 25, 49, 73, 169, 721));
CREATE INDEX forecast_score_series_ix ON forecast_score (series_id, origin);
"""

DOWN = """
DROP INDEX forecast_score_series_ix;
DELETE FROM forecast_score WHERE origin <> 'live' OR lead_bucket > 73;
ALTER TABLE forecast_score
  DROP CONSTRAINT forecast_score_pkey,
  ADD PRIMARY KEY (model_id, series_id, issue_date, lead_bucket),
  DROP COLUMN origin,
  DROP CONSTRAINT forecast_score_lead_bucket_check,
  ADD CONSTRAINT forecast_score_lead_bucket_check CHECK (lead_bucket IN (1, 7, 25, 49, 73));
"""


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(UP)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
