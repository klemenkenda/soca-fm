"""For operators: the machines, what the scheduler runs, what a job logged, what the loader did.

Every endpoint here needs the scope ``ops`` (the role operator, or a token of an operator made with
that scope). Nothing is cached, and nothing may be kept by a browser or a proxy.
"""

from __future__ import annotations

import datetime as dt
import time
from typing import Annotated, Any, Literal

import psycopg
from fastapi import APIRouter, Depends, Path, Query, Request
from starlette.responses import Response

import soca_fm.assist
from soca_fm import admins_only, auth
from soca_fm.assist import ask
from soca_fm.jobs import downloads, report
from soca_fm.store.queries import flow as flow_queries
from soca_fm.store.queries import ingest as ingest_queries
from soca_fm.store.queries import system

from .. import cache, errors, flow, missing, models, silent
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


def _shown(access: Access, record: Any) -> Any:
    """A record of the scheduler as this operator may read it: sources for admins only are not in it."""
    return record if access.everything and access.via == "session" else admins_only.without(record)


def _private(body: Any) -> Response:
    return Response(cache.dumps(body), media_type=cache.JSON, headers={"Cache-Control": "no-store"})


@router.get("/jobs", response_model=models.OpsJobs, summary="What the scheduler runs and how it goes")
def jobs(access: Operator) -> Response:
    """The supervisor's record of this machine: every service and download with its state, the open
    problems, the last runs of each job and the problems that closed lately. `age_s` says how old
    the record is; over three minutes the supervisor itself is counted as a problem."""
    return _private(_shown(access, report.snapshot()))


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
    if name not in report.job_names() or _shown(access, [name]) == []:
        raise not_found("job")
    return _private(report.log_tail(name, lines))


@router.get(
    "/history", response_model=models.OpsHistory, summary="How the downloads of history go, and what is missing"
)
def history(access: Operator) -> Response:
    """Every one-off download with its parts, by year: here, missing, still open at the provider, or nothing
    there; what it does now, why it waits and when it would end. The parts are counted every 30 minutes
    (`planned_at`). Gaps inside the files that are here are not looked for."""
    return _private(_shown(access, downloads.history()))


@router.get("/missing", response_model=models.OpsMissing, summary="Which data are missing, by source and time")
def missing_data(
    db: Database,
    access: Operator,
    span: Annotated[
        Literal["month", "year", "all"], Query(description="31 days by day, 53 weeks by week, or everything by year.")
    ] = "month",
) -> Response:
    """How much came against how much was due, per source and feed. Due is what a series usually brings, and only
    once the usual delay of its provider has passed. Counted each hour for today and yesterday, each night for the
    last 62 days, and the history by month some hours a night. Series the caller may not see are not in the sums."""
    going = _shown(access, downloads.history())["downloads"]
    return _private(missing.overview(db.conn, access, span, dt.datetime.now(dt.UTC), going))


@router.get(
    "/missing/{source}",
    response_model=models.OpsMissingDetail,
    summary="What is missing of one source, by place",
    responses=NOT_FOUND,
)
def missing_of(
    source: str,
    db: Database,
    access: Operator,
    since: Annotated[dt.date, Query(description="The first day.")],
    until: Annotated[dt.date, Query(description="The day after the last one.")],
    feed: Annotated[str, Query(max_length=60)] = "",
    unit: Annotated[Literal["day", "week", "month", "year"], Query(description="What a cell is.")] = "day",
) -> Response:
    """The places of a source with something missing between two days, the worst first, at most 200; each with only
    the cells in which something is missing. At most 400 cells."""
    if until <= since:
        raise errors.Problem(422, "until must be after since")
    found = missing.detail(db.conn, access, source, feed, unit, since, until)
    if found is None:
        raise not_found("source")
    return _private(found)


@router.get(
    "/missing-at/{entity_id}",
    response_model=models.OpsMissingAt,
    summary="What is missing at one place in the last 31 days",
    responses=NOT_FOUND,
)
def missing_at(entity_id: int, db: Database, access: Operator) -> Response:
    """The series of a place with something missing, by day, the worst first."""
    found = missing.at_place(db.conn, access, entity_id, dt.datetime.now(dt.UTC))
    if found is None:
        raise not_found("entity")
    return _private(found)


@router.get("/missing-hours", response_model=models.OpsMissingHours, summary="What is missing in the last 24 hours")
def missing_hours(db: Database, access: Operator) -> Response:
    """By source and hour. An hour is judged by the same hour of the seven days before, once the usual delay of the
    feed has passed. Counted each hour."""
    return _private(missing.last_day(db.conn, access, dt.datetime.now(dt.UTC)))


@router.get(
    "/missing-hours/{source}",
    response_model=models.OpsMissingHoursOf,
    summary="What is missing of one source in the last 24 hours, by place",
    responses=NOT_FOUND,
)
def missing_hours_of(
    source: str, db: Database, access: Operator, feed: Annotated[str, Query(max_length=60)] = ""
) -> Response:
    """The places with something missing, the worst first, at most 200, by hour."""
    found = missing.last_day_of(db.conn, access, source, feed, dt.datetime.now(dt.UTC))
    if found is None:
        raise not_found("source")
    return _private(found)


@router.get("/silent-stations", response_model=models.OpsSilent, summary="Official live stations that are silent")
def silent_stations(db: Database, access: Operator) -> Response:
    """The stations without any value for more than a day, those that fell silent last first, also when they have been
    silent for long or were new to us. A place that has ended is left out. A feed that is silent as a whole is one line."""
    return _private(silent.stations(db.conn, access, dt.datetime.now(dt.UTC)))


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
            (_shown(access, report.snapshot()) or {}).get("downloads"),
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
    return _private({"now": time.time(), "machines": _shown(access, report.machines()), "database": database})


