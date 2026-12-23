"""Answers kept for a while: the serialised, compressed body and its ETag (plan 08 steps 8 and 9).

    return cache.respond(request, access, ttl=15, live=True, build=lambda: (payload, source_ids))

The key is the path, the query in a fixed order, what the caller may see (``access.cache_key``) and
whatever the handler adds (the language, the body of a POST). Callers who may see the same data
share an entry; nobody is ever given an entry made for somebody who may see more.

The cache lives in one worker process. A ``live`` entry (the latest values, a range without an end)
is dropped when the loader says that new values of one of its sources are in (``NOTIFY obs_loaded``);
without that message it simply runs out after its time.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import decimal
import gzip
import hashlib
import json
import logging
import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable, Iterable
from typing import Any

import numpy as np
import psycopg
from starlette.requests import Request
from starlette.responses import Response

from .access import SESSION_COOKIE

log = logging.getLogger(__name__)

JSON = "application/json"
VARY = "Accept-Encoding, Accept-Language, Cookie"
COMPRESS_FROM = 1024  # bytes; smaller bodies are not worth it
MAX_BYTES = 256 * 1024 * 1024
MAX_ENTRIES = 5000
CHANNEL = "obs_loaded"

# time-to-live per kind of answer, in seconds
TTL_LATEST = 15
TTL_ALERTS = 10
TTL_LIST = 300
TTL_DATA_OPEN = 30
TTL_DATA_PAST = 3600


# ------------------------------------------------------------------ JSON
# The standard library writes it, not orjson: orjson has open memory-safety advisories in dumps and
# loads with no fixed release (D-037), and a serialiser that can put one caller's data into
# another's answer is not worth its speed.
def _time(when: dt.datetime) -> str | None:
    """A time in UTC with Z; without a zone it is UTC already. Fractions of a second only when there are some."""
    if when != when:  # pandas' NaT
        return None
    if when.tzinfo is not None:
        when = when.astimezone(dt.UTC).replace(tzinfo=None)
    return when.isoformat() + "Z"


def _array(values: np.ndarray[Any, Any]) -> list[Any]:
    """A numpy array as a list: times as text in UTC, numbers as they are, what is not a number as null."""
    if values.dtype.kind == "M":
        micro = values.astype("datetime64[us]")
        missing = np.isnat(micro)
        whole = not (micro[~missing].astype("int64") % 1_000_000).any()
        text = np.datetime_as_string(micro, unit="s" if whole else "us", timezone="UTC").tolist()
        return [None if gone else t for t, gone in zip(text, missing.tolist(), strict=True)] if missing.any() else text
    if values.dtype.kind == "f":
        bad = ~np.isfinite(values)
        if bad.any():
            boxed = values.astype(object)
            boxed[bad] = None
            return boxed.tolist()  # type: ignore[no-any-return]
    return values.tolist()  # type: ignore[no-any-return]


def _default(value: Any) -> Any:
    if isinstance(value, dt.datetime):
        return _time(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, np.ndarray):
        return _array(value)
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, dt.timedelta):
        return value.total_seconds()
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    raise TypeError(type(value).__name__)


def _finite(value: Any) -> Any:
    """The same structure with NaN and the infinities as None: JSON has no word for them."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(v) for v in value]
    if isinstance(value, np.ndarray):
        return _array(value)
    return value


_ENCODER = json.JSONEncoder(default=_default, allow_nan=False, ensure_ascii=False, separators=(",", ":"))


def dumps(payload: Any) -> bytes:
    """JSON as the API writes it: times in UTC with Z, NaN as null, numpy arrays as lists."""
    try:
        return _ENCODER.encode(payload).encode("utf-8")
    except ValueError:  # a NaN or an infinity among the rows: rare, so the copy is made only then
        return _ENCODER.encode(_finite(payload)).encode("utf-8")


@dataclasses.dataclass(frozen=True)
class Entry:
    body: bytes  # gzip when ``compressed``
    compressed: bool
    etag: str
    expires: float  # time.monotonic()
    live: bool
    sources: frozenset[int]
    media_type: str = JSON

    def plain(self) -> bytes:
        return gzip.decompress(self.body) if self.compressed else self.body


