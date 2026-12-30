"""Who somebody is and what they may see and do (plan 17 part 1, D-033).

People log in with Google, GitHub or a password of our own, by invitation only. Scripts use API tokens. Every query for
classed data takes an ``Access``. Nothing here knows about HTTP frameworks; the API (plan 08) is a
thin layer over these functions.

    from soca_fm import auth
    access = auth.resolve(conn, session_cookie=..., bearer=..., ip=...)
    auth.Access.anonymous()      auth.Access.system()

    auth.login.begin / finish / link         auth.sessions.end / end_all
    auth.tokens.create / list_own / revoke   auth.users.create / update / grant / revoke
    auth.invitations.create                  auth.audit.write
    auth.passwords.change / put              auth.groups.create / add / remove
    auth.providers.enabled                   auth.totp.state / enrol / give / reset

Command line: ``python -m soca_fm.auth --help``.
"""

from . import audit, groups, invitations, login, orgs, passwords, providers, sessions, tokens, totp, users
from .access import CLASSES, ROLES, SCOPES, Access, for_user
from .errors import AuthError, Forbidden, LoginRefused, WeakPassword
from .request import (
    COOKIE_ATTRS,
    CSRF_HEADER,
    CSRF_VALUE,
    SESSION_COOKIE,
    SESSION_MAX_AGE,
    STATE_COOKIE,
    STATE_MAX_AGE,
    Limiter,
    csrf_ok,
    login_limiter,
    resolve,
)

__all__ = [
    "CLASSES",
    "COOKIE_ATTRS",
    "CSRF_HEADER",
    "CSRF_VALUE",
    "ROLES",
    "SCOPES",
    "SESSION_COOKIE",
    "SESSION_MAX_AGE",
    "STATE_COOKIE",
    "STATE_MAX_AGE",
    "Access",
    "AuthError",
    "Forbidden",
    "Limiter",
    "LoginRefused",
    "WeakPassword",
    "audit",
    "csrf_ok",
    "for_user",
    "groups",
    "invitations",
    "login",
    "login_limiter",
    "orgs",
    "passwords",
    "providers",
    "resolve",
    "sessions",
    "tokens",
    "totp",
    "users",
]
