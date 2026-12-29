"""HTTP for all connectors: the session, one retry loop, and the redaction of credentials (plan 09).

    sess = get_session()
    r = fetch(sess, url, params=..., attempts=4, backoff=20)          # transient errors retried
    r = fetch(sess, url, quota_wait=lambda r: 3600 if r.status_code == 429 else None)

``fetch`` returns the last response; the caller decides what a 404 means. It raises ``FetchError``
only when no response came at all. Its messages never contain the query string.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.exceptions import MaxRetryError, ProtocolError
from urllib3.util.retry import Retry

USER_AGENT = "soca-fm-ingest/0.1 (research time-series downloader)"
TRANSIENT = (500, 502, 503, 504, 599)

log = logging.getLogger("soca_fm.ingest")

# Hooks installed on every session (common adds the provenance hook here).
RESPONSE_HOOKS: list = []

# --------------------------------------------------------------------------- redaction
# Names of query parameters, form fields and JSON keys whose values are never recorded: an exact
# list (compared without case, "-" and "_") plus anything that says it is a secret.
SECRET_NAMES = frozenset(
    n.replace("-", "").replace("_", "").lower()
    for n in (
        "token",
        "securityToken",
        "access_token",
        "refresh_token",
        "id_token",
        "apikey",
        "api_key",
        "key",
        "x-key",
        "subscription-key",
        "password",
        "passwd",
        "pwd",
        "pass",
        "client_secret",
        "client_id",
        "sig",
        "signature",
        "X-Amz-Signature",
        "X-Amz-Credential",
        "X-Amz-Security-Token",
        "credential",
        "credentials",
        "authorization",
        "auth",
        "session",
        "sessionid",
        "session_id",
        "cookie",
        "username",
        "user",
        "login",
        "email",
    )
)
_SECRET_PART = re.compile(r"(?i)(secret|passw|token)")


def is_secret_name(name) -> bool:
    """True for a parameter name whose value must not be written anywhere."""
    n = str(name)
    return n.replace("-", "").replace("_", "").lower() in SECRET_NAMES or bool(_SECRET_PART.search(n))


def redact_url(url: str) -> str:
    """URL without credentials: drops ``user:pass@`` and the values of secret query parameters
    (``securityToken``, ``apikey``, ``X-Amz-Signature``, SAS ``sig``, ...). The rest of the query
    string is kept byte for byte."""
    try:
        p = urlsplit(url)
    except ValueError:
        return url
    netloc = p.netloc.rsplit("@", 1)[-1]
    query = (
        "&".join(
            (part.split("=", 1)[0] + "=REDACTED") if "=" in part and is_secret_name(part.split("=", 1)[0]) else part
            for part in p.query.split("&")
        )
        if p.query
        else ""
    )
    return urlunsplit((p.scheme, netloc, p.path, query, ""))


def redact_obj(obj):
    """Copy of a JSON-like object with the values of secret keys replaced."""
    if isinstance(obj, dict):
        return {k: ("REDACTED" if is_secret_name(k) else redact_obj(v)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact_obj(v) for v in obj]
    return obj


def _where(url: str) -> str:
    """Host and path of a URL, for messages: never the query string."""
    try:
        p = urlsplit(url)
        return f"{p.netloc.rsplit('@', 1)[-1]}{p.path}"
    except ValueError:
        return "?"


# --------------------------------------------------------------------------- session
def get_session(retries: int = 5, backoff: float = 1.5, retry_429: bool = True) -> requests.Session:
    """requests.Session with retry/backoff on transient errors (and 429 unless
    ``retry_429=False``, for APIs whose 429 means a long quota window)."""
    return _with_retry(
        requests.Session(),
        Retry(
            total=retries,
            backoff_factor=backoff,
            status_forcelist=((429,) if retry_429 else ()) + (500, 502, 503, 504),
            respect_retry_after_header=retry_429,  # else urllib3 silently sleeps on 429 Retry-After
            allowed_methods=frozenset({"GET", "POST", "HEAD"}),
            raise_on_status=False,  # return the final response; callers check status
        ),
    )


def _with_retry(s: requests.Session, retry: Retry) -> requests.Session:
    adapter = HTTPAdapter(max_retries=retry, pool_maxsize=16)
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    s.headers["User-Agent"] = USER_AGENT
    for hook in RESPONSE_HOOKS:
        s.hooks["response"].append(hook)
    return s


CALM_PAUSE_S = 10.0


class _Once(Retry):
    """One repeat, after a pause (urllib3 makes the first one at once)."""

    def get_backoff_time(self) -> float:
        return CALM_PAUSE_S if self.history else 0.0


class _OnceIfDropped(_Once):
    """``_Once``, but of the errors only a connection that broke off is repeated: no timeout, no bad certificate."""

    def increment(self, method=None, url=None, response=None, error=None, _pool=None, _stacktrace=None):  # type: ignore[no-untyped-def]
        if error is not None and not isinstance(error, ProtocolError):
            raise MaxRetryError(_pool, url, error) from error  # requests knows this one
        return super().increment(method, url, response, error, _pool, _stacktrace)


class Refused(requests.RequestException):
    """The host has answered 429 in this run: it is not asked again."""


class _CalmSession(requests.Session):
    def __init__(self) -> None:
        super().__init__()
        self.refused: set[str] = set()

    def send(self, request: requests.PreparedRequest, **kw: Any) -> requests.Response:
        host = urlsplit(request.url or "").netloc
        if host in self.refused:
            raise Refused(f"{host} has answered 429 in this run: not asked again")
        r = super().send(request, **kw)
        if r.status_code == 429:
            self.refused.add(host)
        return r


def calm_session(*, only_dropped: bool = False) -> requests.Session:
    """For web pages and feeds whose owner promises nothing: one repeat after some seconds on a 5xx or a lost
    connection, none on a 429, after which this session asks that host for nothing more. A loop that runs for ever makes a
    new one for each round. With ``only_dropped`` a timeout, a closed port or a bad certificate is not repeated either."""
    return _with_retry(
        _CalmSession(),
        (_OnceIfDropped if only_dropped else _Once)(
            total=1,
            status_forcelist=(500, 502, 503, 504),
            respect_retry_after_header=False,
            allowed_methods=frozenset({"GET", "POST", "HEAD"}),
            raise_on_status=False,
        ),
    )


# --------------------------------------------------------------------------- one retry loop
class FetchError(RuntimeError):
    """No usable response after all attempts. The message has no query string."""


def _error_name(e: BaseException) -> str:
    """The class of an error and of the one at its root: ``ConnectionError (ConnectionResetError)``. requests says
    ConnectionError for a reset, a closed port and a failed name lookup alike. Names only: the texts hold the address with
    its query. ``__context__`` is not followed, as it can be an error the caller was handling, not a reason."""
    root, seen = e, {id(e)}
    while True:
        inner = (root.__cause__, getattr(root, "reason", None), *root.args)
        deeper = next((x for x in inner if isinstance(x, BaseException) and id(x) not in seen), None)
        if deeper is None:
            break
        root = deeper
        seen.add(id(root))
    first, last = type(e).__name__, type(root).__name__
    return first if first == last else f"{first} ({last})"


def fetch(
    session: requests.Session,
    url: str,
    *,
    method: str = "GET",
    attempts: int = 3,
    backoff: float | Callable[[int], float] = 20.0,
    retry_on: Iterable[int] = TRANSIENT,
    retry_if: Callable[[requests.Response], object] | None = None,
    quota_wait: Callable[[requests.Response], float | None] | None = None,
    max_quota_waits: int = 48,
    limiter=None,
    sleep: Callable[[float], None] = time.sleep,
    **kw,
) -> requests.Response:
    """One request, repeated on transient failures.

    ``attempts``   tries in all (on top of the session's own quick retries).
    ``backoff``    seconds before try n+1: a number (times 1, 2, 3, ...) or a function of the try number.
    ``retry_on``   status codes that count as transient.
    ``retry_if``   called with a response that is not transient by status; a true result (its text is
                   logged) means "try again", e.g. an error message sent with HTTP 200.
    ``quota_wait`` called with every response; a number means "the quota is used up, wait that many
                   seconds and ask again". Such waits do not count as attempts.
    ``limiter``    a ``RateLimiter`` entered around each request.
    Other arguments go to ``session.request`` (``params``, ``headers``, ``json``, ``timeout``...).

    Returns the last response, whatever its status. Raises ``FetchError`` when every try ended
    without a response."""
    retry_on = tuple(retry_on)
    kw.setdefault("timeout", 120)
    wait = backoff if callable(backoff) else (lambda n: backoff * (n + 1))
    r, err, n, quota_waits = None, None, 0, 0
    while n < attempts:
        r, err = None, None
        try:
            if limiter is not None:
                with limiter:
                    r = session.request(method, url, **kw)
            else:
                r = session.request(method, url, **kw)
        except requests.RequestException as e:
            err = _error_name(e)
        if r is not None and quota_wait is not None:
            pause = quota_wait(r)
            if pause:
                quota_waits += 1
                if quota_waits > max_quota_waits:
                    return r
                log.info("%s: quota used up, waiting %.0f min", _where(url), pause / 60)
                from .common import report_waiting, report_working

                report_waiting("waiting", "quota of the provider used up", pause)
                sleep(pause)
                report_working()
                continue
        why = None
        if r is None:
            why = err
        elif r.status_code in retry_on:
            why = f"HTTP {r.status_code}"
        elif retry_if is not None:
            again = retry_if(r)
            why = (again if isinstance(again, str) else "the answer asks to retry") if again else None
        if why is None:
            return r
        n += 1
        if n < attempts:
            log.warning("%s: %s, try %d of %d", _where(url), why, n + 1, attempts)
            sleep(wait(n - 1))
    if r is None:
        raise FetchError(f"{_where(url)}: {err} after {attempts} tries")
    return r