def entry(body: bytes, ttl: float, *, live: bool = False, sources: Iterable[int] = (), media_type: str = JSON) -> Entry:
    etag = 'W/"' + hashlib.blake2b(body, digest_size=12).hexdigest() + '"'
    compressed = len(body) >= COMPRESS_FROM
    return Entry(
        gzip.compress(body, 4) if compressed else body,
        compressed,
        etag,
        time.monotonic() + ttl,
        live,
        frozenset(sources),
        media_type,
    )


class Cache:
    def __init__(self, max_bytes: int = MAX_BYTES, max_entries: int = MAX_ENTRIES) -> None:
        self.max_bytes, self.max_entries = max_bytes, max_entries
        self._entries: OrderedDict[Hashable, Entry] = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()
        self.hits = self.misses = 0

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, key: Hashable) -> Entry | None:
        with self._lock:
            found = self._entries.get(key)
            if found is not None and found.expires <= time.monotonic():
                self._drop(key)
                found = None
            if found is None:
                self.misses += 1
            else:
                self.hits += 1
            return found

    def put(self, key: Hashable, value: Entry) -> None:
        if len(value.body) > self.max_bytes // 8:  # one answer must not push everything else out
            return
        with self._lock:
            self._drop(key)
            self._entries[key] = value
            self._bytes += len(value.body)
            if len(self._entries) > self.max_entries or self._bytes > self.max_bytes:
                now = time.monotonic()
                for k in [k for k, v in self._entries.items() if v.expires <= now]:
                    self._drop(k)
            while len(self._entries) > self.max_entries or self._bytes > self.max_bytes:
                self._drop(next(iter(self._entries)))  # the oldest

    def _drop(self, key: Hashable) -> None:
        gone = self._entries.pop(key, None)
        if gone is not None:
            self._bytes -= len(gone.body)

    def invalidate(self, source_id: int | None = None) -> int:
        """Drop the live entries made from this source (None: all live entries). Returns how many."""
        with self._lock:
            stale = [k for k, v in self._entries.items() if v.live and (source_id is None or source_id in v.sources)]
            for k in stale:
                self._drop(k)
            return len(stale)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._bytes = 0


def key_of(request: Request, access: Any, *extra: Hashable) -> Hashable:
    return (request.url.path, tuple(sorted(request.query_params.multi_items())), access.cache_key, *extra)


def _matches(header: str | None, etag: str) -> bool:
    if not header:
        return False
    wanted = {t.strip().removeprefix("W/") for t in header.split(",")}
    return "*" in wanted or etag.removeprefix("W/") in wanted


def keeping(request: Request, left: int, keep: bool = True) -> dict[str, str]:
    """What the caller's browser may do with the answer (D-181). Judged by what the request carries, not by what it
    was allowed, so an answer to somebody who is known is never one that may be given again without asking.

    A token: kept by nobody. A session: kept, but asked about each time, so that a login, a logout or a changed grant
    counts at once. Neither: kept as long as it is kept here. ``Vary`` has ``Authorization`` only for the first, since
    Chromium asks again for every answer that names it. ``private``: no proxy on the way keeps any of them."""
    if "authorization" in request.headers:
        return {"Cache-Control": "private, no-store", "Vary": f"{VARY}, Authorization"}
    if not keep or SESSION_COOKIE in request.cookies:
        return {"Cache-Control": "private, no-cache", "Vary": VARY}
    return {"Cache-Control": f"private, max-age={left}", "Vary": VARY}


def send(request: Request, access: Any, found: Entry, state: str, keep: bool = True) -> Response:
    """The response for an entry: 304 when the caller has it, compressed when the caller takes that."""
    left = max(0, math.ceil(found.expires - time.monotonic()))
    headers = {"ETag": found.etag, "X-Cache": state, **keeping(request, left, keep)}
    if _matches(request.headers.get("if-none-match"), found.etag):
        return Response(status_code=304, headers=headers)
    if found.compressed and "gzip" in request.headers.get("accept-encoding", "").lower():
        headers["Content-Encoding"] = "gzip"
        return Response(found.body, headers=headers, media_type=found.media_type)
    return Response(found.plain(), headers=headers, media_type=found.media_type)


