"""Login with Google, GitHub or a password by invitation, API tokens, accounts, groups and grants (plan 17).

Thin handlers over ``soca_fm.auth``: they read the request, call one function, and answer.

How a person gets in:

    admin:   POST /auth/users, then POST /auth/users/{id}/invite    -> a one-time link
    person:  GET  /auth/invite/{token}        keeps the invitation in a cookie, on to the login page
             POST /auth/invitation            chooses a password for the account, or:
             GET  /auth/login/{provider}      sends the browser to Google or GitHub
             GET  /auth/callback/{provider}   the provider sends it back: a session cookie, then on to the site
    later:   POST /auth/password/login        with the login and the password

The pages themselves (login, second factor, account, people and groups) are the web application's.

Requests that change something and ride on the session cookie must carry ``X-Requested-With: soca``.
Accounts and grants are changed only by an admin who is logged in; an API token cannot do it.
"""

from __future__ import annotations

import contextlib
import csv
import datetime as dt
import io
import ipaddress
from collections.abc import Iterator
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

import psycopg
from fastapi import APIRouter, Depends, Path, Query, Request
from starlette.responses import RedirectResponse, Response

from soca_fm import auth, chat
from soca_fm.auth import groups, invitations, login, passwords, providers, secret, sessions, tokens, totp, users
from soca_fm.config import get_settings
from soca_fm.store.queries import news, orgs

from .. import PREFIX, cache, models
from ..deps import Caller, Database, Lang
from ..errors import Problem, not_found
from ..models.common import ERRORS, NOT_FOUND
from .orgs import titled

router = APIRouter(prefix="/auth", tags=["auth"], responses=ERRORS)

INVITE_COOKIE = "__Host-invite"
INVITE_MAX_AGE = 3600
NO_STORE = {"Cache-Control": "no-store"}
ProviderName = Annotated[str, Path(description="`google` or `github`.", pattern="^[a-z]{2,20}$")]


# ---------------------------------------------------------------------- helpers
def _ip(request: Request) -> str | None:
    host = request.client.host if request.client else None
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None


def _json(body: Any, status: int = 200) -> Response:
    return Response(cache.dumps(body), status, media_type=cache.JSON, headers=NO_STORE)


def _slow_down(request: Request) -> None:
    """The login paths take ten tries a minute from one address."""
    if not auth.login_limiter.allow(_ip(request) or "unknown"):
        raise Problem(429, "Too many tries. Wait a minute.", headers={"Retry-After": "60"})


def _logged_in(access: Caller) -> auth.Access:
    if access.is_anonymous:
        raise Problem(401, "Log in first.")
    return access


def _changes(request: Request, access: Caller) -> auth.Access:
    """For requests that change something: a person who is logged in, with the proof that our own page
    sent the request. A token does not do, not even to revoke one."""
    if not auth.csrf_ok(request.method, request.headers, access):
        raise Problem(403, f"Send the header {auth.CSRF_HEADER}: {auth.CSRF_VALUE} with this request.")
    access = _logged_in(access)
    if access.via != "session":
        raise Problem(403, "This is done by a person who is logged in, not with a token.")
    return access


def _admin(access: Annotated[auth.Access, Depends(_changes)]) -> auth.Access:
    """An admin who is logged in. A token does not do: accounts are changed by a person at the site."""
    if access.via != "session" or not access.has_role("admin"):
        raise Problem(403, "This needs an admin who is logged in.")
    return access


LoggedIn = Annotated[auth.Access, Depends(_logged_in)]
Changing = Annotated[auth.Access, Depends(_changes)]
Admin = Annotated[auth.Access, Depends(_admin)]


@contextlib.contextmanager
def _answers() -> Iterator[None]:
    """What the library raises, as answers. The text of an exception is never passed on."""
    try:
        yield
    except auth.Forbidden:
        raise Problem(403, "You may not do this.") from None
    except LookupError:
        raise not_found("account, group, token, source or grant") from None
    except ValueError:
        raise Problem(422, "The request cannot be carried out as sent.") from None
    except psycopg.errors.UniqueViolation:
        raise Problem(409, "There is one with this name already.") from None


@contextlib.contextmanager
def _password_answers() -> Iterator[None]:
    """What a new password can meet. The reason it is not taken is said, so that the page can explain it."""
    try:
        yield
    except auth.WeakPassword as exc:
        raise Problem(422, "This password is not taken.", reason=exc.reason, shortest=passwords.SHORTEST) from None
    except auth.Forbidden:
        raise Problem(403, "You may not do this.") from None


