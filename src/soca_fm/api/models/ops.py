"""What operators see: the scheduler, a job's log, the loader."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import Field

from .common import Model


class OpsAlerts(Model):
    open: list[dict[str, Any]] = Field(description="Open problems: key, level, title, text, since, job, mailed.")
    mail_error: Any = None


class OpsJobs(Model):
    """The supervisor's own record, as it wrote it. Its times are seconds since 1970 (UTC)."""

    age_s: float | None = Field(None, description="Seconds since the supervisor last wrote; null: never.")
    now: float
    host: str | None = None
    role: str | None = None
    started: float | None = None
    boot: float | None = None
    free_gb: float | None = None
    clock_offset_s: float | None = Field(None, description="Seconds this machine's clock is ahead of the world's.")
    services: dict[str, Any] | None = Field(None, description="What is scheduled, by job name.")
    jobs: dict[str, Any] | None = Field(None, description="The state of each job, by name.")
    downloads: dict[str, Any] | None = Field(None, description="One-off downloads, by command.")
    peer: Any = Field(None, description="What is known of the other machine.")
    alerts: OpsAlerts
    runs: dict[str, list[list[Any]]] = Field(
        description="Per job its last runs, oldest first: started, finished, exit code, errors, writes, rows."
    )
    solved: list[dict[str, Any]] = Field(description="Problems that closed lately, the newest first.")


class OpsLog(Model):
    job: str
    lines: list[str] = Field(description="The end of the job's log, credentials blanked.")


class HistoryParts(Model):
    """Parts of a download (a station and a year, a month of a grid). total = here + missing + open + empty."""

    total: int
    here: int = Field(description="Their files are here.")
    missing: int = Field(description="Still to download.")
    open: int = Field(description="Not here, and not closed at the provider yet (the current year): not missing.")
    empty: int = Field(description="Asked for; the provider had nothing.")
    undated: int = Field(description="Of all, those that belong to no year: they are not in `years`.")
    open_here: int = Field(description="Of those here, the ones the provider may still add to (the current year).")
    as_of: float | None = Field(
        None, description="When the oldest file of `open_here` was written: what the provider added since is not in it."
    )


class HistoryYear(Model):
    """The parts that reach into a year; one of several years is counted in each of them."""

    year: int
    total: int
    here: int
    missing: int
    open: int
    empty: int


class HistoryDownload(Model):
    """One command of the download queues. Times are seconds since 1970 (UTC)."""

    command: str
    source: str
    job: str = Field(description="The name of its job, for its log.")
    lane: str = Field(description="Its queue: one command of a queue runs at a time.")
    group: Literal["unfinished", "finished", "unknown"] = Field(
        description="`finished`: nothing is missing. `unknown`: the scheduler holds it for finished, but what it "
        "consists of is known to the provider alone."
    )
    activity: (
        Literal["working", "turn", "provider", "silent", "queued", "retry", "by_hand", "paused", "idle"] | None
    ) = Field(
        None,
        description="What an unfinished one does now. `turn`: waits for another job of the same provider; `provider`: "
        "the provider does not answer; `silent`: runs, but has written nothing for two hours; `retry`: tries again "
        "at `until`.",
    )
    stuck: bool = Field(description="It got no further in its last three attempts, or is silent.")
    why: str | None = Field(None, description="Why it waits, in the words of the download.")
    since: float | None = Field(None, description="Since when it waits.")
    until: float | None = Field(None, description="When it tries again.")
    behind: str | None = Field(None, description="The job it waits for.")
    last_error: str | None = None
    failed: bool = Field(description="Its last run ended with an error.")
    plan_error: str | None = Field(None, description="Why its parts could not be counted.")
    last_part: float | None = Field(None, description="When a part came last.")
    last_run: float | None = Field(None, description="When its last run ended.")
    parts: HistoryParts | None = Field(None, description="null: not known how many there are.")
    years: list[HistoryYear] = Field(description="From the first planned year to the last; empty: no part has a date.")
    per_hour_day: float | None = Field(
        None, description="Parts per hour over the last 24 hours of this run, hours without an answer included."
    )
    per_hour_lately: float | None = Field(None, description="The same over the last 3 hours.")
    ends_from: float | None = Field(None, description="When it would end at the quicker of the two speeds.")
    ends_to: float | None = Field(None, description="And at the slower one. Both only of a download that works now.")


