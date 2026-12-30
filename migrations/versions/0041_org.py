"""Portals of organisations: who, which municipalities, which pages (D-233).

What is in it comes from a file outside the repository, through ``python -m soca_fm.auth org set``.

Revision ID: 0041
Revises: 0040
"""

from alembic import op

from soca_fm.store import grants

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE org (
          org_id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          slug            text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9]([a-z0-9-]{0,58}[a-z0-9])?$'),
          title_en        text NOT NULL,
          title_sl        text NOT NULL,
          group_id        integer REFERENCES user_group ON DELETE SET NULL,  -- its members may open it; NULL: admins only
          municipality_id bigint NOT NULL REFERENCES entity (entity_id),
          neighbour_ids   bigint[] NOT NULL DEFAULT '{}',                    -- in the order to show
          dashboards      text[] NOT NULL DEFAULT '{}',
          modules         text[] NOT NULL DEFAULT '{}',
          emblem          bytea,
          emblem_type     text CHECK (emblem_type IN ('image/svg+xml', 'image/png')),
          emblem_alt_en   text,
          emblem_alt_sl   text,
          updated_at      timestamptz NOT NULL DEFAULT now(),
          CHECK (num_nonnulls(emblem, emblem_type, emblem_alt_en, emblem_alt_sl) IN (0, 4))
        );
        CREATE INDEX org_group_ix ON org (group_id)
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("DROP TABLE org")
