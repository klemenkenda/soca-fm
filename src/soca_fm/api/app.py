"""The application: routers under ``/api/v1``, problem JSON for every failure, one log line per request.

    app = create_app()                      # what uvicorn serves (``python -m soca_fm.api``)
    app = create_app(listen=False)          # tests: no thread that waits for the loader's messages

Nothing is opened at import or in ``create_app``: the pool on the first query, the listener when the
server starts. Workers are separate processes (spawned on Windows), each with its own of everything.
"""

from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, MutableMapping
from typing import Any

from fastapi import FastAPI

from soca_fm.config import Settings, get_settings, value
from soca_fm.store import db as store_db

from . import PREFIX, assistant, cache, errors, limits, routers
from .access import SESSION_COOKIE

log = logging.getLogger("soca_fm.api.request")

SLOW_S = 1.0
VERSION = "1.0.0"
DESCRIPTION = """
Sources, entities, series and their values from the SOCA-DT store.

- **Time** is ISO 8601 in UTC with `Z`, in and out. A range has `start` inclusive and `end` exclusive.
- **Lists** take `limit` and `cursor` and answer `{"items": [...], "next": "..."}`; pass `next` as the
  `cursor` of the following page.
- **Errors** are problem JSON (RFC 9457).
- **Names** come in the language of `Accept-Language` or `?lang=sl|en`.
- **Attribution**: answers name the sources they were made from; show it with the data.
- What a caller may not see answers exactly as what does not exist: 404.
"""

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]

_CLEAR_COOKIE = f"{SESSION_COOKIE}=; Max-Age=0; Path=/; Secure; HttpOnly; SameSite=Lax".encode()


class Observe:
    """One line per request: method, path template, status, milliseconds, user, bytes; a request of
    over a second is a warning. Also takes back a session cookie that is no longer good."""

    def __init__(self, app: Callable[[Scope, Receive, Send], Awaitable[None]]) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started, seen = time.perf_counter(), {"status": 500, "bytes": 0}

        async def observed(message: Message) -> None:
            if message["type"] == "http.response.start":
                seen["status"] = message["status"]
                access = scope.get("state", {}).get("access")
                if access is not None and access.clear_cookie:
                    message["headers"] = [*message.get("headers", []), (b"set-cookie", _CLEAR_COOKIE)]
            elif message["type"] == "http.response.body":
                seen["bytes"] += len(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, receive, observed)
        finally:
            took = time.perf_counter() - started
            template = getattr(scope.get("route"), "path", None)  # no ids, no arguments
            if template and not template.startswith(PREFIX) and scope["path"].startswith(PREFIX):
                template = PREFIX + template  # a route of an included router knows only its own part
            access = scope.get("state", {}).get("access")
            log.log(
                logging.WARNING if took > SLOW_S else logging.INFO,
                "%s %s %d %.1fms user=%s bytes=%d",
                scope["method"],
                template or "(no route)",
                seen["status"],
                took * 1000,
                getattr(access, "user_id", None) or "-",
                seen["bytes"],
            )


def create_app(settings: Settings | None = None, *, listen: bool = True) -> FastAPI:
    settings = settings or get_settings()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        threads: list[cache.Listener | cache.Kept] = []
        if listen and settings.database_url:
            threads = [cache.Listener(app.state.cache, settings.database_url), app.state.map_base]
            for thread in threads:
                thread.start()
        try:
            async with assistant.running(app):
                yield
        finally:
            for thread in threads:
                thread.stop()
            store_db.close()

    app = FastAPI(
        title="SOCA-DT API",
        version=VERSION,
        description=DESCRIPTION,
        openapi_url=f"{PREFIX}/openapi.json",
        docs_url=f"{PREFIX}/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.cache = cache.Cache()
    app.state.map_base = routers.maps.kept_base()
    app.state.buckets = limits.Buckets()
    # requests per minute; the settings are for a measurement or an emergency, the defaults are the plan's
    app.state.anonymous_per_minute = int(value("SOCA_FM_API_RATE_ANONYMOUS") or limits.ANONYMOUS_PER_MINUTE)
    app.state.authenticated_per_minute = int(value("SOCA_FM_API_RATE_AUTHENTICATED") or limits.AUTHENTICATED_PER_MINUTE)
    app.state.credits = None  # (when read, {source_id: who to credit})
    errors.install(app)
    for router in routers.ALL:
        app.include_router(router, prefix=PREFIX)
    assistant.install(app)  # /mcp: the same questions for an assistant (D-185)
    app.add_middleware(Observe)
    return app
