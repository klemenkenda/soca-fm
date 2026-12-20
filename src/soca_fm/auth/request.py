"""From what a request carries to an Access: the one call of ``api/deps.py`` (plan 08).

    access = auth.resolve(conn, session_cookie=cookies.get(auth.SESSION_COOKIE),
                          bearer=token_from_the_Authorization_header, ip=client_ip)

- Nothing shown: anonymous.
- A bearer token: its owner within the token's scopes; a bad one raises AuthError (answer 401).
  A token wins over a cookie.
- A session cookie: its person; a dead one gives anonymous with ``clear_cookie`` set, so that a
  public page still loads for somebody whose session ran out.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Mapping
from typing import Any

import psycopg

from . import access as access_
from . import sessions, tokens
from .access import Access
from .errors import AuthError

Conn = psycopg.Connection[Any]

# "__Host-": the browser accepts the cookie only with Secure, Path=/ and no Domain
SESSION_COOKIE = "__Host-sid"
STATE_COOKIE = "__Host-login"
COOKIE_ATTRS: dict[str, Any] = {"secure": True, "httponly": True, "samesite": "lax", "path": "/"}
SESSION_MAX_AGE = int(sessions.ABSOLUTE.total_seconds())
STATE_MAX_AGE = 600

CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "soca"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def resolve(conn: Conn, session_cookie: str | None = None, bearer: str | None = None, ip: str | None = None) -> Access:
    if bearer:
        user_id, scopes = tokens.owner_of(conn, bearer, ip)
        return access_.for_user(conn, user_id, via="token", scopes=scopes)
    if session_cookie:
        found = sessions.user_of(conn, session_cookie)
        if found is None:
            return Access.anonymous(clear_cookie=True)
        try:
            return access_.for_user(conn, found[0], session=found[1], second_factor=found[2])
        except AuthError:
            return Access.anonymous(clear_cookie=True)
    return Access.anonymous()


def csrf_ok(method: str, headers: Mapping[str, str], access: Access) -> bool:
    """Whether a request may change state. Only requests that ride on the session cookie need the header:
    another site can make the browser send the cookie, but cannot add a header without our CORS consent."""
    if method.upper() in SAFE_METHODS or access.via != "session":
        return True
    lowered = {k.lower(): v for k, v in headers.items()}
    return lowered.get(CSRF_HEADER) == CSRF_VALUE


class Limiter:
    """At most ``limit`` tries per ``window`` seconds per key, in this process's memory (plan 17 step 12).

    For the login callbacks and the invitation link: ``if not auth.login_limiter.allow(ip): 429``.
    """

    def __init__(self, limit: int = 10, window: float = 60.0) -> None:
        self.limit, self.window = limit, window
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            if len(self._hits) > 10_000:  # forget the idle before the table grows without end
                self._hits = {k: v for k, v in self._hits.items() if v and v[-1] > now - self.window}
            hits = [t for t in self._hits.get(key, ()) if t > now - self.window]
            allowed = len(hits) < self.limit
            if allowed:
                hits.append(now)
            self._hits[key] = hits
            return allowed


login_limiter = Limiter()
