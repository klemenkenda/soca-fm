"""Scenario runs through the job queue (plan 14 step 2).

    ask(conn, scenario_id, base_time)    a new run, queued; ``Busy`` while the scenario has one under way
    work(conn, worker)                   every job that is due, one after another
    run()                                the service

A run is one transaction with one view of the database (``REPEATABLE READ``): an import that ends in
the middle of it is not half seen. All of its results are stored or none. A run that fails keeps its
error and is not tried again by itself: the same assumptions would fail the same way. Only a run whose
worker was stopped in the middle is taken up again, until it was started ``STARTS_MAX`` times.
"""

from __future__ import annotations

import datetime as dt
import logging
import socket
import time
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from soca_fm.config import get_settings
from soca_fm.ingest import common as ingest
from soca_fm.store import jobs

from . import TYPES
from .base import BadSpec, headline, store

log = logging.getLogger("soca_fm.scenarios.worker")

QUEUE = "scenario"
POLL_S = 2.0  # somebody is waiting for the answer
BEAT_S = 60.0
TIME_LIMIT_S = 600
STARTS_MAX = 3

Conn = psycopg.Connection[Any]


class Busy(Exception):
    """The scenario has a run that is queued or running."""


def ask(conn: Conn, scenario_id: int, base_time: dt.datetime) -> int:
    """Queue a run of a scenario and return its id. Takes part in the caller's transaction."""
    with conn.transaction():
        row = conn.execute(
            "INSERT INTO scenario_run (scenario_id, base_time) VALUES (%s, %s) RETURNING scenario_run_id",
            [scenario_id, base_time],
        ).fetchone()
        assert row is not None
        key = f"scenario:{scenario_id}"
        if jobs.enqueue(QUEUE, "run", {"scenario_run_id": row[0]}, dedupe_key=key, max_attempts=1, conn=conn) is None:
            raise Busy(scenario_id)  # and the row above is taken back
    return int(row[0])


def compute(conn: Conn, run_id: int) -> dict[str, Any]:
    """Compute one run and store what came of it."""
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        conn.execute("SELECT set_config('statement_timeout', %s, true)", [f"{TIME_LIMIT_S}s"])
        found = conn.execute(
            "SELECT s.type, s.spec, r.base_time FROM scenario_run r JOIN scenario s USING (scenario_id) "
            "WHERE r.scenario_run_id = %s",
            [run_id],
        ).fetchone()
        if found is None:
            raise BadSpec("The scenario was deleted.")
        kind = TYPES.get(found[0])
        if kind is None:
            raise BadSpec(f"There is no type of scenario {found[0]!r}.")
        spec = kind.spec_model.model_validate(found[1])
        kind.check(conn, spec)  # what held when it was saved may not hold now
        outcome = kind.run(conn, spec, found[2])
        if not outcome.limits:
            raise ValueError(f"{kind.code} gave a result without its limits")
        drawn = bool(getattr(spec, "drawn", False))
        store(conn, run_id, kind, outcome, drawn)
        commit = ingest.code_version().get("commit")
        summary = {
            "assumptions": spec.model_dump(mode="json"),
            "base_time": found[2].astimezone(dt.UTC).isoformat().replace("+00:00", "Z"),
            "method": {"type": kind.code, "version": kind.version, "code_commit": commit},
            "claim": kind.claim,
            "experimental": kind.experimental,
            "inputs": outcome.inputs,
            "limits": outcome.limits,
            "headline": headline(outcome, drawn),
            "excluded": outcome.excluded,
        }
        conn.execute(
            "UPDATE scenario_run SET status = 'done', finished_at = clock_timestamp(), code_commit = %s, summary = %s, "
            "error = NULL WHERE scenario_run_id = %s",
            [commit, Jsonb(summary), run_id],
        )
    return {"scenario_run_id": run_id, "rows": len(outcome.rows)}


def _failed(conn: Conn, job: dict[str, Any], run_id: int, message: str) -> None:
    conn.execute(
        "UPDATE scenario_run SET status = 'failed', finished_at = now(), error = %s WHERE scenario_run_id = %s",
        [message, run_id],
    )
    jobs.fail(job["job_id"], message, conn=conn)


def work(conn: Conn, worker: str) -> int:
    """Every job that is due. ``conn`` commits by itself. Returns how many runs were computed."""
    n = 0
    while (job := jobs.claim(QUEUE, worker, conn=conn)) is not None:
        run_id = int(job["payload"]["scenario_run_id"])
        conn.execute(
            "UPDATE scenario_run SET status = 'running', started_at = now() WHERE scenario_run_id = %s", [run_id]
        )
        started = time.monotonic()
        try:
            result = compute(conn, run_id)
        except BadSpec as e:
            _failed(conn, job, run_id, str(e))
            continue
        except psycopg.errors.QueryCanceled:
            log.warning("run %d: a statement took longer than %d s", run_id, TIME_LIMIT_S)
            _failed(conn, job, run_id, f"The computation took longer than {TIME_LIMIT_S // 60} minutes.")
            continue
        except Exception as e:
            if conn.broken or conn.closed:
                raise  # the database went away: the run is taken up again
            log.exception("run %d", run_id)
            _failed(conn, job, run_id, f"The computation failed ({type(e).__name__}).")
            continue
        jobs.finish(job["job_id"], result, conn=conn)
        log.info("run %d: %d rows in %.1f s", run_id, result["rows"], time.monotonic() - started)
        n += 1
    return n


def take_up(conn: Conn, worker: str) -> None:
    """What this machine's worker held when it stopped: back to the queue, or given up."""
    given_up = conn.execute(
        "UPDATE job SET status = 'failed', finished_at = now(), locked_by = NULL, locked_at = NULL, "
        "error = 'the worker stopped in it again and again' "
        "WHERE queue = %s AND status = 'running' AND locked_by = %s AND attempts >= %s "
        "RETURNING (payload->>'scenario_run_id')::bigint",
        [QUEUE, worker, STARTS_MAX],
    ).fetchall()
    conn.execute(
        "UPDATE scenario_run SET status = 'failed', finished_at = now(), error = 'The computation was interrupted.' "
        "WHERE scenario_run_id = ANY(%s) AND status = 'running'",
        [[r[0] for r in given_up]],
    )
    conn.execute(
        "UPDATE job SET status = 'queued', locked_by = NULL, locked_at = NULL "
        "WHERE queue = %s AND status = 'running' AND locked_by = %s",
        [QUEUE, worker],
    )


def _beat(n: int) -> None:
    for hook in ingest.ON_WRITE:
        hook("scenarios", "heartbeat", "pass", n)


def run(poll_s: float = POLL_S, passes: int | None = None) -> None:
    """The service: do what is in the queue, sleep."""
    url = get_settings().database_url
    if not url:
        raise RuntimeError("SOCA_FM_DATABASE_URL is not set (configs/secrets.env): no database to talk to.")
    worker = f"scenarios@{socket.gethostname()}"
    done, beaten = 0, float("-inf")
    while passes is None or done < passes:
        try:
            with psycopg.connect(
                url, autocommit=True, connect_timeout=10, application_name="soca_fm.scenarios"
            ) as conn:
                take_up(conn, worker)
                while passes is None or done < passes:
                    n = work(conn, worker)
                    done += 1
                    if n or time.monotonic() - beaten >= BEAT_S:
                        _beat(n)
                        beaten = time.monotonic()
                    if passes is None or done < passes:
                        time.sleep(poll_s)
        except psycopg.OperationalError as e:
            log.warning("database: %s; again in 60 s", e)
            time.sleep(60)