class OpsHistory(Model):
    """The downloads of history. What is missing here are parts that were not downloaded, not gaps inside
    the files that are here."""

    now: float
    age_s: float | None = Field(None, description="Seconds since the supervisor last wrote; null: never.")
    planned_at: float | None = Field(None, description="When the parts were last counted (every 30 minutes).")
    downloads: list[HistoryDownload] = Field(description="In the order of the queues.")


class OpsMissingWhy(Model):
    """Why most of the missing values of a day are missing, as far as our own records prove it."""

    code: Literal[
        "not_loaded", "not_run", "failed", "not_given", "not_in_files", "not_asked", "unreadable", "unknown"
    ] = Field(
        description="`not_loaded`: they are in our files but not in the database. `not_run`: our download ran `n` of "
        "`of` times. `failed`: `n` of its `of` runs failed. `not_given`: it ran as planned and they were not in what "
        "it got. `not_in_files`: they are not in our files, and how the download ran is not recorded. "
        "`unreadable`: a file we received could not be loaded, and they may be in it. "
        "`not_asked`: nothing is missing, as this archive has not been asked for the time of the cell yet."
    )
    n: int | None = None
    of: int | None = None


class OpsMissingCell(Model):
    """What came of what was due in a day, week, month or year. Counts, never values."""

    start: dt.date
    came: int
    due: int = Field(description="0: nothing was due yet, or it cannot be told.")
    missing: int
    series: int = Field(description="Judged or waited for; the most on one day (month) of the cell.")
    short: int = Field(description="Of them, those with something missing.")
    silent: int = Field(description="Places of which nothing came in a whole day (month).")
    untold: int = Field(description="Series too new to tell.")
    whole: int = Field(description="Days (months) in the cell in which nothing at all came.")
    doubtful: int = Field(description="Values marked as suspect.")
    hidden: int = Field(description="Values marked as invalid; they are shown nowhere.")
    fewer: bool = Field(description="The series bring clearly less than they once did, though what is due came.")
    why: OpsMissingWhy | None = Field(None, description="Of a day with a gap; null also for longer cells.")


class OpsMissingFeed(Model):
    source: str
    feed: str = Field(description="Where a source has several feeds that are published apart; else empty.")
    place_name: str | None = Field(None, description="Where the feed is one place.")
    title: str
    first: dt.datetime | None = Field(None, description="null: nothing of it has come yet.")
    last: dt.datetime | None = None


class OpsMissingFetching(Model):
    """How far the download of its history is, in parts (a station and a year)."""

    missing: int = Field(description="Still to download.")
    total: int
    paused: bool = Field(description="Held on the server, and no part of it came in the last three hours.")


class OpsMissingRow(OpsMissingFeed):
    live: bool = Field(description="Values of the last 90 days; else an archive.")
    due: int
    missing: int
    complete: bool = Field(description="Under 2 % missing, and nothing of it still being downloaded.")
    fetching: OpsMissingFetching | None = Field(None, description="Its history is still being downloaded.")
    delay_h: float | None = Field(None, description="Hours after the end of a day until its values are usually here.")
    delay_from: Literal["published", "learned", "guess", "once"] | None = Field(
        None, description="`once`: an archive that is not asked again for newer values; judged to its last value."
    )
    cells: list[OpsMissingCell] = Field(description="Only the cells there is something to say about.")


