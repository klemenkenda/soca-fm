"""Is the service up, and is what it serves fresh. Nobody needs to log in for these."""

from __future__ import annotations

import logging

import psycopg
import psycopg_pool
from fastapi import APIRouter
from starlette.responses import Response

from soca_fm.jobs import report
from soca_fm.store import db as store_db
from soca_fm.store.queries import system

from .. import cache, models

log = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health", response_model=models.Health, summary="The process answers")
def health() -> Response:
    """Liveness: the process is up. It does not ask the database."""
    return Response(cache.dumps({"status": "ok"}), media_type=cache.JSON, headers={"Cache-Control": "no-store"})


@router.get(
    "/ready",
    response_model=models.Ready,
    summary="The database answers; how far behind the loader is",
    responses={503: {"model": models.Ready, "description": "The database does not answer."}},
)
def ready() -> Response:
    """Readiness, for the scheduler's check of the web service: the database answers, the revision
    of its schema, when the loader last finished a file, and how long ago the scheduler gave a sign
    of life. The revision is null where the API's
    role may not read it; that does not make the service unready."""
    body = {"status": "ok", "database": True, "schema_revision": None, "last_loaded": None, "loader_lag_s": None}
    try:  # the second machine watches the scheduler through this; it must not depend on the database
        body["supervisor_age_s"] = report.age()
    except (OSError, ValueError, TypeError, KeyError):
        body["supervisor_age_s"] = None
    try:
        with store_db.connect() as conn:
            body["schema_revision"] = system.revision(conn)
            state = system.loader_state(conn)
            body["last_loaded"], body["loader_lag_s"] = state["last_loaded"], state["lag_s"]
    except (psycopg.Error, psycopg_pool.PoolTimeout, RuntimeError) as error:  # RuntimeError: no database is named
        # the caller is told only that it is unavailable; the reason is for who reads the log
        log.warning("not ready: %s: %s", type(error).__name__, str(error).splitlines()[0] if str(error) else "")
        body.update(status="unavailable", database=False)
    return Response(
        cache.dumps(body),
        200 if body["database"] else 503,
        media_type=cache.JSON,
        headers={"Cache-Control": "no-store"},
    )