def respond(
    request: Request,
    access: Any,
    *,
    ttl: float,
    build: Callable[[], tuple[Any, Iterable[int]]],
    live: bool = False,
    extra: tuple[Hashable, ...] = (),
    media_type: str = JSON,
    keep: bool = True,
) -> Response:
    """The cached answer, or the one ``build`` makes now. ``build`` gives the payload and the ids of
    the sources it was made from (a payload of bytes is sent as it is); it is not called on a hit, so a
    hit needs no database. ``keep=False``: the caller's browser asks each time."""
    cache: Cache = request.app.state.cache
    key = key_of(request, access, *extra)
    found = cache.get(key)
    if found is not None:
        return send(request, access, found, "hit", keep)
    payload, sources = build()
    body = payload if isinstance(payload, bytes) else dumps(payload)  # bytes: a document already made (CAP)
    made = entry(body, ttl, live=live, sources=sources, media_type=media_type)
    cache.put(key, made)
    return send(request, access, made, "miss", keep)


# ------------------------------------------------------------------ an answer made ahead
class Kept(threading.Thread):
    """One slow answer that is the same for everybody, made before anybody asks for it.

    Started, it makes the answer at once and again ``ahead`` seconds before it runs out; while that
    goes on the old one is given. When there is none, or without the thread (tests), the first who asks
    makes it and the others wait for that one. ``build`` may only read what everybody may see."""

    def __init__(
        self, name: str, ttl: float, build: Callable[[], Any], *, ahead: float = 600.0, retry_s: float = 60.0
    ) -> None:
        super().__init__(name=f"api-kept-{name}", daemon=True)
        self.what, self.ttl, self.build, self.ahead, self.retry_s = name, ttl, build, ahead, retry_s
        self._entry: Entry | None = None
        self._making = threading.Lock()
        self._halt = threading.Event()

    def _current(self) -> Entry | None:
        found = self._entry
        return found if found is not None and found.expires > time.monotonic() else None

    def _make(self) -> Entry:
        self._entry = made = entry(dumps(self.build()), self.ttl)
        return made

    def get(self) -> tuple[Entry, str]:
        """The answer, and whether it was there (``hit``) or was made for this call (``miss``)."""
        found = self._current()
        if found is not None:
            return found, "hit"
        with self._making:
            found = self._current()  # made while this call waited
            return (found, "hit") if found is not None else (self._make(), "miss")

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        while not self._halt.is_set():
            wait = max(self.ttl - self.ahead, 0.0)
            try:
                started = time.perf_counter()
                with self._making:
                    self._make()
                log.info("%s made ahead in %.1f s", self.what, time.perf_counter() - started)
            except Exception as exc:  # whatever it was, the next who asks makes it, or sees the error
                wait = self.retry_s
                if not self._halt.is_set():
                    log.warning("%s: %s; trying again in %.0f s", self.what, type(exc).__name__, wait)
            self._halt.wait(wait)


# ------------------------------------------------------------------ the loader's message
class Listener(threading.Thread):
    """Waits for ``NOTIFY obs_loaded, '<source name>'`` and drops that source's live entries.

    Its own connection, outside the pool. When the database is away it tries again every few
    seconds; nothing depends on it, an entry that is not dropped still runs out.
    """

    def __init__(self, cache: Cache, url: str, retry_s: float = 5.0) -> None:
        super().__init__(name="api-cache-listener", daemon=True)
        self.cache, self.url, self.retry_s = cache, url, retry_s
        self.ready = threading.Event()  # set while it listens
        self._halt = threading.Event()

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        while not self._halt.is_set():
            try:
                with psycopg.connect(self.url, autocommit=True, connect_timeout=10) as conn:
                    ids = {name: int(i) for i, name in conn.execute("SELECT source_id, name FROM source")}
                    conn.execute(f"LISTEN {CHANNEL}")
                    self.cache.invalidate()  # whatever was said while nobody listened
                    self.ready.set()
                    while not self._halt.is_set():
                        # a list: while the generator is open it holds the connection's lock, and a query
                        # from inside the loop would wait for it for ever
                        for note in list(conn.notifies(timeout=1.0, stop_after=1)):
                            if note.payload not in ids:  # a source registered since: read them again
                                ids = {name: int(i) for i, name in conn.execute("SELECT source_id, name FROM source")}
                            self.cache.invalidate(ids.get(note.payload))
            except psycopg.Error as exc:
                log.warning("cache listener: %s; trying again in %.0f s", type(exc).__name__, self.retry_s)
            finally:
                self.ready.clear()
            self._halt.wait(self.retry_s)
