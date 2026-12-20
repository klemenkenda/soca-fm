"""The job queue: table ``job``. Workers claim one job at a time; a job is never given to two.

    jobs.enqueue("notify", "alert_opened", {"alert_id": 7}, dedupe_key="alert:7:opened")
    job = jobs.claim("notify", worker="notify-1")      # None: nothing is due
    jobs.finish(job["job_id"], {"sent": 2})            # or jobs.fail(job["job_id"], "the reason")

Every function takes ``conn=`` to take part in the caller's transaction; without it, it uses the pool.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import db

BACKOFF_S = 30  # wait before the second attempt; doubles with every further one
BACKOFF_MAX_S = 3600

Conn = psycopg.Connection[Any] | None

_ENQUEUE = """
INSERT INTO job (queue, kind, payload, dedupe_key, run_after, priority, max_attempts)
VALUES (%s, %s, %s, %s, coalesce(%s, now()), %s, %s)
ON CONFLICT (dedupe_key) WHERE status IN ('queued', 'running') DO NOTHING
RETURNING job_id
"""

_CLAIM = """
UPDATE job SET status = 'running', locked_by = %(worker)s, locked_at = now(), attempts = attempts + 1
WHERE job_id = (
  SELECT job_id FROM job
  WHERE queue = %(queue)s AND status = 'queued' AND run_after <= now()
  ORDER BY priority, job_id
  FOR UPDATE SKIP LOCKED
  LIMIT 1)
RETURNING *
"""

_FINISH = """
UPDATE job SET status = 'done', finished_at = now(), result = %s, error = NULL, locked_by = NULL, locked_at = NULL
WHERE job_id = %s AND status = 'running'
"""

# back to the queue with a growing wait, until the attempts are used up
_FAIL = """
UPDATE job SET
  status      = CASE WHEN attempts < max_attempts THEN 'queued' ELSE 'failed' END,
  run_after   = CASE WHEN attempts < max_attempts
                     THEN now() + make_interval(secs => least(%(max)s, %(base)s * 2 ^ (attempts - 1)))
                     ELSE run_after END,
  finished_at = CASE WHEN attempts < max_attempts THEN NULL ELSE now() END,
  error = %(error)s, locked_by = NULL, locked_at = NULL
WHERE status = 'running' AND {which}
RETURNING job_id, status
"""


def enqueue(
    queue: str,
    kind: str,
    payload: dict[str, Any],
    dedupe_key: str | None = None,
    run_after: dt.datetime | None = None,
    *,
    priority: int = 5,
    max_attempts: int = 3,
    conn: Conn = None,
) -> int | None:
    """Add a job and return its id; None when a job with this ``dedupe_key`` is already queued or running."""
    with db.use(conn) as c:
        row = c.execute(
            _ENQUEUE, [queue, kind, Jsonb(payload), dedupe_key, run_after, priority, max_attempts]
        ).fetchone()
    return row[0] if row else None


def claim(queue: str, worker: str, conn: Conn = None) -> dict[str, Any] | None:
    """Take the next due job of the queue (smallest priority, then oldest) for this worker."""
    with db.use(conn) as c, c.cursor(row_factory=dict_row) as cur:
        return cur.execute(_CLAIM, {"queue": queue, "worker": worker}).fetchone()


def finish(job_id: int, result: dict[str, Any] | None = None, conn: Conn = None) -> bool:
    """Mark a running job as done. False: it was not running (taken away by ``reap_stale``, say)."""
    with db.use(conn) as c:
        return c.execute(_FINISH, [Jsonb(result) if result is not None else None, job_id]).rowcount == 1


def fail(job_id: int, error: str, conn: Conn = None) -> str | None:
    """A running job failed: 'queued' if it will be tried again, 'failed' if not, None if it was not running."""
    args = {"error": error[:2000], "base": BACKOFF_S, "max": BACKOFF_MAX_S, "job_id": job_id}
    with db.use(conn) as c:
        row = c.execute(_FAIL.format(which="job_id = %(job_id)s"), args).fetchone()
    return row[1] if row else None


def reap_stale(minutes: float, conn: Conn = None) -> int:
    """Jobs whose worker has been silent for this long go back to the queue (or fail for good)."""
    args = {"error": "the worker stopped answering", "base": BACKOFF_S, "max": BACKOFF_MAX_S, "minutes": minutes}
    which = "locked_at < now() - make_interval(mins => %(minutes)s)"
    with db.use(conn) as c:
        return len(c.execute(_FAIL.format(which=which), args).fetchall())
