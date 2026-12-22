"""For operators: the machines, what the scheduler runs, what a job logged, what the loader did.

Every endpoint here needs the scope ``ops`` (the role operator, or a token of an operator made with
that scope). Nothing is cached, and nothing may be kept by a browser or a proxy.
"""

from __future__ import annotations

import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from starlette.responses import Response

from soca_fm.jobs import downloads, report
from soca_fm.store.queries import flow as flow_queries
from soca_fm.store.queries import ingest as ingest_queries
from soca_fm.store.queries import system

from .. import cache, flow, models
from ..access import Access
from ..deps import Database, require_scope
from ..errors import not_found
from ..models.common import ERRORS, NOT_FOUND, Problem

Operator = Annotated[Access, Depends(require_scope("ops"))]

router = APIRouter(
    prefix="/ops",
    tags=["ops"],
    responses={
        **ERRORS,
        401: {"model": Problem, "description": "Not logged in."},
        403: {"model": Problem, "description": "Logged in, but not as an operator."},
    },
)


def _private(body: Any) -> Response:
    return Response(cache.dumps(body), media_type=cache.JSON, headers={"Cache-Control": "no-store"})


@router.get("/jobs", response_model=models.OpsJobs, summary="What the scheduler runs and how it goes")
def jobs(access: Operator) -> Response:
    """The supervisor's record of this machine: every service and download with its state, the open
    problems, the last runs of each job and the problems that closed lately. `age_s` says how old
    the record is; over three minutes the supervisor itself is counted as a problem."""
    return _private(report.snapshot())


@router.get(
    "/jobs/{name}/log",
    response_model=models.OpsLog,
    summary="The end of a job's log",
    responses=NOT_FOUND,
)
def job_log(
    name: str,
    access: Operator,
    lines: Annotated[int, Query(ge=1, le=500, description="How many lines, from the end.")] = 60,
) -> Response:
    """The last lines a job wrote, with tokens and passwords in addresses blanked. Only jobs the
    supervisor knows have a log here."""
    if name not in report.job_names():
        raise not_found("job")
    return _private(report.log_tail(name, lines))


@router.get(
    "/history", response_model=models.OpsHistory, summary="How the downloads of history go, and what is missing"
)
def history(access: Operator) -> Response:
    """Every one-off download with its parts, by year: here, missing, still open at the provider, or nothing
    there; what it does now, why it waits and when it would end. The parts are counted every 30 minutes
    (`planned_at`). Gaps inside the files that are here are not looked for."""
    return _private(downloads.history())


@router.get("/ingest", response_model=models.OpsIngest, summary="What the loader did lately")
def ingest(
    db: Database,
    access: Operator,
    source: Annotated[str | None, Query(description="Only the files of this source.")] = None,
    limit: Annotated[int, Query(ge=1, le=500, description="How many files.")] = 50,
) -> Response:
    """How far behind the loader is, per source the files and rows of the last 24 hours, and the
    files it finished last with what became of each."""
    state = system.loader_state(db.conn)
    return _private(
        {
            "last_loaded": state["last_loaded"],
            "loader_lag_s": state["lag_s"],
            "sources": ingest_queries.by_source(db.conn, access),
            "files": ingest_queries.recent_files(db.conn, access, source=source, limit=limit),
        }
    )


@router.get("/flow", response_model=models.OpsFlow, summary="Where the records are, from the sources to the pages")
def data_flow(db: Database, access: Operator) -> Response:
    """The data flow counted in records (a value of a series or a forecast, an event, a row of a register):
    by the field of the source, collected or still to download, kept in the database, the lake, the table
    of events or a register, what kind of
    record it is, and who may see it. `step:waiting` is a guess of the records the downloads still plan:
    their parts, weighed by the rows of the files of the same product that are here.
    Sources the caller has no grant on are left out."""
    return _private(
        flow.build(
            flow_queries.series_records(db.conn, access),
            flow_queries.event_records(db.conn, access),
            flow_queries.sources(db.conn, access),
            (report.snapshot() or {}).get("downloads"),
            flow_queries.aggregates(db.conn),
            flow_queries.file_rows(db.conn, access),
            flow_queries.forecast_records(db.conn, access),
            flow_queries.register_records(db.conn, access),
        )
    )


@router.get("/machines", response_model=models.OpsMachines, summary="The machines and what runs on them")
def machines(db: Database, access: Operator) -> Response:
    """sentinel and atena: hardware, its use now and over the last day, the processes of the jobs and
    those started by hand, the supervisor's record, and the database server. atena is asked over ssh
    every 5 minutes; `answered` and `error` say how fresh that is."""
    try:
        state = system.loader_state(db.conn)
        database = {
            **system.database_facts(db.conn),
            "last_loaded": state["last_loaded"],
            "loader_lag_s": state["lag_s"],
        }
    except Exception:  # the page is most needed when something is down
        database = None
    return _private({"now": time.time(), "machines": report.machines(), "database": database})
