"""Doubled live 112 incidents of the first days go, two rows lose their place (D-025).

The live list names an incident only some polls later. Since 26 December 2026 the importer replaces the row
without a name; this does it once for the 71 older rows listed on 25 December 2026, and takes the place off
two rows whose incident was also listed as help to ill people. Both were approved by the user as exactly
these rows. If the database holds other rows than were listed, nothing is changed and the upgrade stops.
A database without any of them (new, or of tests) is left alone.

The rows cannot be made again by a downgrade; DEPLOYMENT.md 3.8 says how to take them from a nightly dump.

Revision ID: 0039
Revises: 0038
"""

from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

DOUBLED = (
    60, 1888929, 3735308, 3735355, 3766068, 4229281, 4229929, 4262155, 4262441, 4262751, 4264112, 4264779,
    4266748, 4267820, 4297142, 4299688, 4300928, 4302426, 4331506, 4335652, 4337406, 4365697, 4397287, 4398360,
    4399042, 4400885, 4403581, 4404646, 4434245, 4434943, 4435323, 4436736, 4437056, 4437447, 4438399, 4467039,
    4469355, 4469669, 4470392, 4471333, 4474769, 4476576, 4505834, 4526156, 4569139, 4569167, 4574790, 4634526,
    4648918, 4654636, 4726456, 4735952, 4736360, 4742293, 4742345, 4747527, 4778022, 4783328, 4783408, 4783752,
    4793862, 4799019, 4800143, 4800185, 4804929, 4843137, 4843519, 4848083, 4859230, 4863780, 4870295,
)  # fmt: skip
PLACED = (4263126, 4584781)

SQL = """
DO $$
DECLARE
  doubled bigint[] := ARRAY[{doubled}]::bigint[];
  placed  bigint[] := ARRAY[{placed}]::bigint[];
  found_doubled int;
  found_placed  int;
BEGIN
  CREATE TEMP TABLE _live ON COMMIT DROP AS
    SELECT e.event_id, e.type, e.t_start, e.geom, e.attrs->>'municipality' AS place,
           coalesce(e.attrs->>'subtype_name', '') AS name
      FROM event e JOIN source s USING (source_id)
     WHERE s.name = 'sos112' AND starts_with(e.ext_id, 'live:');
  IF NOT EXISTS (SELECT FROM _live WHERE event_id = ANY (doubled || placed)) THEN
    DROP TABLE _live;
    RETURN;
  END IF;

  -- without a name, and the same incident is there with one, at the same position where both have one
  SELECT count(*) INTO found_doubled FROM _live u
   WHERE u.event_id = ANY (doubled) AND u.name = '' AND EXISTS (
     SELECT FROM _live n
      WHERE n.t_start = u.t_start AND n.place IS NOT DISTINCT FROM u.place AND n.name <> ''
        AND (n.geom IS NULL OR u.geom IS NULL OR ST_Equals(n.geom, u.geom)));
  -- the importer may have taken the place away already: the row counts all the same
  SELECT count(*) INTO found_placed FROM _live p
   WHERE p.event_id = ANY (placed) AND EXISTS (
     SELECT FROM _live ill
      WHERE ill.t_start = p.t_start AND ill.place IS NOT DISTINCT FROM p.place
        AND ill.event_id <> p.event_id AND ill.type = 'intervention_medical');
  IF found_doubled <> {n_doubled} OR found_placed <> {n_placed} THEN
    RAISE EXCEPTION USING MESSAGE = 'nothing changed: ' || found_doubled || ' of {n_doubled} doubled rows and '
      || found_placed || ' of {n_placed} rows with a place are as listed';
  END IF;

  DELETE FROM event WHERE event_id = ANY (doubled);
  UPDATE event SET geom = NULL, geom_quality = 'unknown' WHERE event_id = ANY (placed);
  DROP TABLE _live;
END $$
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(
        SQL.format(
            doubled=", ".join(map(str, DOUBLED)),
            placed=", ".join(map(str, PLACED)),
            n_doubled=len(DOUBLED),
            n_placed=len(PLACED),
        )
    )


def downgrade() -> None:
    """Nothing: the rows are only in the dumps."""
