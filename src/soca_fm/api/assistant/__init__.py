"""``/mcp``: the API for assistants, over the Model Context Protocol (D-185).

    assistant.install(app)               # the route, when the package ``mcp`` is there
    async with assistant.running(app):   # while the application serves

``ask`` asks our own ``/api/v1`` in this process with the caller's token, ``tools`` is what an assistant
is offered, ``server`` is the door and the protocol. Nothing here reads the database: what a caller may
see is decided where it is decided for every other request.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncIterator

from fastapi import FastAPI

log = logging.getLogger(__name__)

PATH = "/mcp"


def install(app: FastAPI) -> bool:
    """Add ``/mcp``. Without the package, or with one that does not load, the API is served without it."""
    app.state.assistant = None
    try:
        from . import server
    except Exception as exc:  # also a DLL that is missing: the API must start all the same
        log.warning("%s is off: the package mcp cannot be loaded (%s)", PATH, type(exc).__name__)
        return False
    app.state.assistant = server.install(app, PATH)
    return True


@contextlib.asynccontextmanager
async def running(app: FastAPI) -> AsyncIterator[None]:
    if app.state.assistant is None:
        yield
        return
    async with app.state.assistant.running():
        yield
