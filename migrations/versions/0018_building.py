"""Buildings and what hazards reach (plan 12, B5 and step 12).

Revision 0018, after 0017. ``building`` is a table of its own, not entities: 1.2 million rows. It serves
sums only; a single building is not shown in a public view. It also repairs the pieces of ``hazard_zone``
that became invalid by their change to WGS 84.

Revision ID: 0018
Revises: 0017
"""

from __future__ import annotations

from alembic import op

from soca_fm.store import grants

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE building (
          building_id     bigint PRIMARY KEY,   -- the cadastre's EID
          geom            geometry(Point, 4326) NOT NULL,
          use             text NOT NULL,        -- the main use, a group of infra/buildings.py: residential, education, ...
          uses            smallint[] NOT NULL,  -- the cadastre's codes of all its parts
          area_m2         real,                 -- sum of its parts
          residential_m2  real NOT NULL,
          footprint_m2    real,
          floors          smallint,
          dwellings       smallint,
          built           smallint,             -- year
          municipality_id bigint REFERENCES entity ON DELETE SET NULL,
          people          real NOT NULL         -- estimate: the residents of its census cell by residential area
        );
        CREATE INDEX building_gix ON building USING gist (geom);
        CREATE INDEX building_municipality_ix ON building (municipality_id);

        CREATE TABLE exposure_static (
          hazard          text NOT NULL,
          scenario        text NOT NULL,
          level           smallint NOT NULL DEFAULT 0,
          municipality_id bigint NOT NULL REFERENCES entity ON DELETE CASCADE,
          subject         text NOT NULL CHECK (subject IN ('building', 'entity')),
          category        text NOT NULL,        -- the building's use, or the entity's type
          n               integer NOT NULL,     -- in the zones
          n_all           integer NOT NULL,     -- in the municipality
          people          real,                 -- buildings: estimated residents in the zones, NULL for entities
          people_all      real,
          area_m2         real,
          area_all_m2     real,
          refreshed_at    timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY (hazard, scenario, level, municipality_id, subject, category)
        );
        CREATE INDEX exposure_static_municipality_ix ON exposure_static (municipality_id);
        """
    )
    # pieces that touch themselves since they were turned into degrees: 2,064 of 433,609, together 78 m2 of change
    op.execute(
        "UPDATE hazard_zone SET geom = ST_Multi(ST_CollectionExtract(ST_MakeValid(geom, 'method=structure'), 3)) "
        "WHERE NOT ST_IsValid(geom)"
    )
    grants.apply(op.get_bind())


def downgrade() -> None:
    op.execute("DROP TABLE exposure_static; DROP TABLE building")
