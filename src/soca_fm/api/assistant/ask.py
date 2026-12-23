"""Questions to our own ``/api/v1``, asked inside this process with the caller's token and address.

The request goes through the whole application, as one from outside: the token is looked up again, the
request counts towards the caller's allowance, the same queries run and the same line is logged. Only the
paths of ``ROUTES`` can be asked, and what is put into a path is an id or a plain name.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import re
from collections.abc import Mapping
from typing import Any

import httpx
from starlette.types import ASGIApp

from .. import PREFIX

# every address a tool may ask; nothing here writes
ROUTES = frozenset(
    {
        "/alerts",
        "/alerts/areas",
        "/auth/me",
        "/catalogue",
        "/entities",
        "/entities/types",
        "/entities/{id}",
        "/events",
        "/events/types",
        "/events/{id}",
        "/forecasts/warnings",
        "/latest",
        "/quantities",
        "/series",
        "/series/latest",
        "/series/{id}/rules",
        "/sources",
        "/dashboards",
        "/dashboards/{id}",
        "/events/density",
        "/events/summary",
        "/forecasts",
        "/forecasts/{id}/series",
        "/indicators",
        "/indicators/{id}",
        "/ops/history",
        "/ops/ingest",
        "/ops/jobs",
        "/ops/jobs/{id}/log",
        "/ops/machines",
        "/series/{id}/forecast",
        "/status",
    }
)
QUERY = "/data/query"  # the one POST: it reads, its question is only too long for an address
_PLAIN = re.compile(r"[A-Za-z0-9_-]{1,80}")


class Refused(Exception):
    """The API did not answer with data. ``detail`` is its own sentence, fit to be shown."""

    def __init__(self, status: int, detail: str, headers: Mapping[str, str] | None = None) -> None:
        super().__init__(detail)
        self.status, self.detail, self.headers = status, detail, dict(headers or {})


def path_of(route: str, **ids: int | str) -> str:
    if route not in ROUTES and route != QUERY:
        raise ValueError(f"not a route that is asked: {route}")
    for name, value in ids.items():
        if not _PLAIN.fullmatch(str(value)):
            raise Refused(422, f"{name} is not an id.")
        route = route.replace(f"{{{name}}}", str(value))
    if "{" in route:
        raise ValueError(f"an id is missing: {route}")
    return PREFIX + route


def _text(value: Any) -> Any:
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    return [_text(v) for v in value] if isinstance(value, list) else value


class Api:
    """The API as one caller sees it."""

    def __init__(self, app: ASGIApp, bearer: str, ip: str | None) -> None:
        self._app, self._ip = app, ip
        self._headers = {"Authorization": f"Bearer {bearer}", "Accept-Encoding": "identity"}
        self.state: dict[str, Any] = {}  # of the last request: who asked, for the log
        self._classes: dict[str, str] | None = None
        # how many questions of all assistants run at once in this process; None: not counted (the door)
        self.slots: asyncio.Semaphore | None = None

    async def _inner(self, scope: Any, receive: Any, send: Any) -> None:
        scope["client"] = (self._ip, 0) if self._ip else None
        scope["state"] = self.state
        await self._app(scope, receive, send)

    async def _send(self, method: str, path: str, **kw: Any) -> Any:
        transport = httpx.ASGITransport(app=self._inner, raise_app_exceptions=False)
        async with (
            self.slots or contextlib.nullcontext(),
            httpx.AsyncClient(transport=transport, base_url="http://api.invalid", headers=self._headers) as http,
        ):
            answer = await http.request(method, path, **kw)
        if answer.status_code == 200:
            return answer.json()
        try:
            problem = answer.json()
        except ValueError:
            problem = {}
        detail = str(problem.get("detail") or problem.get("title") or "The API did not answer.")
        wrong = [f"{e.get('field')}: {e.get('message')}" for e in problem.get("errors") or []]
        raise Refused(answer.status_code, " ".join([detail, *wrong]), answer.headers)

    async def get(self, route: str, params: Mapping[str, Any] | None = None, **ids: int | str) -> Any:
        """The answer of a route; arguments that are None are left out."""
        given = {k: _text(v) for k, v in (params or {}).items() if v is not None}
        return await self._send("GET", path_of(route, **ids), params=given)

    async def query(self, body: Mapping[str, Any]) -> Any:
        given = {k: _text(v) if isinstance(v, dt.datetime) else v for k, v in body.items() if v is not None}
        return await self._send("POST", path_of(QUERY), json=given)

    async def credited(self, attribution: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Who to credit, each with the access class of the source."""
        if attribution and self._classes is None:
            self._classes = {s["name"]: s["access_class"] for s in (await self.get("/sources"))["items"]}
        return [{**slim(c), "access_class": (self._classes or {}).get(c["source"])} for c in attribution]


def slim(row: Mapping[str, Any], *without: str) -> dict[str, Any]:
    """A row without what is empty: it says nothing and costs the reader."""
    return {k: v for k, v in row.items() if k not in without and v is not None and v != [] and v != {}}
