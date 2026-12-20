"""Is the service up, and is what it serves fresh. Nobody needs to log in for these."""

from __future__ import annotations

import psycopg
import psycopg_pool
from fastapi import APIRouter
from starlette.responses import Response

from soca_fm.store import db as store_db
from soca_fm.store.queries import system

from .. import cache, models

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
    of its schema, and when the loader last finished a file."""
    body = {"status": "ok", "database": True, "schema_revision": None, "last_loaded": None, "loader_lag_s": None}
    try:
        with store_db.connect() as conn:
            body["schema_revision"] = system.revision(conn)
            state = system.loader_state(conn)
            body["last_loaded"], body["loader_lag_s"] = state["last_loaded"], state["lag_s"]
    except (psycopg.Error, psycopg_pool.PoolTimeout, RuntimeError):  # RuntimeError: no database is named
        body.update(status="unavailable", database=False)
    return Response(
        cache.dumps(body),
        200 if body["database"] else 503,
        media_type=cache.JSON,
        headers={"Cache-Control": "no-store"},
    )
