"""The door of ``/mcp`` and the protocol behind it.

The door comes first: Origin, then the token, then the method. Until the token is found good nothing of
the body is read. No session is kept, every request stands for itself, so any worker may answer it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator, MutableMapping
from typing import Any
from urllib.parse import urlsplit

import anyio
import mcp.types as types
from fastapi import FastAPI
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from pydantic import ValidationError
from starlette.requests import Request
from starlette.routing import Route

from soca_fm.config import value

from .. import cache, errors
from ..deps import _bearer
from . import tools
from .ask import Api, Refused

log = logging.getLogger(__name__)

BODY_MAX = 256 * 1024  # bytes of a question
TOOL_S = 50  # the site in front waits 65 s
# Questions of all assistants together that run at once in one process. Each holds a connection to the
# database, and the process has 10 (``store.db.pool``): the others stay free for the pages.
AT_ONCE = 3
_PASSED_ON = ("retry-after", "www-authenticate")


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


async def _list(ctx: Any, params: Any) -> types.ListToolsResult:
    return types.ListToolsResult(
        tools=[
            types.Tool(
                name=t.name,
                title=t.title,
                description=t.description,
                input_schema=t.schema,
                annotations=types.ToolAnnotations(read_only_hint=True, open_world_hint=False),
            )
            for t in tools.ALL.values()
        ]
    )


def _said(text: str, wrong: bool = False) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=wrong)


async def _answer(api: Api, name: str, arguments: dict[str, Any]) -> types.CallToolResult:
    tool = tools.ALL.get(name)
    if tool is None:
        return _said(f"No such tool. There are: {', '.join(tools.ALL)}.", wrong=True)
    try:
        args = tool.args.model_validate(arguments)
    except ValidationError as exc:
        # what was wrong, without the value that was sent
        wrong = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in exc.errors()[:10])
        return _said(f"The arguments cannot be used. {wrong}", wrong=True)
    try:
        with anyio.fail_after(TOOL_S):
            body = await tool.run(api, args)
    except TimeoutError:
        return _said("This took too long. Ask for less: a shorter time, or a coarser step.", wrong=True)
    except Refused as exc:
        if exc.status == 404:
            return _said(f"{exc.detail} It does not exist, or this token may not see it.", wrong=True)
        if exc.status == 429:
            return _said(f"Too many requests. Wait {exc.headers.get('retry-after', '60')} seconds.", wrong=True)
        if exc.status >= 500:
            return _said(f"{exc.detail} Try again later.", wrong=True)
        return _said(exc.detail, wrong=True)
    return _said(cache.dumps(body).decode())


async def _call(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
    api: Api = ctx.request.state.api
    started = time.perf_counter()
    outcome = "failed"
    try:
        answer = await _answer(api, params.name, dict(params.arguments or {}))
        outcome = "refused" if answer.is_error else "ok"
        return answer
    except Exception as exc:  # the text of an exception is for the log, not for the caller
        log.error("tool failed: %s", type(exc).__name__, exc_info=exc)
        return _said("Something went wrong on our side.", wrong=True)
    finally:
        log.info(
            "tool %s %s %.0fms user=%s",
            params.name if params.name in tools.ALL else "(unknown)",
            outcome,
            (time.perf_counter() - started) * 1000,
            getattr(api.state.get("access"), "user_id", None) or "-",
        )


class Door:
    """The ASGI application at ``/mcp``."""

    def __init__(self, app: FastAPI, path: str) -> None:
        self.app, self.path = app, path
        self.manager: StreamableHTTPSessionManager | None = None
        self.slots = asyncio.Semaphore(AT_ONCE)
        self.server = Server(
            "soca-dt",
            title="SOCA-DT",
            version=app.version,
            instructions=tools.INSTRUCTIONS,
            on_list_tools=_list,
            on_call_tool=_call,
        )

    @contextlib.asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        manager = StreamableHTTPSessionManager(
            app=self.server, json_response=True, stateless=True, max_request_body_size=BODY_MAX
        )
        async with manager.run():
            self.manager, self.slots = manager, asyncio.Semaphore(AT_ONCE)
            try:
                yield
            finally:
                self.manager = None

    async def _let_in(self, request: Request) -> Api:
        """The API as this caller sees it, or the Problem that is the answer."""
        origin = request.headers.get("origin")
        if origin is not None and origin.lower() != _origin(value("SOCA_FM_SITE_URL")):
            raise errors.Problem(403, "Not from this page.")
        bearer = _bearer(request.headers.get("authorization"))
        if bearer is None:  # a session cookie does not do: a page of somebody else could make a browser send it
            raise errors.Problem(401, "Send an API token.", headers={"WWW-Authenticate": "Bearer"})
        api = Api(self.app, bearer, request.client.host if request.client else None)
        try:
            await api.get("/auth/me")
        except Refused as exc:
            passed = {k: v for k, v in exc.headers.items() if k.lower() in _PASSED_ON}
            raise errors.Problem(exc.status, exc.detail, headers=passed) from None
        api.slots = self.slots
        return api

    async def __call__(self, scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        async def unkept(message: MutableMapping[str, Any]) -> None:
            if message["type"] == "http.response.start":
                kept = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                message["headers"] = [*kept, (b"cache-control", b"no-store")]
            await send(message)

        scope["route"] = self  # its path, for the request's line in the log
        request = Request(scope)
        try:
            api = await self._let_in(request)
            request.state.api = api
            request.state.access = api.state.get("access")  # for the request's line in the log
            if request.method != "POST":
                raise errors.Problem(405, headers={"Allow": "POST"})
            if self.manager is None:
                raise errors.Problem(503, "Not started.", headers={"Retry-After": "10"})
        except errors.Problem as problem:
            await errors.response(request, problem)(scope, receive, unkept)
            return
        await self.manager.handle_request(scope, receive, unkept)


def install(app: FastAPI, path: str) -> Door:
    logging.getLogger("mcp").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it writes whole addresses, with what was asked
    door = Door(app, path)
    app.router.routes.append(Route(path, endpoint=door, include_in_schema=False))
    return door


__all__ = ["BODY_MAX", "Door", "install"]
