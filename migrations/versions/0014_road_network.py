"""The road network (plan 12 step 5): the road lines of the GURS cadastre of public infrastructure
as a graph.

Revision 0014, after 0013.

``road_edge`` is a table of its own and not ``entity``, like ``river_edge``: 160 thousand lines,
replaced whole when a newer file of the cadastre is imported. Bridges and tunnels are entities.
"""

from alembic import op

from soca_fm.store import grants

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE road_edge (
  edge_id     integer PRIMARY KEY,            -- running number within one import, not stable between imports
  ext_id      text NOT NULL,                  -- the cadastre's identifier of the line (EID_LINIJA)
  part        smallint NOT NULL DEFAULT 0,    -- a line of several parts gives several edges
  src_node    integer NOT NULL,               -- the two ends; a road is not directed here
  dst_node    integer NOT NULL,
  class       smallint NOT NULL,              -- the cadastre's code: 1 motorway, 2 expressway, 3-4 main, 5-7 regional,
                                              -- 8 tourist, 9 local, 10 public path, 11-13 urban, 14+ cycle, forest, paths
  public_road boolean NOT NULL,               -- class 1 to 13: a categorised public road
  section     text,                           -- the section's number (GJI_ATR4_ID)
  name        text,                           -- the section's name as reported (OPIS)
  length_m    real NOT NULL,
  geom        geometry(LineString, 4326) NOT NULL,
  UNIQUE (ext_id, part)
);
CREATE INDEX road_edge_geom_gix ON road_edge USING gist (geom);
CREATE INDEX road_edge_src_ix ON road_edge (src_node);
CREATE INDEX road_edge_dst_ix ON road_edge (dst_node);
CREATE INDEX road_edge_class_ix ON road_edge (class);
"""

DOWN = """
DROP TABLE road_edge;
"""


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(UP)
    grants.apply(bind)  # the application writes the new table, the read-only role reads it


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
