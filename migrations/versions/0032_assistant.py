"""The assistant that assesses problems (D-203): what was asked and answered, past cases, and the replay.

Revision ID: 0032
Revises: 0031
"""

from alembic import op

from soca_fm.store import grants

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("""
        CREATE TABLE problem_case (
          case_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          origin    text NOT NULL CHECK (origin IN ('scheduler', 'run', 'alert', 'lesson')),
          ref       text NOT NULL,                     -- what it was made from; the same is not taken twice
          machine   text,                              -- sentinel | atena; NULL: a lesson or an alert
          key       text,                              -- of the scheduler's problem
          kind      text NOT NULL,                     -- the part of the key before ':', 'run', or the code of the rule
          job       text,
          source    text,
          level     text,
          opened_at timestamptz NOT NULL,
          closed_at timestamptz,                       -- NULL: still open, or a lesson
          title     text NOT NULL,                     -- cleaned: may leave the server
          error     text,                              -- cleaned; of a source that is not public only its kind
          error_first text,                            -- as at the beginning, for the replay; NULL: not known
          ended     text NOT NULL DEFAULT 'unknown' CHECK (ended IN ('by_itself', 'by_hand', 'unknown')),
          really    text,                              -- lessons: the cause and what helped
          words     tsvector GENERATED ALWAYS AS (
                      to_tsvector('simple', title || ' ' || coalesce(error, '') || ' ' || coalesce(really, ''))) STORED,
          UNIQUE (origin, ref)
        );
        CREATE INDEX problem_case_kind_ix ON problem_case (kind, job);

        CREATE TABLE assessment (
          assessment_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          about       text NOT NULL CHECK (about IN ('problem', 'state')),
          machine     text,
          key         text,
          since       timestamptz,
          fingerprint text NOT NULL,                   -- the same: nothing has changed, nothing is asked again
          facts       jsonb NOT NULL,                  -- of the problems, from the list of allowed fields
          covers      jsonb NOT NULL DEFAULT '[]',     -- [{machine, key, title}], for our own page
          state       text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'thinking', 'done', 'failed')),
          error       text,
          for_mail    boolean NOT NULL DEFAULT false,
          asked_by    integer REFERENCES app_user (user_id) ON DELETE SET NULL,
          asked_at    timestamptz NOT NULL DEFAULT now(),
          sent_at     timestamptz,                     -- NULL: nothing left the server
          made_at     timestamptz,
          model       text,
          sent        text,                            -- exactly what left
          taken_out   jsonb NOT NULL DEFAULT '{}',
          tokens_in   integer,
          tokens_out  integer,
          cost        numeric(12, 6) NOT NULL DEFAULT 0,  -- USD; not told by the provider: the most it can have been
          answer      jsonb,
          cases       jsonb NOT NULL DEFAULT '[]',     -- those the answer rests on, as they were then
          past        jsonb,                           -- how many similar cases there were, and how they went
          verdict     text CHECK (verdict IN ('right', 'wrong')),
          really      text,
          judged_by   integer REFERENCES app_user (user_id) ON DELETE SET NULL,
          judged_at   timestamptz
        );
        CREATE UNIQUE INDEX assessment_once ON assessment
          (about, coalesce(machine, ''), coalesce(key, ''), coalesce(since, '-infinity'), md5(fingerprint))
          WHERE state <> 'failed' AND verdict IS DISTINCT FROM 'wrong';  -- after "wrong" it can be asked again
        CREATE INDEX assessment_waiting_ix ON assessment (for_mail DESC, assessment_id) WHERE state = 'queued';
        CREATE INDEX assessment_sent_ix ON assessment (sent_at);

        CREATE TABLE assistant_replay (                -- past cases with a known end, asked about as if they were new
          case_id bigint NOT NULL REFERENCES problem_case ON DELETE CASCADE,
          model   text NOT NULL,
          at      timestamptz NOT NULL DEFAULT now(),
          passed  boolean NOT NULL,                    -- over within 6 hours, as it was
          said    text,                                -- yes | no | unknown; NULL: no answer came
          simple  boolean NOT NULL,                    -- what was most often so before
          cost    numeric(12, 6) NOT NULL,
          PRIMARY KEY (case_id, model)
        )
    """)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("DROP TABLE assistant_replay; DROP TABLE assessment; DROP TABLE problem_case")
