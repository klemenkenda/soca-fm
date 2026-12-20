"""Login with Google or GitHub by invitation, API tokens, accounts and grants (plan 17, D-033).

Thin handlers over ``soca_fm.auth``: they read the request, call one function, and answer.

How a person gets in:

    admin:   POST /auth/users, then POST /auth/users/{id}/invite    -> a one-time link
    person:  GET  /auth/invite/{token}        keeps the invitation in a cookie, shows the two ways to log in
             GET  /auth/login/{provider}      sends the browser to Google or GitHub
             GET  /auth/callback/{provider}   the provider sends it back: a session cookie, then on to the site

Requests that change something and ride on the session cookie must carry ``X-Requested-With: soca``.
Accounts and grants are changed only by an admin who is logged in; an API token cannot do it.
"""

from __future__ import annotations

import contextlib
import csv
import datetime as dt
import html
import io
import ipaddress
from collections.abc import Iterator
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

import psycopg
from fastapi import APIRouter, Depends, Form, Path, Query, Request
from starlette.responses import RedirectResponse, Response

from soca_fm import auth
from soca_fm.auth import invitations, login, providers, sessions, tokens, totp, users
from soca_fm.config import get_settings

from .. import PREFIX, cache, models
from ..deps import Caller, Database, Lang
from ..errors import Problem, not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(prefix="/auth", tags=["auth"], responses=ERRORS)

INVITE_COOKIE = "__Host-invite"
INVITE_MAX_AGE = 3600
NO_STORE = {"Cache-Control": "no-store"}
PAGE_HEADERS = {
    **NO_STORE,
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
}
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
    """For requests that change something: the caller, with the proof that our own page sent the request."""
    if not auth.csrf_ok(request.method, request.headers, access):
        raise Problem(403, f"Send the header {auth.CSRF_HEADER}: {auth.CSRF_VALUE} with this request.")
    return _logged_in(access)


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
        raise not_found("account, token, source or grant") from None
    except ValueError:
        raise Problem(422, "The request cannot be carried out as sent.") from None
    except psycopg.errors.UniqueViolation:
        raise Problem(409, "There is such an account already.") from None


TEXT = {
    "en": {
        "title": "Log in",
        "with": "Log in with {name}",
        "none": "No way to log in is switched on.",
        "refused": "Login refused. You need an invitation, and it works once.",
        "invited": "You were invited. Choose the account you will log in with from now on.",
        "second": "Second factor",
        "enrol": "Your role needs a second factor. Add this key to an authenticator app, then enter the code it shows.",
        "key": "Key",
        "open": "Open in the authenticator app on this device",
        "due": "Enter the six-digit code from your authenticator app.",
        "code": "Code",
        "send": "Continue",
        "wrong": "That code was not accepted. Wait for the next one and try again.",
    },
    "sl": {
        "title": "Prijava",
        "with": "Prijava z računom {name}",
        "none": "Noben način prijave ni vključen.",
        "refused": "Prijava zavrnjena. Potrebujete vabilo, ki velja enkrat.",
        "invited": "Povabljeni ste. Izberite račun, s katerim se boste odslej prijavljali.",
        "second": "Drugi faktor",
        "enrol": "Vaša vloga zahteva drugi faktor. Dodajte ta ključ v aplikacijo za preverjanje pristnosti in vpišite kodo, ki jo pokaže.",
        "key": "Ključ",
        "open": "Odpri v aplikaciji za preverjanje pristnosti na tej napravi",
        "due": "Vpišite šestmestno kodo iz aplikacije za preverjanje pristnosti.",
        "code": "Koda",
        "send": "Naprej",
        "wrong": "Koda ni bila sprejeta. Počakajte na naslednjo in poskusite znova.",
    },
}
NAMES = {"google": "Google", "github": "GitHub"}


def _page(lang: str, note: str | None = None, status: int = 200) -> Response:
    """The plain page with the ways to log in. It stands in until the web application has its own (plan 15)."""
    text = TEXT.get(lang, TEXT["en"])
    links = "".join(
        f'<p><a href="{PREFIX}/auth/login/{p}">{html.escape(text["with"].format(name=NAMES.get(p, p)))}</a></p>'
        for p in providers.enabled()
    )
    body = (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><title>{html.escape(text["title"])}</title>'
        f'<meta name="viewport" content="width=device-width, initial-scale=1"></head><body>'
        f"<h1>{html.escape(text['title'])}</h1>"
        + (f"<p>{html.escape(text[note])}</p>" if note else "")
        + (links or f"<p>{html.escape(text['none'])}</p>")
        + "</body></html>"
    )
    return Response(body, status, media_type="text/html; charset=utf-8", headers=PAGE_HEADERS)


