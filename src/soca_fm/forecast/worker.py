"""Forecast runs through the job queue (plan 13 step 11, D-057).

The schedule does not forecast, it asks: for every enabled group whose issue time has come, one
job ``run`` in the queue ``forecast``, and once a day one job ``score`` and one job ``thin``
(``retain.py``: what is kept of the runs that are old). A worker takes one job
after another. So a run that fails is tried again with the queue's back-off, two workers never
make the same run, and what was asked and what came of it stays in the table ``job``.

    due(targets, conn)        put in what is due now; a job is asked for once per group and issue time
    handle(conn, job)         do one job, inside one transaction
    run()                     the service: ask, work, sleep

An issue time is asked for once, whatever became of the job: one that failed for good is not put
in again by the schedule (``forecast run --group G --issue T`` makes it by hand).
"""

from __future__ import annotations

import datetime as dt
import logging
import socket
import time
from typing import Any

import pandas as pd
import psycopg

from soca_fm.config import get_settings
from soca_fm.ingest import common as ingest
from soca_fm.store import jobs

from . import dataset, retain, score
from . import run as runs
from .targets import Targets, load

log = logging.getLogger("soca_fm.forecast.worker")

QUEUE = "forecast"
POLL_S = 60.0
SCORE_DAYS = 10  # issue days scored again every day: the longest horizon (7 days) and late observations
SCORE_AFTER_H = 2  # the day's scoring is asked for from 02:00 UTC


def _asked(conn: psycopg.Connection[Any], key: str) -> bool:
    return (
        conn.execute("SELECT 1 FROM job WHERE queue = %s AND dedupe_key = %s LIMIT 1", [QUEUE, key]).fetchone()
        is not None
    )


def due(targets: Targets, conn: psycopg.Connection[Any], now: Any = None) -> list[str]:
    """Jobs for what is due and was not asked for before. Returns their keys."""
    clock = dataset.utc(now if now is not None else dt.datetime.now(dt.UTC))
    asked = []
    for g in targets.groups.values():
        if not g.enabled:
            continue
        at = g.slot(clock)
        key = f"forecast:run:{g.name}:{at:%Y-%m-%dT%H:%MZ}"
        if _asked(conn, key) or all(runs.issued(conn, m, g.name, at) for m in g.models):
            continue
        if jobs.enqueue(QUEUE, "run", {"group": g.name, "issue_time": at.isoformat()}, dedupe_key=key, conn=conn):
            asked.append(key)
    if clock.hour >= SCORE_AFTER_H and any(g.enabled for g in targets.groups.values()):
        key = f"forecast:score:{clock:%Y-%m-%d}"
        if not _asked(conn, key) and jobs.enqueue(
            QUEUE,
            "score",
            {"until": clock.floor("D").isoformat(), "days": SCORE_DAYS},
            dedupe_key=key,
            priority=7,
            conn=conn,
        ):
            asked.append(key)
        key = f"forecast:thin:{clock:%Y-%m-%d}"
        if (
            targets.retention
            and not _asked(conn, key)
            and jobs.enqueue(QUEUE, "thin", {}, dedupe_key=key, priority=9, conn=conn)
        ):
            asked.append(key)
    return asked


def handle(
    conn: psycopg.Connection[Any], job: dict[str, Any], targets: Targets | None = None, now: Any = None
) -> dict[str, Any]:
    """Do one job in one transaction: all of it is stored, or nothing."""
    t = targets or load()
    payload = job["payload"]
    with conn.transaction():
        if job["kind"] == "run":
            return runs.issue(t.group(payload["group"]), t, payload["issue_time"], now=now, conn=conn)
        if job["kind"] == "score":
            until = pd.Timestamp(payload["until"])
            since = until - pd.Timedelta(days=int(payload.get("days", SCORE_DAYS)))
            rows = {}
            for g in t.groups.values():
                if g.enabled:
                    rows[g.name] = len(score.stored(g, t, since, until, conn))  # scores and writes
            return {"since": since.isoformat(), "until": until.isoformat(), "rows": rows}
        if job["kind"] == "thin":
            return retain.thin(conn, t, now)
    raise ValueError(f"a job of the queue {QUEUE} of unknown kind {job['kind']!r}")


def work(conn: psycopg.Connection[Any], worker: str, targets: Targets | None = None, now: Any = None) -> int:
    """Every job that is due, one after another. Returns how many were done."""
    n = 0
    while (job := jobs.claim(QUEUE, worker, conn=conn)) is not None:
        try:
            result = handle(conn, job, targets, now)
        except Exception as e:
            log.exception("job %s (%s)", job["job_id"], job["kind"])
            jobs.fail(job["job_id"], f"{type(e).__name__}: {e}", conn=conn)
            continue
        jobs.finish(job["job_id"], result, conn=conn)
        log.info("job %s, %s: %s", job["job_id"], job["kind"], result)
        n += 1
    return n


def _beat(n: int) -> None:
    for hook in ingest.ON_WRITE:
        hook("forecast", "heartbeat", "pass", n)


def run(poll_s: float = POLL_S, passes: int | None = None) -> None:
    """The service: ask for what is due, do what is in the queue, sleep."""
    url = get_settings().database_url
    if not url:
        raise RuntimeError("SOCA_FM_DATABASE_URL is not set (configs/secrets.env): no database to talk to.")
    worker = f"forecast@{socket.gethostname()}"
    done = 0
    while passes is None or done < passes:
        try:
            with psycopg.connect(url, autocommit=True, connect_timeout=10, application_name="soca_fm.forecast") as conn:
                # what this machine's worker held when it stopped goes back to the queue
                conn.execute(
                    "UPDATE job SET status = 'queued', locked_by = NULL, locked_at = NULL "
                    "WHERE queue = %s AND status = 'running' AND locked_by = %s",
                    [QUEUE, worker],
                )
                while passes is None or done < passes:
                    due(load(), conn)
                    n = work(conn, worker)
                    done += 1
                    _beat(n)
                    if passes is None or done < passes:
                        time.sleep(poll_s)
        except psycopg.OperationalError as e:
            log.warning("database: %s; again in 60 s", e)
            time.sleep(60)
