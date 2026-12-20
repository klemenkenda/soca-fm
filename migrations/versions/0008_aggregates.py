"""Hourly and daily aggregates of obs for charts, kept up to date by TimescaleDB (plan 06).

Revision 0008, after 0007.

A continuous aggregate cannot ask the table ``flag`` which flags hide a value, so the list is
written into the views: ``NOT IN (4)`` is ``soca_fm.store.flags.MASKING`` (a test compares them).
Whoever changes ``flag.masks`` writes a revision that drops and rebuilds these views.

The views start empty and their policies keep only the recent past fresh (three days of hours,
thirty days of days). History is filled once, after the backfill and the compression:
``python -m soca_fm.store.maintenance aggregates``. Both read the newest buckets from ``obs``
itself (``materialized_only = false``), so a chart never waits for the next refresh.

Without TimescaleDB the two views would be plain materialized views refreshed by a job.
"""

from alembic import op

from soca_fm.store import grants

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_VIEW = """
CREATE MATERIALIZED VIEW {name}                                                             -- timescale
  WITH (timescaledb.continuous, timescaledb.materialized_only = false) AS                    -- timescale
SELECT series_id, public.time_bucket(INTERVAL '{width}', ts) AS ts,                          -- timescale
       avg(value) AS mean, min(value) AS min, max(value) AS max, count(value) AS n
  FROM obs WHERE flag NOT IN (4)
 GROUP BY 1, 2 WITH NO DATA;
"""

UP = (
    _VIEW.format(name="obs_1h", width="1 hour")
    + _VIEW.format(name="obs_1d", width="1 day")
    + """
-- The first refresh waits ten minutes: a job that starts at once can meet the DROP of a schema that
-- lived for seconds (the tests, a downgrade right after an upgrade) and fail it.
SELECT public.add_continuous_aggregate_policy('obs_1h', start_offset => INTERVAL '3 days',   -- timescale
       end_offset => INTERVAL '1 hour', schedule_interval => INTERVAL '15 minutes',          -- timescale
       initial_start => now() + INTERVAL '10 minutes');                                      -- timescale
SELECT public.add_continuous_aggregate_policy('obs_1d', start_offset => INTERVAL '30 days',  -- timescale
       end_offset => INTERVAL '1 day', schedule_interval => INTERVAL '1 hour',               -- timescale
       initial_start => now() + INTERVAL '10 minutes');                                      -- timescale
"""
)

DOWN = """
SELECT public.remove_continuous_aggregate_policy('obs_1d', if_exists => true);               -- timescale
SELECT public.remove_continuous_aggregate_policy('obs_1h', if_exists => true);               -- timescale
DROP MATERIALIZED VIEW obs_1d;
DROP MATERIALIZED VIEW obs_1h;
"""


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(UP)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
