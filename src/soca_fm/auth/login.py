"""A login from the first click to a session, in two calls. The API's handlers only pass things on.

    start = login.begin(conn, "github", next_path="/ops", invitation=token_from_the_link)
    # -> redirect to start.url, set the cookie auth.STATE_COOKIE = start.state (10 minutes)
    done = login.finish(conn, "github", code, state, state_cookie, ip=..., user_agent=...)
    # -> set the cookie auth.SESSION_COOKIE = done.session_id, redirect to done.next_path

Who gets in (D-033): an identity that is already bound to an enabled account; or any identity that
comes with an unused invitation, which binds it to the invitation's account. Everybody else is
refused with one message, and nothing is created. Identities are never matched by e-mail address.

A password is the third way: ``with_password`` for somebody who has one, ``accept_with_password`` for
an invited person who chooses one.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from typing import Any

import psycopg

from . import access as access_
from . import audit, invitations, passwords, providers, secret, sessions
from .access import Access
from .errors import LoginRefused

Conn = psycopg.Connection[Any]

STATE_VALID = dt.timedelta(minutes=10)


@dataclasses.dataclass(frozen=True)
class LoginStart:
    url: str  # where to send the browser
    state: str = dataclasses.field(repr=False)  # value of the state cookie


@dataclasses.dataclass(frozen=True)
class LoginResult:
    session_id: str = dataclasses.field(repr=False)  # value of the session cookie
    access: Access
    next_path: str
    invited: bool  # this login bound a new identity to the account


def safe_path(path: str | None) -> str:
    """A path on our own site to return to; anything else becomes "/" (no open redirect)."""
    if not path or not path.startswith("/") or path.startswith("//") or len(path) > 500:
        return "/"
    if any(ch in path for ch in "\\\r\n\t") or "://" in path:
        return "/"
    return path


def begin(conn: Conn, provider: str, next_path: str | None = None, invitation: str | None = None) -> LoginStart:
    """Remember a login in progress and say where to send the browser."""
    chosen = providers.get(provider)
    invitation_hash = None
    if invitation:
        invitation_hash = secret.digest(invitation)
        if invitations.usable(conn, invitation_hash) is None:
            audit.write(conn, None, "login.refused", detail={"provider": provider, "why": "invitation"})
            conn.commit()
            raise LoginRefused("invitation not usable")
    state, verifier, nonce = secret.new(), secret.new(), secret.new()
    conn.execute("DELETE FROM login_state WHERE expires_at < now()")
    conn.execute(
        "INSERT INTO login_state (state_hash, provider, verifier, nonce, next_path, invitation_hash, expires_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, now() + %s)",
        [secret.digest(state), provider, verifier, nonce, safe_path(next_path), invitation_hash, STATE_VALID],
    )
    return LoginStart(chosen.authorize_url(state, nonce, verifier), state)


def _refuse(
    conn: Conn, provider: str, why: str, ip: str | None, subject: str | None = None, object: str | None = None
) -> LoginRefused:
    """Record a refusal so that it survives the caller's rollback, and make the exception."""
    conn.rollback()
    detail = {"provider": provider[:20], "why": why}
    if subject:
        detail["subject"] = subject
    audit.write(conn, None, "login.refused", object, detail, ip)
    conn.commit()
    return LoginRefused(why)


def finish(
    conn: Conn,
    provider: str,
    code: str | None,
    state: str | None,
    state_cookie: str | None,
    ip: str | None = None,
    user_agent: str | None = None,
    http: providers.Http | None = None,
) -> LoginResult:
    """The provider sent the browser back: check, find the account, start a session.

    Raises LoginRefused. The connection is committed here on both ways out: a login's rows must
    not depend on what the caller does afterwards.
    """
    if not code or not state or not state_cookie or not secret.same(state, state_cookie):
        raise _refuse(conn, provider, "state", ip)
    row = conn.execute(
        "DELETE FROM login_state WHERE state_hash = %s AND provider = %s AND expires_at > now() "
        "RETURNING verifier, nonce, next_path, invitation_hash",
        [secret.digest(state), provider],
    ).fetchone()
    conn.commit()  # a state is good for one try, whatever follows
    if row is None:
        raise _refuse(conn, provider, "state", ip)
    verifier, nonce, next_path, invitation_hash = row
    try:
        identity = providers.get(provider).exchange(code, verifier, nonce, http)
    except LoginRefused as exc:
        raise _refuse(conn, provider, exc.reason or "provider", ip) from exc

    bound = conn.execute(
        "SELECT i.identity_id, i.user_id, u.enabled FROM user_identity i JOIN app_user u USING (user_id) "
        "WHERE i.provider = %s AND i.subject = %s",
        [identity.provider, identity.subject],
    ).fetchone()
    invited = False
    if bound is not None:
        identity_id, user_id, is_enabled = bound
        if not is_enabled:
            raise _refuse(conn, provider, "disabled", ip, identity.subject)
        if invitation_hash is not None and invitations.usable(conn, invitation_hash) not in (None, user_id):
            raise _refuse(conn, provider, "identity belongs to another account", ip, identity.subject)
    else:
        spent = invitations.spend(conn, invitation_hash) if invitation_hash else None
        if spent is None:
            raise _refuse(conn, provider, "not invited", ip, identity.subject)
        user_id, invited = spent, True
        created = conn.execute(
            "INSERT INTO user_identity (user_id, provider, subject) VALUES (%s, %s, %s) RETURNING identity_id",
            [user_id, identity.provider, identity.subject],
        ).fetchone()
        assert created is not None
        identity_id = created[0]
        audit.write(conn, user_id, "identity.link", f"user:{user_id}", {"provider": provider}, ip)

    conn.execute(
        "UPDATE user_identity SET login_hint = %s, email = %s, email_verified = %s, last_login = now() "
        "WHERE identity_id = %s",
        [identity.login_hint, identity.email, identity.email_verified, identity_id],
    )
    return _enter(conn, user_id, identity_id, provider, ip, user_agent, next_path, invited)