class OpsMissing(Model):
    span: Literal["month", "year", "all"]
    unit: Literal["day", "week", "month", "year"] = Field(description="What a cell is.")
    starts: list[dt.date] = Field(description="The cells of the axis, the same for all rows.")
    counted_at: dt.datetime | None = Field(None, description="When days were last counted; null: never yet.")
    rows: list[OpsMissingRow] = Field(description="Live sources first, those with the largest share missing on top.")
    irregular: list[OpsMissingFeed] = Field(description="Not judged by time: earthquakes, samples of water, permits.")


class OpsSilentStation(Model):
    """An official live station without a value for more than a day, or a feed of which no station brings any."""

    source: str
    feed: str = Field(description="Where a source has several feeds that are published apart; else empty.")
    place: int | None = Field(description="null: the whole feed is silent.")
    name: str | None
    silent: int = Field(description="Stations in this line.")
    of: int = Field(description="Stations of the feed.")
    since: dt.datetime = Field(description="The time of its newest value.")
    why: Literal["absent", "empty"] | None = Field(
        description="What the provider's own files of the last day hold: `absent`: the station is in none of them. "
        "`empty`: it is there without new values. null: not known."
    )


class OpsSilent(Model):
    stations: list[OpsSilentStation] = Field(description="Those that fell silent last come first.")


class OpsMissingPart(Model):
    start: dt.date
    due: int
    came: int
    missing: int
    whole: int = Field(description="Days (months) in the cell in which a series of it brought nothing.")
    why: OpsMissingWhy | None = None


class OpsMissingPlace(Model):
    place: int | None = Field(None, description="The entity; null: a series without one.")
    name: str
    series: int = Field(description="Its series with something missing.")
    missing: int
    cells: list[OpsMissingPart] = Field(description="Only those with something missing.")


class OpsMissingDetail(Model):
    source: str
    feed: str
    title: str
    unit: Literal["day", "week", "month", "year"]
    starts: list[dt.date]
    cells: list[OpsMissingCell]
    n_places: int = Field(description="How many places have something missing; `places` holds the worst 200.")
    places: list[OpsMissingPlace]


class OpsMissingSeries(Model):
    series_id: int
    key: str
    cells: list[OpsMissingPart] = Field(description="Only the days with something missing.")
    waiting: list[dt.date] = Field(description="Days on which nothing of its feed was due yet or could be told.")


class OpsMissingAt(Model):
    """The last 31 days at one place."""

    entity_id: int
    starts: list[dt.date]
    judged: int = Field(description="Its series that are counted at all; 0: nothing can be said.")
    series: list[OpsMissingSeries] = Field(description="Those with something missing, the worst first.")


class OpsMissingHourPart(Model):
    start: dt.datetime
    due: int
    came: int
    missing: int


class OpsMissingHour(OpsMissingHourPart):
    series: int
    short: int = Field(description="Series with something missing.")
    silent: int = Field(description="Series of which nothing came.")


class OpsMissingHoursRow(Model):
    source: str
    feed: str
    place_name: str | None = Field(None, description="Where the feed is one place.")
    due: int
    missing: int
    complete: bool
    cells: list[OpsMissingHour] = Field(description="`due` 0: the usual delay of the feed has not passed yet.")


class OpsMissingHours(Model):
    """The last 24 hours. A feed that usually comes a day later or more is not here: only its days can be judged."""

    starts: list[dt.datetime]
    rows: list[OpsMissingHoursRow]


class OpsMissingHoursPlace(Model):
    place: int | None = Field(None, description="The entity; null: a series without one.")
    name: str
    series: int = Field(description="Its series with something missing.")
    missing: int
    cells: list[OpsMissingHourPart] = Field(description="Only those with something missing.")


class OpsMissingHoursOf(Model):
    source: str
    feed: str
    starts: list[dt.datetime]
    waiting: list[dt.datetime] = Field(description="Hours that are not due yet.")
    n_places: int
    places: list[OpsMissingHoursPlace] = Field(description="The worst first, at most 200.")


class IngestSource(Model):
    source: str
    last_loaded: dt.datetime | None = None
    files: int = Field(description="Files finished in the last 24 hours.")
    rows_loaded: int = Field(description="Rows loaded from them.")
    failed: int = Field(description="Of those files, the ones that failed.")


