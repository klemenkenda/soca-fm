"""The river network (plan 12 step 4): the segments of the hydrography register as a graph, and a
note of which file of a register is in the database.

Revision 0012, after 0011.

``river_edge`` is a table of its own and not ``entity``: 407 thousand segments, replaced whole
when a newer file of the register is imported. A watercourse with a name is an entity (type
``watercourse``) and its segments point to it.
"""

from alembic import op

from soca_fm.store import grants

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE register_import (                -- which file of a register the tables hold
  register    text PRIMARY KEY,               -- 'drsv_hidro:lines'
  file        text NOT NULL,                  -- its name under raw/<source>/files/
  rows        integer NOT NULL,
  imported_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE river_edge (
  edge_id     integer PRIMARY KEY,            -- running number within one import, not stable between imports
  ext_id      text NOT NULL,                  -- the register's identifier of the segment (HLINPV_ID)
  part        smallint NOT NULL DEFAULT 0,    -- a record of several lines gives several edges
  src_node    integer NOT NULL,               -- water flows from src_node to dst_node
  dst_node    integer NOT NULL,
  watercourse text NOT NULL,                  -- VODE_ID: '1' the Sava, '1-19683' the Ljubljanica
  name        text,                           -- as on the source map; NULL where it had none
  area        text,                           -- HMZ_ID, the hydrographic area
  kind        smallint NOT NULL,              -- 1 flowing water, 2 crossing, 3 reservoir, 4 link through standing water
  main        boolean NOT NULL,               -- false: a side branch
  virtual     boolean NOT NULL,               -- true: an assumed axis (through a lake, under ground)
  permanent   boolean NOT NULL,               -- false: runs dry at times
  width_class smallint,                       -- 2: 1-2 m, 3: 2-5, 4: 5-10, 5: 10-20, 6: 20-50, 7: 50-100, 8: over 100 m
  crossing    smallint,                       -- 1 aqueduct, 2 bridge, 3 culvert, 4 siphon, 5 covered, 6 barrier
  length_m    real NOT NULL,
  entity_id   bigint REFERENCES entity ON DELETE SET NULL,   -- the watercourse, where it has a name
  geom        geometry(LineString, 4326) NOT NULL,
  UNIQUE (ext_id, part)
);
CREATE INDEX river_edge_geom_gix ON river_edge USING gist (geom);
CREATE INDEX river_edge_src_ix ON river_edge (src_node);
CREATE INDEX river_edge_dst_ix ON river_edge (dst_node);
CREATE INDEX river_edge_watercourse_ix ON river_edge (watercourse);
CREATE INDEX river_edge_entity_ix ON river_edge (entity_id) WHERE entity_id IS NOT NULL;
"""

DOWN = """
DROP TABLE river_edge;
DROP TABLE register_import;
"""


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(UP)
    grants.apply(bind)  # the application writes the new tables, the read-only role reads them


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
