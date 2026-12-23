"""Values that are not measured exactly get flags of their own (D-199). None of them hides a value.

Ids below 9 without a gap; nothing groups flags by number (``store/flags.py`` names them, ``masks`` says what is hidden).

Revision ID: 0028
Revises: 0027
"""

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.get_bind().exec_driver_sql("""
        INSERT INTO flag (flag_id, code, meaning, masks) VALUES
          (6, 'below_detection', 'below the limit of detection or quantification, which is the value', false),
          (7, 'fewer_than',      'counted: some were found, fewer than the value', false),
          (8, 'above_range',     'more than the value, the most the method can tell', false)
    """)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("""
        SET LOCAL timescaledb.max_tuples_decompressed_per_dml_transaction = 0;
        UPDATE obs SET flag = 9 WHERE flag IN (6, 7, 8);
        UPDATE series_latest SET flag = 9 WHERE flag IN (6, 7, 8);
        DELETE FROM flag WHERE flag_id IN (6, 7, 8);
    """)
