"""The helper on the pages (D-205): conversations, kept for days, and what they cost, kept for a year without words.

Revision ID: 0036
Revises: 0034
"""

from alembic import op

from soca_fm.store import grants

revision = "0036"
down_revision = "0034"  # 0035 is on another branch: whoever comes second puts it here
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE chat_turn (
          turn_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          user_id    integer NOT NULL REFERENCES app_user (user_id) ON DELETE CASCADE,
          after_id   bigint REFERENCES chat_turn ON DELETE SET NULL,  -- the question it goes on from
          question   text NOT NULL,
          lang       text NOT NULL CHECK (lang IN ('en', 'sl')),   -- of the page
          page       text,                                         -- path of the page it was asked on
          full_role  boolean NOT NULL,                             -- false: the second factor was still awaited
          state      text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'working', 'done', 'failed')),
          step       text CHECK (step IN ('find', 'read', 'compute', 'write')),
          error      text,
          outcome    text CHECK (outcome IN ('answer', 'refused', 'nothing')),
          written_by text CHECK (written_by IN ('model', 'server')),
          why        text,                                         -- why the server wrote it, or refused
          text       text,
          blocks     jsonb NOT NULL DEFAULT '[]',
          suggestions jsonb NOT NULL DEFAULT '[]',
          calls      jsonb NOT NULL DEFAULT '[]',                  -- the tools chosen, for the next question
          sent       text,                                         -- exactly what left, for the person who asked
          asked_at   timestamptz NOT NULL DEFAULT now(),
          made_at    timestamptz
        );
        CREATE INDEX chat_turn_user_ix ON chat_turn (user_id, turn_id);
        CREATE INDEX chat_turn_after_ix ON chat_turn (after_id);
        CREATE INDEX chat_turn_waiting_ix ON chat_turn (turn_id) WHERE state IN ('queued', 'working');

        CREATE TABLE chat_use (                                    -- one row for a question; outlives its words
          use_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          turn_id    bigint,                                       -- no reference: the turn may be deleted
          user_id    integer REFERENCES app_user (user_id) ON DELETE SET NULL,  -- for the limit of a day
          at         timestamptz NOT NULL DEFAULT now(),
          model      text,
          rounds     smallint NOT NULL DEFAULT 0,
          tokens_in  integer NOT NULL DEFAULT 0,
          tokens_out integer NOT NULL DEFAULT 0,
          cost       numeric(12, 6) NOT NULL DEFAULT 0,            -- USD; while a request is out, the most it can cost
          outcome    text,
          seconds    real
        );
        CREATE INDEX chat_use_at_ix ON chat_use (at);
        CREATE UNIQUE INDEX chat_use_turn_ix ON chat_use (turn_id)
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("DROP TABLE chat_use; DROP TABLE chat_turn")