class IngestFile(Model):
    file_id: int
    path: str = Field(description="Relative to the data directory.")
    source: str
    bytes: int | None = None
    mtime: dt.datetime | None = None
    rows_read: int | None = None
    rows_loaded: int | None = None
    series_new: int | None = None
    first_ts: dt.datetime | None = None
    last_ts: dt.datetime | None = None
    status: str = Field(examples=["loaded"])
    error: str | None = None
    host: str | None = None
    loaded_at: dt.datetime


class OpsIngest(Model):
    last_loaded: dt.datetime | None = Field(None, description="When the loader last finished a file.")
    loader_lag_s: float | None = Field(None, description="Seconds since then.")
    sources: list[IngestSource]
    files: list[IngestFile] = Field(description="The files finished last, the newest first.")


class FlowNode(Model):
    id: str = Field(description="`domain:*`, `step:*`, `store:*`, `kind:*` or `access:*`.", examples=["store:lake"])
    column: int = Field(
        description="0 the field of the source, 1 how far its download is (`step:waiting`: not here yet), 2 the store, 3 the kind, 4 who may see it."
    )
    records: int


class FlowLink(Model):
    source: str
    target: str
    domain: str = Field(description="The field of the source the records come from: a band keeps it all the way.")
    records: int


class FlowSource(Model):
    source: str
    domain: str
    series: int
    db: int = Field(description="Values in the database, a forecast's values too.")
    lake: int = Field(description="Values in the lake.")
    events: int
    registers: int = Field(0, description="Rows of its registers: places, buildings, grid cells, zones.")
    parts_done: int | None = Field(None, description="Parts of its downloads that are here; null: it has no download.")
    parts_planned: int | None = None
    step: str = Field(
        description="`complete`, `downloading`, `live`: collected live only, nothing to download, or `register`: "
        "downloaded whole now and then, nothing over time."
    )
    waiting: int = Field(description="Records its downloads still plan, a guess; 0: none, or no guess could be made.")


class FlowFacts(Model):
    sources: int
    sources_with_records: int
    series: int
    collected: int
    waiting: int = Field(description="Records the downloads still plan: a guess, see `step:waiting`.")
    waiting_unknown: list[str] = Field(description="Downloads for which no guess could be made.")
    parts_done: int = Field(
        description="Parts of all downloads that are here (a station and a year, a month of a grid)."
    )
    parts_planned: int
    downloading: list[str] = Field(description="Sources whose download is not complete.")
    db: int
    lake: int
    events: int
    registers: int = 0
    hourly: int | None = Field(None, description="Rows of the hourly aggregate of the database, estimated.")
    daily: int | None = None


class OpsFlow(Model):
    """The data flow in records (a value of a series or an event), as the nodes and links of a diagram."""

    nodes: list[FlowNode]
    links: list[FlowLink]
    sources: list[FlowSource]
    facts: FlowFacts


class Disk(Model):
    mount: str
    total: int
    used: int
    free: int
    data: bool = Field(description="The disk of the data directory.")


class JobProcess(Model):
    job: str = Field(description="The job, or `supervisor`.")
    pid: int
    rss: int = Field(description="Memory in bytes, with what the job started.")
    cpu_pct: float = Field(description="Processor in percent of one core, with what the job started.")
    threads: int
    children: int
    started: float


class OtherProcess(Model):
    pid: int
    command: str = Field(description="What follows `python -m`, cleaned like a log line.")
    rss: int | None = None
    cpu_pct: float | None = None
    started: float | None = None


class TopProcess(Model):
    name: str | None = None
    pid: int
    rss: int


class MachineFacts(Model):
    host: str
    system: str
    processor: str
    cores: int | None = None
    cores_physical: int | None = None
    memory_bytes: int | None = None
    boot: float | None = None
    python: str


