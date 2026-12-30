"""What runs and how often, read from the connectors.

A connector declares its scheduled products and its download commands in ``SPEC``
(``ingest/contract.py``); here they become the scheduler's services and download queues. Only the
services of the system itself are listed in this file.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional


def slug(cmd: str) -> str:
    """The job name of a download command."""
    return "dl_" + "".join(c if c.isalnum() else "_" for c in cmd.replace("--", ""))[:80].strip("_")


@dataclass(frozen=True)
class Service:
    name: str  # job id, also the log file name
    args: str  # what follows ``python -m``
    every: float = 1440  # minutes between runs (kind "every") or polls (kind "loop")
    kind: str = "every"  # every: start, work, exit; loop: keep one process alive
    title: str = ""
    critical: bool = False  # the provider shows only current data: a gap is lost for good
    feeds: Dict[str, float] = field(default_factory=dict)  # feed -> minutes without a write before we worry
    timeout: float = 360  # minutes after which an "every" run counts as stuck
    late: Optional[float] = None  # minutes without a good run before we worry (default below)
    # an "every" job of a day or longer: the local time of its runs, also of the first: "01:30", "Thu 03:10", or
    # "3 13:00" for the 3rd of every month; without it the job starts at once and then keeps the hour of that start
    at: str = ""
    on: str = "sentinel"  # comma list: sentinel, atena (in parallel), standby (atena, if sentinel is down)
    group: str = "live"

    @property
    def max_late(self) -> float:
        return self.late or (self.every * 1.5 + 60 if self.every > 60 else self.every * 3)

    @property
    def command(self) -> str:
        """The ingest command, as the dashboard names it."""
        return self.args.split("soca_fm.ingest ", 1)[-1]


SYSTEM = [
    # the system itself
    Service("dashboard", "soca_fm.dashboard --port 80", 1440, kind="loop", title="This web site", group="system"),
    Service(
        "pull_backup",
        "soca_fm.jobs.pull_backup",
        30,
        title="Fill gaps from the backup on atena",
        group="system",
        timeout=60,
        late=240,
    ),
    Service(
        "peer_status",
        "soca_fm.jobs.peer_status",
        5,
        title="What atena runs and how it is (operators' page)",
        group="system",
        timeout=10,
        late=60,
    ),
    Service(
        "registry",
        "soca_fm.registry sync",
        30,
        title="Registry of series and stations",
        group="system",
        timeout=30,
        late=240,
    ),
    # the loader (plan 06): raw tables into the database. It reports a "heartbeat" while the database answers
    Service(
        "loader",
        "soca_fm.store.loader run",
        1,
        kind="loop",
        title="Loader: new files into the database",
        critical=True,
        group="system",
        feeds={"heartbeat": 10},
    ),
    Service(
        "loader_reconcile",
        "soca_fm.store.loader reconcile",
        1440,
        title="Loader: files against the ledger, exact counts",
        group="system",
        timeout=600,
        late=2880,
    ),
    # hourly and daily means of values that came late (D-192): between midnight and the backup
    Service(
        "stale_means",
        "soca_fm.store.stale",
        1440,
        title="Hourly and daily means of values that came late",
        group="system",
        timeout=150,
        late=2880,
        at="01:30",
    ),
    # how much came against how much was due (D-204): each hour for two days, at night for two months and the history
    Service(
        "completeness",
        "soca_fm.completeness hour",
        60,
        title="Missing data: today and yesterday counted",
        group="system",
        timeout=20,
        late=240,
    ),
    Service(
        "completeness_night",
        "soca_fm.completeness night",
        1440,
        title="Missing data: two months and the history counted",
        group="system",
        timeout=120,
        late=2880,
        at="03:30",
    ),
    # which series can train a model (D-207): once a week, after the count of missing data
    Service(
        "training_data",
        "soca_fm.training_data judge",
        10080,
        title="Training data: every series judged",
        group="system",
        timeout=60,
        late=20160,
        at="05:00",
    ),
    # how long high water takes between gauges (D-235)
    Service(
        "river_travel",
        "soca_fm.infra travel-times",
        10080,
        title="Rivers: travel time of high water between gauges",
        group="system",
        timeout=20,
        late=20160,
        at="05:30",
    ),
    # events per day and municipality as series (plan 12)
    Service(
        "event_counts",
        "soca_fm.events counts",
        1440,
        title="Events counted per day and municipality",
        group="system",
        timeout=60,
        late=2880,
    ),
    # the registers of critical places (D-194): each on a day of its own, as they count the same things afterwards
    Service(
        "register_health",
        "soca_fm.infra again health",
        43200,
        title="Hospitals, health centres, pharmacies and care homes: the register read again",
        group="system",
        timeout=120,
        late=50400,
        at="13 04:30",
    ),
    Service(
        "register_stations",
        "soca_fm.infra again stations",
        43200,
        title="Fire and police stations of OpenStreetMap read again",
        group="system",
        timeout=120,
        late=50400,
        at="15 04:30",
    ),
    Service(
        "register_plants",
        "soca_fm.infra again plants",
        129600,
        title="Power plants and airfields of OpenStreetMap read again",
        group="system",
        timeout=180,
        late=136800,
        at="17 04:30",
    ),
    # the area of Lake Cerknica from the level of its gauge (D-143)
    Service(
        "cerknica",
        "soca_fm.infra cerknica",
        30,
        title="Lake Cerknica: area from the level",
        group="system",
        timeout=10,
        late=240,
    ),
    # what a battery earns (D-200): in the evening, when the prices of Energy-Charts are in; the only job that needs HiGHS
    Service(
        "battery",
        "soca_fm.battery",
        1440,
        title="Battery at the grid: what it earns with the day-ahead price",
        group="system",
        timeout=60,
        late=2880,
        at="20:45",
    ),
    # the same with solar panels (D-230): looks every evening, reckons about once a month, for half an hour at low priority;
    # at an hour that ends before the backup and the archives of the night
    Service(
        "battery_solar",
        "soca_fm.battery --solar",
        1440,
        title="Battery at the grid with solar panels: what the two earn together",
        group="system",
        timeout=180,
        late=2880,
        at="22:30",
    ),
    # the rules (plan 11): alerts from the values the loader brought. --quiet until somebody reads the queue "notify"
    Service(
        "rules",
        "soca_fm.rules run --quiet",
        1,
        kind="loop",
        title="Rules: alerts from new values",
        group="system",
        feeds={"heartbeat": 10},
    ),
    # notifications (plan 11, part C): sends what the rules queued, to the subscriptions. Without subscriptions it sends nothing
    Service(
        "notify",
        "soca_fm.rules notify",
        1,
        kind="loop",
        title="Notifications of alerts",
        group="system",
        feeds={"heartbeat": 10},
    ),
    # forecasts (plan 13): asks the queue "forecast" for every group that is due, for the day's scores and thinning
    Service(
        "forecast",
        "soca_fm.forecast worker",
        1,
        kind="loop",
        title="Forecasts: runs, scores, retention",
        group="system",
        feeds={"heartbeat": 10},
    ),
    # models on trial (D-173): only what the scheduled run has already made, so never in its way
    Service(
        "forecast_trial",
        "soca_fm.forecast trial",
        60,
        title="Forecasts: models on trial, shown nowhere",
        group="system",
        timeout=30,
        late=1440,
    ),
    # what-if scenarios (plan 14): computes the runs somebody asked for; without any it only looks into the queue
    Service(
        "scenarios",
        "soca_fm.scenarios worker",
        1,
        kind="loop",
        title="Scenarios: what-if runs",
        group="system",
        feeds={"heartbeat": 10},
    ),
    # the assistant that assesses problems (D-203): answers when somebody asked; without a key it only keeps the past cases
    Service(
        "assist",
        "soca_fm.assist worker",
        1,
        kind="loop",
        title="Assistant: assesses problems when asked",
        group="system",
        feeds={"heartbeat": 10},
    ),
    # the helper on the pages (D-205): answers questions of people who are logged in; switched off it only clears old ones
    Service(
        "chat",
        "soca_fm.chat worker",
        1,
        kind="loop",
        title="Helper on the pages: answers questions",
        group="system",
        feeds={"heartbeat": 10},
    ),
    # the state roads on which one break does the most (D-196): computes only when a register or the winter closures changed
    Service(
        "road_breaks",
        "soca_fm.scenarios breaks",
        1440,
        title="Roads: what a single break does",
        group="system",
        timeout=60,
        late=4320,
    ),
    Service(
        "lake",
        "soca_fm.store.lake build --if-needed",
        360,
        title="Research corpora as sorted Parquet",
        group="system",
        timeout=720,
        late=2880,
    ),
    # the API (plan 08), on the loopback address; the web site passes /api/v1 on to it (SOCA_FM_API_UPSTREAM)
    Service(
        "api", "soca_fm.api --port 8001", 1440, kind="loop", title="API of the digital twin (/api/v1)", group="system"
    ),
    Service(
        "backup",
        "soca_fm.jobs.backup",
        1440,
        title="Backup of data and settings",
        group="system",
        timeout=600,
        late=2880,
    ),
]


def _minutes(t) -> float:
    return t.total_seconds() / 60


BROKEN: dict[str, str] = {}  # connector module -> why it cannot be imported (its services are missing!)


def _connectors() -> dict:
    from ..ingest import cli

    return {n: m for n, m in cli.discover(BROKEN).items() if hasattr(m, "SPEC")}


def from_spec(spec, product) -> Service:
    """The service of one scheduled product, as its connector declares it (ingest/contract.py)."""
    kw = {}
    if product.timeout is not None:
        kw["timeout"] = _minutes(product.timeout)
    if product.late is not None:
        kw["late"] = _minutes(product.late)
    return Service(
        product.job,
        " ".join(f"soca_fm.ingest {spec.name} {product.args}".split()),
        _minutes(product.every),
        kind="loop" if product.mode == "poll" else "every",
        title=product.title or spec.title,
        critical=product.critical,
        feeds={f: _minutes(t) for f, t in product.feeds.items()},
        at=product.at,
        on=",".join(product.hosts or spec.hosts),
        **kw,
    )


def _build() -> tuple[list[Service], dict[str, list[str]]]:
    """Services: every product that names its job. Download queues: every ``Download`` of a connector."""
    live, queues = [], {}
    for spec in (m.SPEC for m in _connectors().values()):
        live += [from_spec(spec, p) for p in spec.products if p.job]
        for d in spec.downloads:
            queues.setdefault(d.queue, []).append(" ".join(f"{spec.name} {d.args}".split()))
    names = [s.name for s in live + SYSTEM]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise ValueError(f"two services share a job name: {', '.join(twice)}")
    # current data first, then the shorter periods: the order of the jobs page
    live.sort(key=lambda s: (not s.critical, s.every, s.name))
    return live + SYSTEM, queues


SERVICES, _QUEUES = _build()
BY_COMMAND = {s.command: s for s in SERVICES if s.args.startswith("soca_fm.ingest ")}


def services(role: str) -> list[Service]:
    """The services this machine runs; on atena standby ones wait for sentinel to fail."""
    if role == "sentinel":
        return [s for s in SERVICES if "sentinel" in s.on.split(",")]
    return [s for s in SERVICES if {"atena", "standby"} & set(s.on.split(","))]


def service_of(command: str) -> Service | None:
    """The service that runs exactly this ingest command."""
    return BY_COMMAND.get(" ".join(command.split()))


def lanes() -> dict[str, list[str]]:
    """{queue: commands} of the one-off downloads. A queue runs one command at a time."""
    return {k: list(v) for k, v in _QUEUES.items()}