LOGIN_PAGE = "/login"  # pages of the web application (web/src/app.tsx)
CODE_PAGE = "/login/code"


def _refused() -> Response:
    """Back to the login page, which says so. The same for every cause."""
    answer = RedirectResponse(f"{LOGIN_PAGE}?refused=1", 303, headers=NO_STORE)
    answer.delete_cookie(auth.STATE_COOKIE, **_delete_attrs())
    answer.delete_cookie(INVITE_COOKIE, **_delete_attrs())
    return answer


def _with_session(answer: Response, done: login.LoginResult) -> Response:
    answer.set_cookie(auth.SESSION_COOKIE, done.session_id, max_age=auth.SESSION_MAX_AGE, **auth.COOKIE_ATTRS)
    answer.delete_cookie(auth.STATE_COOKIE, **_delete_attrs())
    answer.delete_cookie(INVITE_COOKIE, **_delete_attrs())
    return answer


def _from_our_page(request: Request) -> None:
    """The header is asked of nobody too: without it another site could log a browser in as somebody else."""
    if request.headers.get(auth.CSRF_HEADER) != auth.CSRF_VALUE:
        raise Problem(403, f"Send the header {auth.CSRF_HEADER}: {auth.CSRF_VALUE} with this request.")


OurPage = Depends(_from_our_page)


def _delete_attrs() -> dict[str, Any]:
    return dict(auth.COOKIE_ATTRS)


# ---------------------------------------------------------------------- logging in
@router.get("/providers", response_model=models.Providers, summary="The ways to log in that are switched on")
def list_providers() -> Response:
    """For a login page: which of `google` and `github` have a client in this installation."""
    return _json({"providers": providers.enabled()})


@router.get(
    "/login",
    summary="The login page",
    responses={200: {"description": "Never given: the answer is 303."}, 303: {"description": "On to the page."}},
)
def login_page() -> Response:
    """The page is part of the web application; this address leads to it."""
    return RedirectResponse(LOGIN_PAGE, 303, headers=NO_STORE)


@router.get(
    "/invite/{token}",
    summary="Open an invitation",
    responses={
        200: {"description": "Never given: the answer is 303 to the login page."},
        303: {"description": "On to the login page."},
    },
)
def open_invitation(
    request: Request, token: Annotated[str, Path(min_length=20, max_length=100, pattern="^[A-Za-z0-9_-]+$")]
) -> Response:
    """The one-time link of an invitation. It is kept in a cookie for an hour and the browser is sent
    to the login page, so that the link does not stay in the address bar. Whether it is still good is
    decided when the person logs in."""
    _slow_down(request)
    answer = RedirectResponse(f"{LOGIN_PAGE}?invited=1", 303, headers={**NO_STORE, "Referrer-Policy": "no-referrer"})
    answer.set_cookie(INVITE_COOKIE, token, max_age=INVITE_MAX_AGE, **auth.COOKIE_ATTRS)
    return answer


@router.get(
    "/login/{provider}",
    summary="Start a login at Google or GitHub",
    responses={
        200: {"description": "Never given: the answer is 303 to the provider."},
        303: {"description": "On to the provider; refused: to the login page with a note."},
    },
)
def start_login(
    request: Request,
    db: Database,
    provider: ProviderName,
    next: Annotated[str | None, Query(max_length=500, description="A path of this site to return to.")] = None,
) -> Response:
    """Sends the browser to the provider. An invitation opened before comes along. Somebody whose
    account at the provider is not bound to an account here, and who has no invitation, is refused
    when the provider sends them back."""
    _slow_down(request)
    try:
        start = login.begin(db.conn, provider, next, request.cookies.get(INVITE_COOKIE))
    except auth.LoginRefused:
        return _refused()
    db.conn.commit()
    answer = RedirectResponse(start.url, 303, headers=NO_STORE)
    answer.set_cookie(auth.STATE_COOKIE, start.state, max_age=auth.STATE_MAX_AGE, **auth.COOKIE_ATTRS)
    return answer