class Gpu(Model):
    name: str
    gpu_pct: float | None = None
    memory_used: float | None = Field(None, description="Bytes.")
    memory_total: float | None = Field(None, description="Bytes.")
    temp_c: float | None = None
    power_w: float | None = None
    power_limit_w: float | None = None


class MachineSample(Model):
    at: float
    disks: list[Disk]
    cpu_pct: float | None = None
    cpu_temp_c: float | None = Field(None, description="The hottest sensor of the processor; null on Windows.")
    gpus: list[Gpu] = Field([], description="NVIDIA graphics cards; empty without any or while they do not answer.")
    load: list[float] | None = Field(None, description="Load over 1, 5 and 15 minutes; null on Windows.")
    memory_used: int | None = Field(None, description="RAM in use, without what the system would give back.")
    memory_vm: int | None = Field(None, description="Of it, held by the virtual machine of Docker (Windows).")
    memory_pct: float | None = None
    swap_pct: float | None = None
    processes: list[JobProcess] = Field(description="The supervisor and the processes of its jobs.")
    others: list[OtherProcess] = Field(description="Python processes of this project the supervisor did not start.")
    top: list[TopProcess] = Field(description="The processes holding the most memory, by name.")


class OpsMachine(Model):
    name: str | None = None
    role: str | None = None
    here: bool = Field(description="The machine that answers; the other one is asked over ssh every 5 minutes.")
    answered: float | None = Field(None, description="When this was last heard.")
    error: str | None = Field(None, description="Why the last question went unanswered.")
    age_s: float | None = Field(None, description="Age of the supervisor's record.")
    started: float | None = Field(None, description="When the supervisor started.")
    clock_offset_s: float | None = None
    facts: MachineFacts | None = None
    sample: MachineSample | None = None
    history: list[list[float | None]] = Field(
        description="A point every 5 minutes for a day: time, cpu %, memory %, free GB of the data disk, load, "
        "GPU %, GPU memory %, GPU °C (older points are shorter)"
    )
    services: dict[str, Any] | None = None
    jobs: dict[str, Any] | None = None
    alerts: list[dict[str, Any]]
    runs: dict[str, list[list[Any]]]
    solved: list[dict[str, Any]] = Field([], description="Problems that closed lately, the newest first.")


class OpsDatabase(Model):
    version: str
    extensions: dict[str, str] = Field(description="TimescaleDB and PostGIS, those installed: name and version.")
    size_bytes: int
    connections: int
    max_connections: int
    started: dt.datetime | None = None
    last_loaded: dt.datetime | None = None
    loader_lag_s: float | None = None


class OpsMachines(Model):
    now: float
    machines: list[OpsMachine]
    database: OpsDatabase | None = Field(None, description="Null when the database does not answer.")


# ------------------------------------------------------------------ the assistant (D-203)
Failure = Literal[
    "off",
    "no_key",
    "limit_day",
    "limit_month",
    "timeout",
    "no_provider",
    "refused",
    "provider",
    "bad_answer",
    "withheld",
    "failed",
]


class AssistCost(Model):
    day: float
    day_limit: float
    month: float
    month_limit: float
    currency: Literal["USD"]
    calls_today: int


class AssistJudged(Model):
    n: int = Field(description="Answers an operator judged.")
    right: int


class AssistReplay(Model):
    """Past problems with a known end, asked about as if they had just begun: over within 6 hours or not?"""

    n: int
    right: int
    simple_rule_right: int = Field(description="Of the same, by what was most often so before.")
    enough: bool = Field(description="False: too few to give a share.")


class Assist(Model):
    ready: bool
    why: Literal["off", "no_key", "limit_day", "limit_month"] | None = Field(
        None, description="Why nothing is asked now."
    )
    opens_at: dt.datetime | None = Field(None, description="When a limit ends.")
    cost: AssistCost
    judged: AssistJudged
    replay: AssistReplay | None = None
    cases: int = Field(description="Past cases and lessons in the store.")


class InBoth(Model):
    sl: str
    en: str


