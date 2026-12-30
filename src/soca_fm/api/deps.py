"""What a handler is given: the connection, who asks, the language, the page of a list.

    def handler(db: Database, access: Caller, lang: Lang, page: Paging): ...

The connection is taken from the pool only when a handler first uses it, so an answer from the
cache for an anonymous caller touches no database at all.
"""

from __future__ import annotations

import base64
import binascii
import dataclasses
import datetime as dt
import sys
from collections.abc import Callable, Iterator
from typing import Annotated, Any, Literal

import psycopg
from fastapi import Depends, Query, Request
from pydantic import Field

from soca_fm.store import db as store_db
from soca_fm.store.queries import system

from . import PREFIX, limits
from .access import SESSION_COOKIE, Access, AuthError, resolve
from .errors import Problem

STATEMENT_TIMEOUT_S = 30
LANGUAGES = ("en", "sl")
CREDITS_TTL_S = 300.0


# ------------------------------------------------------------------ the connection
class Db:
    """The request's connection: one transaction, committed at the end, rolled back on an exception."""

    def __init__(self) -> None:
        self._manager: Any = None
        self._conn: psycopg.Connection[Any] | None = None

    @property
    def conn(self) -> psycopg.Connection[Any]:
        if self._conn is None:
            self._manager = store_db.connect()
            try:
                self._conn = self._manager.__enter__()
            except RuntimeError:  # no database is named in the settings
                self._manager = None
                raise Problem(503, "The database is not available.", headers={"Retry-After": "10"}) from None
            # for this transaction only: a statement may run 30 s, and times come back in UTC
            self._conn.execute(
                "SELECT set_config('statement_timeout', %s, true), set_config('TimeZone', 'UTC', true)",
                [f"{STATEMENT_TIMEOUT_S}s"],
            )
        return self._conn

    def close(self, *exc: Any) -> None:
        if self._manager is not None:
            manager, self._manager, self._conn = self._manager, None, None
            manager.__exit__(*exc)


def get_db() -> Iterator[Db]:
    db = Db()
    try:
        yield db
    except BaseException:
        db.close(*sys.exc_info())
        raise
    else:
        db.close(None, None, None)


Database = Annotated[Db, Depends(get_db)]


# ------------------------------------------------------------------ who asks
def _bearer(header: str | None) -> str | None:
    scheme, _, token = (header or "").partition(" ")
    return token.strip() or None if scheme.lower() == "bearer" else None


def get_access(request: Request, db: Database) -> Access:
    """The caller, from the bearer token or the session cookie; nobody shown is anonymous.
    Also where the requests per minute are counted, since only here is it known whose they are."""
    bearer = _bearer(request.headers.get("authorization"))
    cookie = request.cookies.get(SESSION_COOKIE)
    ip = request.client.host if request.client else None
    if bearer or cookie:
        try:
            access = resolve(db.conn, session_cookie=cookie, bearer=bearer, ip=ip)
        except AuthError:
            raise Problem(401, "The token is not valid.", headers={"WWW-Authenticate": "Bearer"}) from None
    else:
        access = Access.anonymous()
    request.state.access = access  # for the request log and the cookie that is to be cleared
    if access.is_anonymous:
        key, allowed = f"ip:{ip}", request.app.state.anonymous_per_minute
    else:
        key, allowed = f"user:{access.user_id}", request.app.state.authenticated_per_minute
    if request.url.path.startswith(f"{PREFIX}/tiles/"):
        key, allowed = f"tiles:{key}", allowed * limits.TILES_TIMES
    wait = request.app.state.buckets.take(key, allowed)
    if wait:
        raise Problem(429, "Too many requests. Slow down.", headers={"Retry-After": str(int(wait) + 1)})
    return access


Caller = Annotated[Access, Depends(get_access)]


def require_role(least: str) -> Callable[[Access], Access]:
    """A dependency: the caller, who must hold at least this role. Anonymous: 401; too low a role: 403."""

    def check(access: Caller) -> Access:
        if access.is_anonymous:
            raise Problem(401, "Log in first.", headers={"WWW-Authenticate": "Bearer"})
        if not access.has_role(least):
            raise Problem(403, f"This needs the role {least}.")
        return access

    return check


Viewer = Annotated[Access, Depends(require_role("viewer"))]  # anybody who is logged in


