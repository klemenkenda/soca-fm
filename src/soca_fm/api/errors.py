"""Every failure leaves as problem JSON (RFC 9457): type, title, status, detail, instance.

A handler raises ``Problem``; everything else that goes wrong is turned into one here. The text of
an exception never reaches the caller: an unexpected one is logged with its trace and answered with
a plain 500.
"""

from __future__ import annotations

import http
import json
import logging
from typing import Any

import psycopg
import psycopg_pool
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import Response

log = logging.getLogger(__name__)

MEDIA_TYPE = "application/problem+json"


class Problem(Exception):
    """An answer that is not the data asked for. ``extra``: further members of the problem object."""

    def __init__(
        self, status: int, detail: str | None = None, *, headers: dict[str, str] | None = None, **extra: Any
    ) -> None:
        super().__init__(detail or http.HTTPStatus(status).phrase)
        self.status, self.detail, self.headers, self.extra = status, detail, headers, extra


def not_found(what: str = "resource") -> Problem:
    """The same answer for what does not exist and for what the caller may not see."""
    return Problem(404, f"No such {what}.")


def response(request: Request, problem: Problem) -> Response:
    body = {
        "type": "about:blank",
        "title": http.HTTPStatus(problem.status).phrase,
        "status": problem.status,
        "detail": problem.detail,
        "instance": request.url.path,
        **problem.extra,
    }
    text = json.dumps(body, separators=(",", ":"), default=str)  # ASCII: the path may hold anything
    return Response(text.encode("ascii"), problem.status, headers=problem.headers, media_type=MEDIA_TYPE)


def _field(error: dict[str, Any]) -> dict[str, str]:
    """What was wrong with one argument, without the value that was sent."""
    return {"field": ".".join(str(p) for p in error.get("loc", ())), "message": str(error.get("msg", ""))}


def install(app: FastAPI) -> None:
    @app.exception_handler(Problem)
    def problem(request: Request, exc: Problem) -> Response:
        return response(request, exc)

    @app.exception_handler(RequestValidationError)
    def invalid(request: Request, exc: RequestValidationError) -> Response:
        errors = [_field(e) for e in exc.errors()]
        return response(request, Problem(422, "The request has arguments that cannot be used.", errors=errors))

    @app.exception_handler(HTTPException)
    def http_error(request: Request, exc: HTTPException) -> Response:  # no such path, method not allowed
        return response(request, Problem(exc.status_code, headers=dict(exc.headers) if exc.headers else None))

    @app.exception_handler(psycopg.errors.QueryCanceled)
    def too_slow(request: Request, exc: psycopg.errors.QueryCanceled) -> Response:
        log.warning("statement timeout: %s %s", request.method, request.url.path)
        return response(request, Problem(504, "The query took too long. Ask for less."))

    @app.exception_handler(psycopg.DataError)
    def unusable(request: Request, exc: psycopg.DataError) -> Response:
        # a value the database cannot take: a NUL character in a text, a number beyond its type
        return response(request, Problem(422, "An argument holds a value that cannot be used."))

    @app.exception_handler(psycopg_pool.PoolTimeout)
    @app.exception_handler(psycopg.OperationalError)
    def no_database(request: Request, exc: Exception) -> Response:
        log.error("database unavailable: %s", type(exc).__name__)
        return response(request, Problem(503, "The database is not available.", headers={"Retry-After": "10"}))

    @app.exception_handler(Exception)
    def unexpected(request: Request, exc: Exception) -> Response:
        log.error("unhandled %s on %s %s", type(exc).__name__, request.method, request.url.path, exc_info=exc)
        return response(request, Problem(500, "Something went wrong on our side."))