def _refused(lang: str) -> Response:
    page = _page(lang, "refused", 403)
    page.delete_cookie(auth.STATE_COOKIE, **_delete_attrs())
    page.delete_cookie(INVITE_COOKIE, **_delete_attrs())
    return page


def _delete_attrs() -> dict[str, Any]:
    return dict(auth.COOKIE_ATTRS)


# ---------------------------------------------------------------------- logging in
@router.get("/providers", response_model=models.Providers, summary="The ways to log in that are switched on")
def list_providers() -> Response:
    """For a login page: which of `google` and `github` have a client in this installation."""
    return _json({"providers": providers.enabled()})


@router.get(
    "/login",
    summary="A plain page with the ways to log in",
    responses={200: {"content": {"text/html": {}}, "description": "The page."}},
)
def login_page(request: Request, lang: Lang) -> Response:
    """HTML, not JSON: a link per provider. It is what an invited person sees after opening the link."""
    return _page(lang, "invited" if request.cookies.get(INVITE_COOKIE) else None)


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
    answer = RedirectResponse(f"{PREFIX}/auth/login", 303, headers={**NO_STORE, "Referrer-Policy": "no-referrer"})
    answer.set_cookie(INVITE_COOKIE, token, max_age=INVITE_MAX_AGE, **auth.COOKIE_ATTRS)
    return answer