# ------------------------------------------------------------------ the assistant (D-203)
def _operator_changing(request: Request, access: Operator) -> Access:
    """An operator who is logged in, with the proof that our own page sent the request: it costs money."""
    if access.via != "session":
        raise errors.Problem(403, "The assistant is asked and judged in the application, not with a token.")
    if not auth.csrf_ok(request.method, request.headers, access):
        raise errors.Problem(403, f"Send the header {auth.CSRF_HEADER}: {auth.CSRF_VALUE} with this request.")
    return access


OperatorChanging = Annotated[Access, Depends(_operator_changing)]
AssessmentId = Annotated[int, Path(ge=1, le=2**62)]


def _seen(db: Database, access: Access, assessment_id: int) -> dict[str, Any]:
    """An assessment about alerts is for those who may see these alerts."""
    found = ask.one(db.conn, assessment_id, access)
    if found is None:
        raise not_found("assessment")
    db.conn.commit()
    return found


def _assessment(db: Database, access: Access, assessment_id: int) -> Response:
    return _private(_seen(db, access, assessment_id))


@router.get(
    "/assist",
    response_model=models.Assist,
    summary="The assistant: whether it answers, its cost, how often it is right",
)
def assist(db: Database, access: Operator) -> Response:
    """`ready` closes the start only: older answers stay readable and can be judged. The limits are in USD."""
    return _private(ask.ready(db.conn, soca_fm.assist.setup()))


@router.post(
    "/assessments",
    response_model=models.Assessment,
    summary="Ask the assistant about an open problem, or about all of them",
    responses={
        **NOT_FOUND,
        409: {"model": Problem, "description": "The assistant is off, a limit is reached, or nothing may be sent."},
    },
)
def assess(db: Database, access: OperatorChanging, body: models.AssessmentRequest) -> Response:
    """Facts about the problem (names of jobs and sources, times, counts, cleaned error texts) go to a language model
    at OpenRouter. If nothing has changed since the last answer, that one is given and nothing is asked. Ask again for
    the answer with its `id` while `state` is queued or thinking. About alerts of the classes system, data and values only
    the rule, the source, times and counts go, no place and no value; hazards are not assessed."""
    if {body.machine is not None, body.key is not None} != {body.about == "problem"} or (
        (body.alert_ids is not None) != (body.about == "alert")
    ):
        raise errors.Problem(
            422, "A problem is named by its machine and key, alerts by alert_ids, the state by nothing."
        )
    now = soca_fm.assist.setup()
    if now.why_not:
        raise errors.Problem(409, "The assistant is not set up.")
    try:
        if body.alert_ids is not None:
            made = ask.request_alerts(db.conn, access, body.alert_ids, access.user_id)
        else:
            made = ask.request(db.conn, body.about, body.machine, body.key, access.user_id)
    except ask.Unknown:
        raise not_found("open alert" if body.alert_ids else "open problem") from None
    except ask.LeftOut:
        if body.alert_ids:  # the caller sees them, so there is nothing to hide: hazards
            raise errors.Problem(409, "Nothing about these alerts may leave the server.") from None
        if not access.everything:  # that there is such a problem is for admins only
            raise not_found("open problem") from None
        raise errors.Problem(409, "Nothing about this problem may leave the server.") from None
    return _assessment(db, access, made)


@router.get("/assessments", response_model=models.Assessments, summary="What the assistant said, the newest first")
def assessments(
    db: Database,
    access: Operator,
    open: Annotated[
        bool,
        Query(
            description="Only of what is open now: one of each problem, one of the state, and the newest about open alerts."
        ),
    ] = False,
) -> Response:
    """At most the last 100. An answer is kept for a year, also when its problem is over."""
    items = ask.newest(db.conn, open, access=access)
    db.conn.commit()
    return _private({"items": items})


@router.get(
    "/assessments/{assessment_id}", response_model=models.Assessment, summary="One assessment", responses=NOT_FOUND
)
def assessment(assessment_id: AssessmentId, db: Database, access: Operator) -> Response:
    """It stays readable after the problem is over, and when a limit is reached."""
    return _assessment(db, access, assessment_id)


@router.put(
    "/assessments/{assessment_id}/verdict",
    response_model=models.Assessment,
    summary="Say whether the assistant was right",
    responses={**NOT_FOUND, 409: {"model": Problem, "description": "There is a newer answer to the same."}},
)
def verdict(
    assessment_id: AssessmentId, db: Database, access: OperatorChanging, body: models.VerdictRequest
) -> Response:
    """Counts from the next assessment on: similar cases carry it. `really` is cleaned and sent with them."""
    _seen(db, access, assessment_id)
    try:
        if not ask.judge(db.conn, assessment_id, body.verdict, body.really.strip(), access.user_id):
            raise not_found("answer")
    except psycopg.errors.UniqueViolation:
        raise errors.Problem(409, "It was asked again after it was called wrong; judge the newer answer.") from None
    auth.audit.write(db.conn, access, "assessment.verdict", f"assessment:{assessment_id}", {"verdict": body.verdict})
    return _assessment(db, access, assessment_id)


@router.get(
    "/assessments/{assessment_id}/sent",
    response_model=models.AssessmentSent,
    summary="Exactly what left the server for an assessment",
    responses=NOT_FOUND,
)
def assessment_sent(assessment_id: AssessmentId, db: Database, access: Operator) -> Response:
    """The text of the request as OpenRouter and the provider of the model got it, its tokens and its cost; also for a
    call that failed."""
    _seen(db, access, assessment_id)
    found = ask.sent(db.conn, assessment_id)
    if found is None:
        raise not_found("assessment")
    return _private(found)