@router.get(
    "/callback/{provider}",
    summary="Where the provider sends the browser back",
    responses={
        200: {"description": "Never given: the answer is 303 to the site."},
        303: {
            "description": "Logged in: on to the site, with the session cookie. Refused: to the login page with a note."
        },
    },
)
def finish_login(
    request: Request,
    db: Database,
    provider: ProviderName,
    code: Annotated[str | None, Query(max_length=2000)] = None,
    state: Annotated[str | None, Query(max_length=200)] = None,
) -> Response:
    """Not called by programs. Checks what came back, finds the account, starts a session. Every
    refusal looks the same."""
    _slow_down(request)
    try:
        done = login.finish(
            db.conn,
            provider,
            code,
            state,
            request.cookies.get(auth.STATE_COOKIE),
            ip=_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    except auth.LoginRefused:
        return _refused()
    # somebody who has a second factor is asked for it on the way in
    wants_code = done.access.pending_role is not None
    target = f"{CODE_PAGE}?{urlencode({'next': done.next_path})}" if wants_code else done.next_path
    return _with_session(RedirectResponse(target, 303, headers=NO_STORE), done)


# ---------------------------------------------------------------------- passwords
@router.post(
    "/password/login", response_model=models.LoggedInNow, summary="Log in with a password", dependencies=[OurPage]
)
def password_login(request: Request, db: Database, body: models.PasswordLogin) -> Response:
    """Sets the session cookie. 403 for a wrong name, a wrong password, an account that is switched
    off or too many tries: the same answer. `second_factor`: the role waits for the code."""
    _slow_down(request)
    try:
        done = login.with_password(
            db.conn, body.login, body.password, ip=_ip(request), user_agent=request.headers.get("user-agent")
        )
    except auth.LoginRefused:
        raise Problem(403, "Login refused.") from None
    return _with_session(_json({"second_factor": done.access.pending_role is not None}), done)


@router.get("/invitation", response_model=models.OpenInvitation, summary="The invitation this browser holds")
def held_invitation(request: Request, db: Database) -> Response:
    """For the login page, after the one-time link was opened: whose account it is for. `usable` is
    false without an invitation and for one that was used or has run out."""
    token = request.cookies.get(INVITE_COOKIE)
    user_id = invitations.usable(db.conn, secret.digest(token)) if token else None
    person = users.get(db.conn, user_id) if user_id is not None else None
    return _json({"usable": person is not None, "login": person["login"] if person else None})


@router.post(
    "/invitation",
    response_model=models.LoggedInNow,
    summary="Accept the invitation with a password",
    dependencies=[OurPage],
)
def accept_invitation(request: Request, db: Database, body: models.FirstPassword) -> Response:
    """Chooses the password of the account the invitation is for, spends the invitation and logs in.
    422 with a `reason` for a password that is not taken; the invitation then stays good."""
    _slow_down(request)
    try:
        with _password_answers():
            done = login.accept_with_password(
                db.conn,
                request.cookies.get(INVITE_COOKIE) or "",
                body.password,
                ip=_ip(request),
                user_agent=request.headers.get("user-agent"),
            )
    except auth.LoginRefused:
        raise Problem(403, "This invitation is no longer good.") from None
    return _with_session(_json({"second_factor": done.access.pending_role is not None}), done)


@router.post("/password", response_model=models.Done, summary="Change the password")
def change_password(request: Request, db: Database, access: Changing, body: models.PasswordChange) -> Response:
    """One's own. An account that has a password must give the current one (403 when it is wrong); one
    that logs in elsewhere chooses a first one. The person's other sessions end."""
    with _password_answers():
        done = passwords.change(db.conn, access, body.current, body.new, _ip(request))
    db.conn.commit()
    if not done:
        raise Problem(403, "The current password is not right.", reason="current")
    return _json({"status": "ok"})


@router.get("/account", response_model=models.User, summary="The caller's own account")
def own_account(db: Database, access: LoggedIn) -> Response:
    """Name, institution, groups and ways to log in."""
    with _answers():
        return _json(users.own(db.conn, access))


# ---------------------------------------------------------------------- the second factor
def _own_session(access: auth.Access) -> auth.Access:
    if access.is_anonymous or access.via != "session" or access.session is None:
        raise Problem(401, "Log in first.")
    return access


@router.get("/second-factor", response_model=models.SecondFactor, summary="Whether the session waits for a code")
def second_factor_state(db: Database, access: Caller) -> Response:
    """An `operator` or `admin` can set up an authenticator app and then gives its code at every login;
    until then the session acts as an `analyst` (`pending_role` of `/auth/me`). While none is set up the
    answer holds the key to add to the app, the same one until it is confirmed with a code."""
    access = _own_session(access)
    state = totp.state(db.conn, access)
    key = uri = None
    if state == "enrol":
        key = totp.enrol(db.conn, access)
        db.conn.commit()
        uri = totp.uri(key, access.login or "")
    return _json({"state": state, "key": key, "uri": uri})


@router.post("/second-factor", response_model=models.Done, summary="Give the second factor")
def give_second_factor(request: Request, db: Database, access: Changing, body: models.SecondFactorCode) -> Response:
    """403 for a code that is wrong or was used, and after five tries in a minute. The first right code
    of a new key turns the second factor on."""
    access = _own_session(access)
    if totp.state(db.conn, access) in ("enrol", "due"):
        accepted = totp.give(db.conn, access, body.code, _ip(request))
        db.conn.commit()
        if not accepted:
            raise Problem(403, "The code was not accepted.")
    return _json({"status": "ok"})


@router.delete("/second-factor", response_model=models.Done, summary="Turn one's own second factor off")
def turn_second_factor_off(db: Database, access: Changing) -> Response:
    """From a session in which its code was given; 403 before that."""
    access = _own_session(access)
    with _answers():
        totp.off(db.conn, access)
    db.conn.commit()
    return _json({"status": "ok"})


@router.delete(
    "/users/{user_id}/second-factor",
    response_model=models.Done,
    summary="Forget a person's second factor",
    responses=NOT_FOUND,
)
def reset_second_factor(db: Database, access: Admin, user_id: int) -> Response:
    """For a lost phone. The person's sessions end; they can set up a new one."""
    with _answers():
        totp.reset(db.conn, access, user_id)
    db.conn.commit()
    return _json({"status": "ok"})


@router.post("/link/{provider}", response_model=models.LinkStart, summary="Add a second way to log in")
def link_provider(
    db: Database,
    access: Changing,
    provider: ProviderName,
    next: Annotated[str | None, Query(max_length=500)] = None,
) -> Response:
    """For somebody who is logged in: answers the address at the other provider to open in the same
    browser within ten minutes. Logging in there binds that account to this one."""
    if access.via != "session":
        raise Problem(403, "This needs a person who is logged in.")
    try:
        start = login.link(db.conn, access, provider, next)
    except auth.LoginRefused:
        raise Problem(403, "This way to log in is not available.") from None
    db.conn.commit()
    answer = _json({"link": start.url})
    answer.set_cookie(auth.STATE_COOKIE, start.state, max_age=auth.STATE_MAX_AGE, **auth.COOKIE_ATTRS)
    return answer


@router.post("/logout", response_model=models.Done, summary="End the session")
def logout(request: Request, db: Database, access: Caller) -> Response:
    """Ends the session of the cookie and takes the cookie back. Harmless when nobody is logged in."""
    if not auth.csrf_ok(request.method, request.headers, access):
        raise Problem(403, f"Send the header {auth.CSRF_HEADER}: {auth.CSRF_VALUE} with this request.")
    if access.via == "session" and access.session:
        sessions.end(db.conn, access.session)
        auth.audit.write(db.conn, access, "logout", ip=_ip(request))
        db.conn.commit()
    answer = _json({"status": "ok"})
    answer.delete_cookie(auth.SESSION_COOKIE, **_delete_attrs())
    return answer


@router.get("/me", response_model=models.Me, summary="Who the caller is")
def me(db: Database, access: Caller, lang: Lang) -> Response:
    """The account, role and scopes behind the session cookie or the token; for nobody, `anonymous`."""
    return _json(
        {
            "anonymous": access.is_anonymous,
            "user_id": access.user_id,
            "login": access.login,
            "role": access.role,
            "org": access.org,
            "via": access.via,
            "scopes": sorted(access.scopes),
            "sees_everything": access.everything,
            "may_download": access.may_download,
            "pending_role": access.pending_role,
            # with this answer, which every page asks for, so that no page needs one more request
            "news_unread": news.unread(db.conn, access) if access.via == "session" else 0,
            # settings only; what is left of the money is asked when the helper is opened
            "orgs": [{"slug": o["slug"], "title": titled(o, lang)} for o in orgs.orgs(db.conn, access)]
            if not access.is_anonymous
            else [],
            "chat": access.via == "session" and chat.setup().why_not is None,
        }
    )


# ---------------------------------------------------------------------- API tokens
@router.get("/tokens", response_model=models.TokenList, summary="The caller's API tokens")
def list_tokens(db: Database, access: LoggedIn) -> Response:
    """Label, scopes, dates and last use of each. Never the token itself: only its hash is kept."""
    return _json({"items": tokens.list_own(db.conn, access)})


@router.post("/tokens", response_model=models.TokenCreated, summary="Make an API token")
def create_token(db: Database, access: Changing, body: models.NewToken) -> Response:
    """For the caller's own account, by a person who is logged in. The token is in this answer and
    nowhere else afterwards."""
    with _answers():
        token, token_id = tokens.create(db.conn, access, body.label, list(body.scopes), body.days)
    db.conn.commit()
    return _json({"token_id": token_id, "token": token})


@router.delete("/tokens/{token_id}", response_model=models.Done, summary="Revoke an API token", responses=NOT_FOUND)
def revoke_token(db: Database, access: Changing, token_id: int) -> Response:
    """One's own; an admin may revoke anybody's. It stops working at once."""
    if not tokens.revoke(db.conn, access, token_id):
        raise not_found("token")
    db.conn.commit()
    return _json({"status": "ok"})


# ---------------------------------------------------------------------- accounts (admin)
@router.get("/users", response_model=models.UserList, summary="All accounts")
def list_users(db: Database, access: Admin) -> Response:
    """Every account, how its person logs in and when they last did."""
    with _answers():
        return _json({"items": users.list_all(db.conn, access)})


@router.post("/users", response_model=models.UserCreated, summary="Make an account for a named person")
def create_user(db: Database, access: Admin, body: models.NewUser) -> Response:
    """The account cannot be used until its person opens the link of an invitation. A new account sees
    what the public sees."""
    with _answers():
        user_id = users.create(db.conn, access, body.login, body.name, body.org, body.role, body.email, body.data_class)
    db.conn.commit()
    return _json({"user_id": user_id})


@router.patch("/users/{user_id}", response_model=models.Done, summary="Change an account", responses=NOT_FOUND)
def change_user(db: Database, access: Admin, user_id: int, body: models.UserChange) -> Response:
    """Role, ceiling, name, institution, or switch it off. Switching off ends its sessions and stops
    its tokens at once. The last admin can be neither switched off nor given another role."""
    with _answers():
        users.update(db.conn, access, user_id, **body.model_dump(exclude_unset=True))
    db.conn.commit()
    return _json({"status": "ok"})


@router.post(
    "/users/{user_id}/invite", response_model=models.Invitation, summary="Invite the person", responses=NOT_FOUND
)
def invite_user(db: Database, access: Admin, user_id: int) -> Response:
    """A one-time link, good for seven days, in this answer and nowhere else afterwards. An earlier
    unused invitation of the account stops working. Send the link to the person directly."""
    with _answers():
        token = invitations.create(db.conn, access, user_id)
    db.conn.commit()
    site = get_settings().site_url
    return _json({"link": f"{site}{PREFIX}/auth/invite/{token}", "valid_days": invitations.VALID.days})


# ---------------------------------------------------------------------- groups (admin)
@router.get("/groups", response_model=models.GroupList, summary="All groups")
def list_groups(db: Database, access: Admin) -> Response:
    """Every group with its members and the sources that are open to them through it."""
    with _answers():
        return _json({"items": groups.list_all(db.conn, access)})


@router.post("/groups", response_model=models.GroupCreated, summary="Make a group")
def create_group(db: Database, access: Admin, body: models.GroupBody) -> Response:
    """An empty group. A group says what its members may see; what they may do is each one's role."""
    with _answers():
        group_id = groups.create(db.conn, access, body.name, body.description)
    db.conn.commit()
    return _json({"group_id": group_id})


@router.put("/groups/{group_id}", response_model=models.Done, summary="Rename a group", responses=NOT_FOUND)
def change_group(db: Database, access: Admin, group_id: int, body: models.GroupBody) -> Response:
    """Its name and description."""
    with _answers():
        groups.update(db.conn, access, group_id, body.name, body.description)
    db.conn.commit()
    return _json({"status": "ok"})


@router.delete("/groups/{group_id}", response_model=models.Done, summary="Delete a group", responses=NOT_FOUND)
def delete_group(db: Database, access: Admin, group_id: int) -> Response:
    """Its members lose what they saw through it; their accounts stay."""
    with _answers():
        groups.delete(db.conn, access, group_id)
    db.conn.commit()
    return _json({"status": "ok"})


@router.put(
    "/groups/{group_id}/members/{user_id}",
    response_model=models.Done,
    summary="Put a person into a group",
    responses=NOT_FOUND,
)
def add_member(db: Database, access: Admin, group_id: int, user_id: int) -> Response:
    """Harmless when the person is in it already. It counts from the person's next request."""
    with _answers():
        groups.add(db.conn, access, group_id, user_id)
    db.conn.commit()
    return _json({"status": "ok"})


@router.delete(
    "/groups/{group_id}/members/{user_id}",
    response_model=models.Done,
    summary="Take a person out of a group",
    responses=NOT_FOUND,
)
def remove_member(db: Database, access: Admin, group_id: int, user_id: int) -> Response:
    """What the person saw through the group only is closed at the next request."""
    with _answers():
        groups.remove(db.conn, access, group_id, user_id)
    db.conn.commit()
    return _json({"status": "ok"})


# ---------------------------------------------------------------------- grants (admin)
@router.get("/grants", response_model=models.GrantList, summary="Who may see which source")
def list_grants(db: Database, access: Admin) -> Response:
    """Every grant of a source that is not public, to a person, an institution or a group."""
    with _answers():
        return _json({"items": users.grants(db.conn, access)})


@router.put("/grants", response_model=models.Done, summary="Give or change a grant", responses=NOT_FOUND)
def give_grant(db: Database, access: Admin, body: models.GrantChange) -> Response:
    """Lets one person, every account of an institution or every member of a group see a source's data
    up to the class named."""
    with _answers():
        users.grant(
            db.conn,
            access,
            body.source,
            user_id=body.user_id,
            org=body.org,
            access_class=body.access_class,
            group_id=body.group_id,
        )
    db.conn.commit()
    return _json({"status": "ok"})


@router.delete("/grants", response_model=models.Done, summary="Take a grant back", responses=NOT_FOUND)
def take_grant(
    db: Database,
    access: Admin,
    source: Annotated[str, Query()],
    user_id: Annotated[int | None, Query()] = None,
    org: Annotated[str | None, Query()] = None,
    group_id: Annotated[int | None, Query()] = None,
) -> Response:
    """Name the source and the person, the institution or the group."""
    with _answers():
        if not users.revoke(db.conn, access, source, user_id=user_id, org=org, group_id=group_id):
            raise not_found("grant")
    db.conn.commit()
    return _json({"status": "ok"})


# ---------------------------------------------------------------------- the audit log (admin)
@router.get(
    "/audit",
    response_model=models.AuditPage,
    summary="Who did what",
    responses={200: {"content": {"text/csv": {}}, "description": "The rows; as CSV with `format=csv`."}},
)
def audit_log(
    db: Database,
    access: Admin,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    before: Annotated[dt.datetime | None, Query(description="`next` of the page before.")] = None,
    action: Annotated[
        str | None,
        Query(max_length=60, pattern="^[a-z_.]+$", description="An action, or its beginning with a dot: `login.`"),
    ] = None,
    user_id: Annotated[int | None, Query()] = None,
    format: Annotated[Literal["json", "csv"], Query(description="`csv`: for a spreadsheet.")] = "json",
) -> Response:
    """Logins and refusals, invitations, tokens, changes of accounts and grants, newest first. Rows
    are only ever added, and kept for two years."""
    with _answers():
        rows = auth.audit.recent(db.conn, access, limit=limit, before=before, action=action, user_id=user_id)
    if format == "csv":
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["at", "user_id", "login", "action", "object", "detail", "ip"])
        for r in rows:
            detail = cache.dumps(r["detail"]).decode() if r["detail"] is not None else ""
            cells = [r["at"].isoformat(), r["user_id"], r["login"], r["action"], r["object"], detail, r["ip"]]
            # a cell that a spreadsheet would run as a formula is made plain text
            writer.writerow([f"'{c}" if isinstance(c, str) and c[:1] in "=+-@" else c for c in cells])
        return Response(out.getvalue(), media_type="text/csv; charset=utf-8", headers=NO_STORE)
    return _json({"items": rows, "next": rows[-1]["at"] if len(rows) == limit else None})