class AssistCommand(Model):
    id: str
    text: str = Field(description="From our own list; the model only chose it.")


class AssistCase(Model):
    id: int
    origin: Literal["scheduler", "run", "alert", "lesson"]
    title: str
    title_sl: str | None = Field(None, description="Null: there is only `title`.")
    date: dt.date
    ended: Literal["by_itself", "by_hand", "unknown"]
    lasted_s: float | None = Field(None, description="Null: it was still open, or it is a lesson.")
    really: str | None = Field(None, description="The cause, as a lesson or an operator says it.")
    decision: str | None = Field(None, examples=["D-123"])
    assessment_id: int | None = None


class AssistAnswer(Model):
    """Written by a language model. It can be wrong."""

    what: InBoth
    cause: InBoth | None = Field(None, description="Null: not known.")
    sure: Literal["low", "medium", "high", "unknown"]
    urgency: Literal["nothing", "watch", "today", "now"]
    passes: Literal["yes", "no", "unknown"] = Field(description="Over within 6 hours by itself?")
    next: InBoth
    command: AssistCommand | None = None
    cases: list[AssistCase]


class AssistPast(Model):
    """How such problems went before."""

    kind: str
    job: str | None = None
    this_one_lasts_longer: bool = Field(False, description="Longer than twice the median, and than 15 minutes.")
    of: Literal["same_kind_and_job", "same_kind_other_jobs", "same_kind_and_source", "same_kind_other_sources"] = Field(
        description="What was counted: earlier problems of this kind of the same job, or, if it had none, of other jobs. "
        "For alerts: of the same rule and source, or of other sources; `job` is then the source."
    )
    n: int
    over_within_6h: int = Field(description="Over, by itself or by somebody's work: the record does not say which.")
    median_min: float | None = Field(None, description="How long they lasted, of those that are over.")


class Covered(Model):
    machine: str | None = Field(None, description="Null: alerts of a rule; `key` is then its code.")
    key: str
    title: str
    title_sl: str | None = Field(None, description="Null: there is only `title`.")


class Verdict(Model):
    verdict: Literal["right", "wrong"]
    really: str | None = None
    by: str | None = Field(None, description="Null after 90 days.")
    at: dt.datetime


class Assessment(Model):
    id: int
    about: Literal["problem", "state", "alert"]
    machine: str | None = None
    key: str | None = None
    alert_ids: list[int] | None = Field(None, description="The alerts it is about; null: about something else.")
    since: dt.datetime | None = None
    state: Literal["queued", "thinking", "done", "failed"]
    asked_at: dt.datetime
    made_at: dt.datetime | None = None
    model: str | None = None
    outdated: bool = Field(description="Something has changed since; nothing is asked again by itself.")
    over: bool = Field(description="The problem is no longer open.")
    answer: AssistAnswer | None = None
    past: AssistPast | None = None
    error: Failure | None = None
    covers: list[Covered]
    verdict: Verdict | None = None


class Assessments(Model):
    items: list[Assessment]


class AssessmentRequest(Model):
    about: Literal["problem", "state", "alert"]
    machine: Literal["sentinel", "atena"] | None = None
    key: str | None = Field(None, max_length=300)
    alert_ids: list[Annotated[int, Field(ge=1, le=2**62)]] | None = Field(
        None, min_length=1, max_length=1000, description="One alert, or all of a group: that is one question."
    )


class VerdictRequest(Model):
    verdict: Literal["right", "wrong"]
    really: str = Field(
        "", max_length=300, description="What it really was: one line, no names of people and no values."
    )


class TakenOut(Model):
    kind: str = Field(examples=["address", "path", "machine", "mail", "account", "secret", "restricted"])
    n: int


class AssessmentSent(Model):
    text: str | None = Field(None, description="Exactly what left the server; null: nothing did.")
    sent_at: dt.datetime | None = None
    taken_out: list[TakenOut] = Field(description="What the cleaning of error texts took out before.")
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost: float = Field(description="USD; the most it can have been where the provider did not say.")
