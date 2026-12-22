"""Alerts on values that look wrong are a class of their own, apart from data that do not come (D-132).

Revision 0024, after 0023.

``values``: the rules that judge what a series says (``range``, ``flatline``, ``spike``, ``jump``, ``neighbour``).
``data`` keeps those that judge whether it says anything (``stale``, ``gap``). Rules and the alerts they opened,
past ones too, move together.
"""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

_CHECK = "ALTER TABLE {t} DROP CONSTRAINT {t}_class_check, ADD CONSTRAINT {t}_class_check CHECK (class IN ({c}))"


def upgrade() -> None:
    run = op.get_bind().exec_driver_sql
    for t in ("rule", "alert"):
        run(_CHECK.format(t=t, c="'system','data','values','hazard'"))
    run(
        "UPDATE rule SET class = 'values' "
        "WHERE class = 'data' AND kind IN ('range', 'flatline', 'spike', 'jump', 'neighbour')"
    )
    run("UPDATE alert a SET class = 'values' FROM rule r WHERE r.rule_id = a.rule_id AND r.class = 'values'")


def downgrade() -> None:
    run = op.get_bind().exec_driver_sql
    for t in ("rule", "alert"):
        run(f"UPDATE {t} SET class = 'data' WHERE class = 'values'")
        run(_CHECK.format(t=t, c="'system','data','hazard'"))
