"""News: short messages of what is new on the site, and up to which one each account has read (D-190).

``news`` is written by the owner of the database alone, with ``python -m soca_fm.news`` on the machine
itself: the application reads it. ``news_seen`` is the application's.

Revision ID: 0026
Revises: 0025
"""

from alembic import op

from soca_fm.store import grants

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE news (
          news_id      integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          title_sl     text NOT NULL CHECK (length(title_sl) BETWEEN 1 AND 90),
          text_sl      text NOT NULL CHECK (length(text_sl) BETWEEN 1 AND 300),
          title_en     text NOT NULL CHECK (length(title_en) BETWEEN 1 AND 90),
          text_en      text NOT NULL CHECK (length(text_en) BETWEEN 1 AND 300),
          link         text NOT NULL CHECK (link ~ '^/' AND link !~ '^//'),   -- within the site
          dashboard    text,                              -- the slug of the link: its class is asked when read
          access_class text NOT NULL DEFAULT 'public' CHECK (access_class IN ('public', 'restricted', 'internal')),
          source_id    integer REFERENCES source,         -- with one, its grants decide
          least_role   text NOT NULL DEFAULT 'viewer' CHECK (least_role IN ('viewer', 'analyst', 'operator', 'admin')),
          sent_at      timestamptz NOT NULL DEFAULT now(),
          quiet        boolean NOT NULL DEFAULT false,    -- in the list, never counted as unread
          withdrawn_at timestamptz
        );
        CREATE INDEX news_sent_ix ON news (sent_at DESC) WHERE withdrawn_at IS NULL;
        CREATE TABLE news_seen (
          user_id integer PRIMARY KEY REFERENCES app_user ON DELETE CASCADE,
          seen_id integer NOT NULL,
          seen_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("DROP TABLE news_seen, news")
