"""The evaporation series of ``modis_ornl`` goes: it never held a value.

All its 830 numbers were NASA's code for "no value". Its files in ``data/raw`` and ``data/lake`` must be gone
first, or the job ``lake`` registers the series again (DEPLOYMENT.md 3.9). The source, its connector and the
record of the download stay. If the database holds values of it, nothing is changed and the upgrade stops.

Revision ID: 0040
Revises: 0039
"""

from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.get_bind().exec_driver_sql("""
        DO $$
        DECLARE
          gone int := (SELECT s.series_id FROM series s JOIN source USING (source_id)
                        WHERE s.key = 'modis:MOD16A2GF:ljubljana:ET_500m' AND source.name = 'modis_ornl');
        BEGIN
          IF gone IS NULL THEN
            RETURN;
          END IF;
          IF EXISTS (SELECT FROM obs WHERE series_id = gone) THEN
            RAISE EXCEPTION 'nothing changed: the evaporation series of modis_ornl has values in obs';
          END IF;
          DELETE FROM series WHERE series_id = gone;
        END $$
    """)


def downgrade() -> None:
    """Nothing: the series held no value, and the job ``lake`` registers it if its file comes back."""