def require_scope(scope: str) -> Callable[[Access], Access]:
    """A dependency: the caller, who must hold this scope. A person who is logged in holds the scopes
    of the role; a token only those it was made with. Anonymous: 401; without the scope: 403."""

    def check(access: Caller) -> Access:
        if access.is_anonymous:
            raise Problem(401, "Log in first.", headers={"WWW-Authenticate": "Bearer"})
        if not access.has_scope(scope):
            raise Problem(403, f"This needs the scope {scope}.")
        return access

    return check


# ------------------------------------------------------------------ language
def get_lang(
    request: Request,
    lang: Annotated[
        Literal["en", "sl"] | None,
        Query(description="Language of names. Default: the first of `sl`, `en` in `Accept-Language`, else `en`."),
    ] = None,
) -> str:
    if lang:
        return lang
    wanted: list[tuple[float, int, str]] = []
    for part in request.headers.get("accept-language", "").split(","):
        tag, _, weight = part.strip().partition(";q=")
        try:
            wanted.append((-float(weight or 1), len(wanted), tag[:2].lower()))
        except ValueError:
            continue
    return next((tag for _, _, tag in sorted(wanted) if tag in LANGUAGES), "en")


Lang = Annotated[str, Depends(get_lang)]


def named(row: dict[str, Any], lang: str) -> str | None:
    """The name in the caller's language where there is one, else the other."""
    first, second = ("name_sl", "name_en") if lang == "sl" else ("name_en", "name_sl")
    return row.get(first) or row.get(second)


# ------------------------------------------------------------------ pages of a list
@dataclasses.dataclass(frozen=True)
class Page:
    limit: int
    after: int

    def cut(self, rows: list[dict[str, Any]], id_column: str) -> tuple[list[dict[str, Any]], str | None]:
        """The rows of this page (the query asked for one more) and the cursor of the next, if any."""
        if len(rows) <= self.limit:
            return rows, None
        rows = rows[: self.limit]
        return rows, base64.urlsafe_b64encode(str(rows[-1][id_column]).encode()).decode().rstrip("=")


def get_page(
    limit: Annotated[int, Query(ge=1, le=1000, description="Items per page.")] = 100,
    cursor: Annotated[str | None, Query(description="`next` of the page before; leave out for the first.")] = None,
) -> Page:
    if cursor is None:
        return Page(limit, 0)
    try:
        return Page(limit, int(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()))
    except (ValueError, binascii.Error, UnicodeDecodeError):
        raise Problem(400, "The cursor is not one this API gave out.") from None


Paging = Annotated[Page, Depends(get_page)]


# ------------------------------------------------------------------ times and places
def utc(when: dt.datetime | None) -> dt.datetime | None:
    """A time as given in a request: without a zone it is UTC."""
    if when is None:
        return None
    return when.replace(tzinfo=dt.UTC) if when.tzinfo is None else when.astimezone(dt.UTC)


def box(text: str | None) -> tuple[float, float, float, float] | None:
    """``west,south,east,north`` in degrees."""
    if text is None:
        return None
    try:
        w, s, e, n = (float(v) for v in text.split(","))
    except ValueError:
        raise Problem(422, "bbox is west,south,east,north in degrees.") from None
    if not (-180 <= w <= e <= 180 and -90 <= s <= n <= 90):
        raise Problem(422, "bbox is west,south,east,north in degrees, west of east and south of north.")
    return w, s, e, n


Towns = Annotated[
    list[Annotated[int, Field(ge=1, le=2**63 - 1)]] | None,
    Query(
        alias="municipality",
        max_length=30,
        description="Entity id of a municipality: only what lies in it, or crosses it. May be repeated.",
    ),
]


# ------------------------------------------------------------------ attribution
def credits(request: Request, db: Db, source_ids: Any, whole: bool = False) -> list[dict[str, Any]]:
    """Who to credit for an answer made from these sources (their licences ask for it). ``whole``: also those behind
    parts of a source that few answers show, such as the landslide map."""
    state = request.app.state
    if state.credits is None or state.credits[0] < dt.datetime.now(dt.UTC).timestamp() - CREDITS_TTL_S:
        state.credits = (dt.datetime.now(dt.UTC).timestamp(), system.source_credits(db.conn))
    table = state.credits[1]
    found = [table[i] for i in sorted({int(i) for i in source_ids if i is not None}) if i in table]
    return sorted(
        (
            {
                "source": c["name"],
                "title": c["title"],
                "attribution": c["attribution"] if whole else c["credit"] or c["attribution"],
                "licence": c["licence"],
                "licence_url": c["licence_url"],
            }
            for c in found
        ),
        key=lambda c: c["source"],
    )