@router.get(
    "/login/{provider}",
    summary="Start a login at Google or GitHub",
    responses={
        200: {"description": "Never given: the answer is 303 to the provider."},
        303: {"description": "On to the provider."},
        403: {"content": {"text/html": {}}, "description": "Refused: the login page with a note."},
    },
)
def start_login(
    request: Request,
    db: Database,
    lang: Lang,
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
        return _refused(lang)
    db.conn.commit()
    answer = RedirectResponse(start.url, 303, headers=NO_STORE)
    answer.set_cookie(auth.STATE_COOKIE, start.state, max_age=auth.STATE_MAX_AGE, **auth.COOKIE_ATTRS)
    return answer


@router.get(
    "/callback/{provider}",
    summary="Where the provider sends the browser back",
    responses={
        200: {"description": "Never given: the answer is 303 to the site."},
        303: {"description": "Logged in: on to the site, with the session cookie."},
        403: {"content": {"text/html": {}}, "description": "Refused: the login page with a note."},
    },
)
def finish_login(
    request: Request,
    db: Database,
    lang: Lang,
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
        return _refused(lang)
    # somebody whose role needs a second factor is asked for it on the way in
    wants_code = done.access.pending_role is not None
    target = f"{PREFIX}/auth/second-factor?{urlencode({'next': done.next_path})}" if wants_code else done.next_path
    answer = RedirectResponse(target, 303, headers=NO_STORE)
    answer.set_cookie(auth.SESSION_COOKIE, done.session_id, max_age=auth.SESSION_MAX_AGE, **auth.COOKIE_ATTRS)
    answer.delete_cookie(auth.STATE_COOKIE, **_delete_attrs())
    answer.delete_cookie(INVITE_COOKIE, **_delete_attrs())
    return answer


# ---------------------------------------------------------------------- the second factor
def _second_page(access: auth.Access, db: Database, lang: str, next_path: str, wrong: bool = False) -> Response:
    """The plain page that asks for the code; for somebody not yet enrolled it also shows the key."""
    text = TEXT.get(lang, TEXT["en"])
    state = totp.state(db.conn, access)
    if state in ("none", "ok"):
        return RedirectResponse(next_path, 303, headers=NO_STORE)
    parts = [f"<h1>{html.escape(text['second'])}</h1>"]
    if wrong:
        parts.append(f"<p><strong>{html.escape(text['wrong'])}</strong></p>")
    if state == "enrol":
        key = totp.enrol(db.conn, access)
        db.conn.commit()
        spaced = " ".join(key[i : i + 4] for i in range(0, len(key), 4))
        link = html.escape(totp.uri(key, access.login or ""), quote=True)
        parts.append(
            f"<p>{html.escape(text['enrol'])}</p><p>{html.escape(text['key'])}: <code>{spaced}</code></p>"
            f'<p><a href="{link}">{html.escape(text["open"])}</a></p>'
        )
    else:
        parts.append(f"<p>{html.escape(text['due'])}</p>")
    parts.append(
        f'<form method="post" action="{PREFIX}/auth/second-factor">'
        f'<input type="hidden" name="next" value="{html.escape(next_path, quote=True)}">'
        f'<label>{html.escape(text["code"])} <input name="code" inputmode="numeric" autocomplete="one-time-code" '
        f'pattern="[0-9 ]{{6,7}}" maxlength="7" required autofocus></label> '
        f"<button>{html.escape(text['send'])}</button></form>"
    )
    body = (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><title>{html.escape(text["second"])}</title>'
        '<meta name="viewport" content="width=device-width, initial-scale=1"></head><body>'
        + "".join(parts)
        + "</body></html>"
    )
    headers = {
        **PAGE_HEADERS,
        "Content-Security-Policy": "default-src 'none'; form-action 'self'; frame-ancestors 'none'",
    }
    return Response(body, 403 if wrong else 200, media_type="text/html; charset=utf-8", headers=headers)


def _own_session(access: auth.Access) -> auth.Access:
    if access.is_anonymous or access.via != "session" or access.session is None:
        raise Problem(401, "Log in first.")
    return access


@router.get(
    "/second-factor",
    summary="A plain page that asks for the second factor",
    responses={
        200: {"content": {"text/html": {}}, "description": "The page."},
        303: {"description": "Nothing to ask: on to the site."},
    },
)
def second_factor_page(
    db: Database, access: Caller, lang: Lang, next: Annotated[str | None, Query(max_length=500)] = None
) -> Response:
    """HTML, not JSON. The roles `operator` and `admin` give a code from an authenticator app at
    every login; until then the session acts as an `analyst` (`pending_role` of `/auth/me`). At the
    first login the page shows the key to add to the app."""
    return _second_page(_own_session(access), db, lang, login.safe_path(next))


@router.post(
    "/second-factor",
    summary="Give the second factor",
    responses={
        200: {"description": "Never given: the answer is 303 to the site."},
        303: {"description": "Accepted: on to the site."},
        403: {"content": {"text/html": {}}, "description": "Not accepted: the page again."},
    },
)
def give_second_factor(
    request: Request,
    db: Database,
    access: Caller,
    lang: Lang,
    code: Annotated[str, Form(max_length=12)],
    next: Annotated[str | None, Form(max_length=500)] = None,
) -> Response:
    """The form of the page above. It needs no header against forged requests: the cookie is not
    sent with another site's form, and a forged request would have to carry a code only the person has."""
    access = _own_session(access)
    next_path = login.safe_path(next)
    if access.pending_role is None:
        return RedirectResponse(next_path, 303, headers=NO_STORE)
    accepted = totp.give(db.conn, access, code, _ip(request))
    db.conn.commit()
    if not accepted:
        return _second_page(access, db, lang, next_path, wrong=True)
    return RedirectResponse(next_path, 303, headers=NO_STORE)


@router.delete(
    "/users/{user_id}/second-factor",
    response_model=models.Done,
    summary="Forget a person's second factor",
    responses=NOT_FOUND,
)
def reset_second_factor(db: Database, access: Admin, user_id: int) -> Response:
    """For a lost phone. The person's sessions end, and the next login shows a new key."""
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
def me(access: Caller) -> Response:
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
    """The account cannot be used until its person logs in through an invitation. A new account sees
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


# ---------------------------------------------------------------------- grants (admin)
@router.get("/grants", response_model=models.GrantList, summary="Who may see which source")
def list_grants(db: Database, access: Admin) -> Response:
    """Every grant of a source that is not public, to a person or to an institution."""
    with _answers():
        return _json({"items": users.grants(db.conn, access)})


@router.put("/grants", response_model=models.Done, summary="Give or change a grant", responses=NOT_FOUND)
def give_grant(db: Database, access: Admin, body: models.GrantChange) -> Response:
    """Lets one person or every account of an institution see a source's data up to the class named."""
    with _answers():
        users.grant(db.conn, access, body.source, user_id=body.user_id, org=body.org, access_class=body.access_class)
    db.conn.commit()
    return _json({"status": "ok"})


@router.delete("/grants", response_model=models.Done, summary="Take a grant back", responses=NOT_FOUND)
def take_grant(
    db: Database,
    access: Admin,
    source: Annotated[str, Query()],
    user_id: Annotated[int | None, Query()] = None,
    org: Annotated[str | None, Query()] = None,
) -> Response:
    """Name the source and either the person or the institution."""
    with _answers():
        if not users.revoke(db.conn, access, source, user_id=user_id, org=org):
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
