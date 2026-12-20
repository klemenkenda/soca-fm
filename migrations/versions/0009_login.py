"""Login with Google or GitHub by invitation, sessions, grants of sources (plan 17 part 1, D-033).

Revision 0009, after 0008.

One user may have several identities; an identity is the provider's permanent id (Google ``sub``,
GitHub numeric ``id``), never an e-mail address or a user name. ``app_user.oidc_sub`` held one such
id and goes. ``password_hash`` stays, unused: there are no passwords of our own for now.

Secrets (invitations, sessions, tokens, login states) are stored as SHA-256 of a random value.
"""

from alembic import op

from soca_fm.store import grants

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE app_user DROP COLUMN oidc_sub;
ALTER TABLE app_user
  ADD COLUMN data_class  text NOT NULL DEFAULT 'public'   -- highest class of what belongs to no source:
             CHECK (data_class IN ('public','restricted','internal')),  -- entities, relations, scenarios, dashboards
  ADD COLUMN totp_secret text,
  ADD COLUMN last_login  timestamptz,
  ADD COLUMN created_by  integer;                         -- no key: the account outlives its maker

CREATE TABLE user_identity (
  identity_id    integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id        integer NOT NULL REFERENCES app_user ON DELETE CASCADE,
  provider       text NOT NULL CHECK (provider IN ('google','github')),
  subject        text NOT NULL,                -- the provider's permanent id of the account
  login_hint     text,                         -- user name or address as last seen; for people, never a key
  email          text,
  email_verified boolean NOT NULL DEFAULT false,
  linked_at      timestamptz NOT NULL DEFAULT now(),
  last_login     timestamptz,
  UNIQUE (provider, subject)
);
CREATE INDEX user_identity_user_ix ON user_identity (user_id);

CREATE TABLE invitation (
  token_hash  text PRIMARY KEY,
  user_id     integer NOT NULL REFERENCES app_user ON DELETE CASCADE,
  created_by  integer,
  created_at  timestamptz NOT NULL DEFAULT now(),
  expires_at  timestamptz NOT NULL,
  used_at     timestamptz
);
CREATE INDEX invitation_user_ix ON invitation (user_id);

CREATE TABLE user_session (
  id_hash     text PRIMARY KEY,
  user_id     integer NOT NULL REFERENCES app_user ON DELETE CASCADE,
  identity_id integer REFERENCES user_identity ON DELETE CASCADE,
  created_at  timestamptz NOT NULL DEFAULT now(),
  last_seen   timestamptz NOT NULL DEFAULT now(),
  expires_at  timestamptz NOT NULL,            -- absolute end; the idle limit is applied when it is read
  ip          inet,
  user_agent  text
);
CREATE INDEX user_session_user_ix ON user_session (user_id);
CREATE INDEX user_session_expires_ix ON user_session (expires_at);

CREATE TABLE login_state (                     -- one login in progress: between our redirect and the provider's
  state_hash      text PRIMARY KEY,
  provider        text NOT NULL,
  verifier        text NOT NULL,               -- PKCE
  nonce           text NOT NULL,
  next_path       text NOT NULL DEFAULT '/',
  invitation_hash text,
  expires_at      timestamptz NOT NULL
);

CREATE TABLE source_grant (                    -- who may see data of a source that is not public
  grant_id     integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org          text,                           -- every account of this institution (app_user.org), or
  user_id      integer REFERENCES app_user ON DELETE CASCADE,   -- one person
  source_id    smallint NOT NULL REFERENCES source ON DELETE CASCADE,
  access_class text NOT NULL DEFAULT 'restricted'               -- up to which class of that source
               CHECK (access_class IN ('restricted','internal')),
  granted_by   integer,
  granted_at   timestamptz NOT NULL DEFAULT now(),
  CHECK ((org IS NULL) <> (user_id IS NULL))
);
CREATE UNIQUE INDEX source_grant_user_ux ON source_grant (user_id, source_id) WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX source_grant_org_ux  ON source_grant (org, source_id) WHERE org IS NOT NULL;

ALTER TABLE api_token
  ADD COLUMN token_id   integer GENERATED ALWAYS AS IDENTITY UNIQUE,   -- to name a token without its secret
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN revoked_at timestamptz,
  ADD COLUMN last_ip    inet;

CREATE INDEX audit_log_user_ix ON audit_log (user_id, at DESC);
"""

DOWN = """
DROP INDEX audit_log_user_ix;
ALTER TABLE api_token DROP COLUMN token_id, DROP COLUMN created_at, DROP COLUMN revoked_at, DROP COLUMN last_ip;
DROP TABLE source_grant;
DROP TABLE login_state;
DROP TABLE user_session;
DROP TABLE invitation;
DROP TABLE user_identity;
ALTER TABLE app_user DROP COLUMN data_class, DROP COLUMN totp_secret, DROP COLUMN last_login, DROP COLUMN created_by;
ALTER TABLE app_user ADD COLUMN oidc_sub text UNIQUE;
"""


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(UP)
    grants.apply(bind)


def downgrade() -> None:
    op.get_bind().exec_driver_sql(DOWN)