def _enter(
    conn: Conn,
    user_id: int,
    identity_id: int | None,
    way: str,
    ip: str | None,
    user_agent: str | None,
    next_path: str | None,
    invited: bool,
) -> LoginResult:
    """The session, once it is known who came. Commits."""
    conn.execute("UPDATE app_user SET last_login = now() WHERE user_id = %s", [user_id])
    sid = sessions.start(conn, user_id, identity_id, ip, user_agent)
    audit.write(conn, user_id, "login.ok", detail={"provider": way}, ip=ip)
    who = access_.for_user(conn, user_id, session=secret.digest(sid), second_factor=False)
    conn.commit()
    return LoginResult(sid, who, safe_path(next_path), invited)


def with_password(
    conn: Conn, login: str, password: str, ip: str | None = None, user_agent: str | None = None
) -> LoginResult:
    """A login with the account's name (its case does not matter) and password. Raises LoginRefused, the
    same for every cause. What was typed as the name is not written down: it may be a password."""
    login = login.strip()
    rows = conn.execute(
        "SELECT user_id, password_hash, enabled FROM app_user WHERE lower(login) = lower(%s)", [login]
    ).fetchall()
    conn.commit()  # no transaction stays open while the hash is worked out
    found = rows[0] if len(rows) == 1 else None
    object = f"user:{found[0]}" if found else None
    if not passwords.limiter.allow(object or f"login:{secret.digest(login.casefold())}"):
        raise _refuse(conn, "password", "too many tries", ip, object=object)
    right = passwords.matches(password, found[1] if found else None)
    if found is None or not right:
        raise _refuse(conn, "password", "wrong", ip, object=object)
    if not found[2]:
        raise _refuse(conn, "password", "disabled", ip, object=object)
    return _enter(conn, found[0], None, "password", ip, user_agent, None, False)


def accept_with_password(
    conn: Conn, invitation: str, password: str, ip: str | None = None, user_agent: str | None = None
) -> LoginResult:
    """An invited person chooses a password, and is logged in. The link is then spent; for an account
    that had a password this is how a forgotten one is replaced. Raises LoginRefused for a link that
    is no longer good, WeakPassword (the link stays good) for a password that is not taken."""
    token_hash = secret.digest(invitation)
    user_id = invitations.usable(conn, token_hash)
    if user_id is not None:
        row = conn.execute("SELECT login FROM app_user WHERE user_id = %s", [user_id]).fetchone()
        assert row is not None
        passwords.check(password, row[0])
        user_id = invitations.spend(conn, token_hash)
    if user_id is None:
        raise _refuse(conn, "password", "invitation", ip)
    passwords.put(conn, user_id, user_id, password, ip)
    return _enter(conn, user_id, None, "password", ip, user_agent, None, True)


def link(conn: Conn, by: Access, provider: str, next_path: str | None = None) -> LoginStart:
    """A logged-in person adds a second way to log in: a login that carries an invitation they make for themselves."""
    if by.user_id is None or by.via != "session":
        raise LoginRefused("not logged in")
    token = secret.new()
    conn.execute("DELETE FROM invitation WHERE user_id = %s AND used_at IS NULL", [by.user_id])
    conn.execute(
        "INSERT INTO invitation (token_hash, user_id, created_by, expires_at) VALUES (%s, %s, %s, now() + %s)",
        [secret.digest(token), by.user_id, by.user_id, STATE_VALID],
    )
    return begin(conn, provider, next_path, token)
