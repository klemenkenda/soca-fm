"""Passwords beside Google and GitHub, and groups of people that share grants (plan 17).

``app_user.password_hash`` was there from the start, unused. A grant of a source is now for one
person, for an institution, or for a group.

Revision ID: 0022
Revises: 0021
"""

from alembic import op

from soca_fm.store import grants

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        ALTER TABLE app_user ADD COLUMN password_set timestamptz;     -- when it was last chosen
        CREATE TABLE user_group (
          group_id    integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          name        text NOT NULL UNIQUE,
          description text,
          created_by  integer,
          created_at  timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE user_group_member (
          group_id integer NOT NULL REFERENCES user_group ON DELETE CASCADE,
          user_id  integer NOT NULL REFERENCES app_user ON DELETE CASCADE,
          added_by integer,
          added_at timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY (group_id, user_id)
        );
        CREATE INDEX user_group_member_user_ix ON user_group_member (user_id);
        ALTER TABLE source_grant
          ADD COLUMN group_id integer REFERENCES user_group ON DELETE CASCADE,
          DROP CONSTRAINT source_grant_check,
          ADD CONSTRAINT source_grant_one_holder CHECK (num_nonnulls(org, user_id, group_id) = 1);
        CREATE UNIQUE INDEX source_grant_group_ux ON source_grant (group_id, source_id) WHERE group_id IS NOT NULL
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("""
        DELETE FROM source_grant WHERE group_id IS NOT NULL;
        ALTER TABLE source_grant DROP COLUMN group_id;
        ALTER TABLE source_grant DROP CONSTRAINT IF EXISTS source_grant_one_holder;
        ALTER TABLE source_grant ADD CONSTRAINT source_grant_check CHECK ((org IS NULL) <> (user_id IS NULL));
        DROP TABLE user_group_member, user_group;
        ALTER TABLE app_user DROP COLUMN password_set
    """)
