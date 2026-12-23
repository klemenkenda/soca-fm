"""The connector contract: what a source is and how it runs, declared in one form (plan 09 B).

Every connector module defines::

    SPEC = Connector(
        name="energy_charts", domain="energy", title="...", auth=None, provenance=PROVENANCE,
        products=[Product("archive", mode="backfill")],
        options=[Opt("--chunk-days", type=int, default=31)],
        aliases=[Alias("--kinds", to="only")],
    )
    def run(product: str, opts: Options) -> list[str] | None
    def plan(product: str, opts: Options) -> list[Chunk]        # backfill and periodic products with chunks

The command line, the scheduler's list of services and the dashboard's progress are built from
``SPEC``; nothing else knows a connector's arguments.

Modes of a product:

    poll       keeps running; its state lives in the process (and in the poller's state file)
    periodic   run and exit; the scheduler starts it again every ``every``
    backfill   run until ``plan`` is done; resumable
    import     a one-off
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

MODES = ("poll", "periodic", "backfill", "import")
DOMAINS = (
    "hydro",
    "aq",
    "meteo",
    "nwp",
    "energy",
    "marine",
    "satellite",
    "static",
    "calendar",
    "socio",
    "traffic",
    "seismic",
    "radiation",
    "emergency",
    "meta",
)


@dataclass(frozen=True)
class Product:
    name: str
    mode: str
    every: dt.timedelta | None = None  # poll: between two polls; periodic: between two runs
    critical: bool = False  # only current data at the provider: a gap is lost for good
    # periodic, a day or longer: the local time of the runs, as "15:00", "Thu 03:10" or, on the 3rd of every
    # month, "3 13:00" (``jobs.services.Service.at``);
    # without it the hour is that of the first run
    at: str = ""
    feed_limit: dt.timedelta | None = None  # time without a write before we worry (all feeds of the product)
    feeds: Mapping[str, dt.timedelta] = field(default_factory=dict)  # the same per feed, where they differ
    job: str | None = None  # the scheduler's name of the job (default: <connector>_<product>)
    title: str = ""
    args: str = ""  # what follows the connector's name in the command the scheduler starts for ``job``
    timeout: dt.timedelta | None = None  # periodic: a run longer than this is stuck
    late: dt.timedelta | None = None  # time without a good run before we worry
    hosts: tuple[str, ...] | None = None  # where it runs, if not where the connector says
    chunked: bool = True  # backfill/periodic: ``plan`` lists its chunks
    plan_needs_network: bool = False  # plan() asks the provider: never called for progress or in offline tests

    def __post_init__(self):
        if self.mode not in MODES:
            raise ValueError(f"product {self.name}: mode {self.mode!r} not in {MODES}")
        if self.mode == "poll" and self.every is None:
            raise ValueError(f"product {self.name}: a poll product needs 'every'")
        if self.at and (self.mode != "periodic" or self.every is None or self.every < dt.timedelta(days=1)):
            raise ValueError(f"product {self.name}: 'at' is for periodic products of a day or longer")


@dataclass(frozen=True)
class Download:
    """One command of the download queue: the archive of a provider, fetched until nothing is left.

    The scheduler works through the commands of a queue one at a time, again and again until
    ``plan`` says all is done. ``args`` is what follows the connector's name on the command line;
    ``queue`` groups commands that must not run side by side (one provider's quota), under the name
    the scheduler's records use (``noauth:open_meteo``, ``credentials:cds_points``)."""

    args: str = ""
    queue: str = ""


@dataclass(frozen=True)
class Opt:
    """An option of one connector beyond the common ones."""

    flag: str  # "--chunk-days"
    default: Any = None
    type: Callable[[str], Any] = str
    help: str = ""
    action: str | None = None  # "store_true"
    choices: tuple | None = None

    @property
    def dest(self) -> str:
        return self.flag.lstrip("-").replace("-", "_")


@dataclass(frozen=True)
class Alias:
    """An old spelling that keeps working during the change-over (hidden from the help).

    ``to``:
      "start", "end"   the value is a date; with ``year=True`` a year (1 January / 31 December)
      "only"           the value is the comma list of ``--only``
      "product"        the value names the product(s); with ``value=`` the flag itself does
      "every"          the value is minutes between polls
      "none"           accepted and ignored (``--loop``: implied by the product's mode)
      "--flag"         another option of the connector
    """

    flag: str
    to: str
    value: str | None = None  # for a flag without a value
    year: bool = False
    takes_value: bool = True
    map: Mapping[str, str] = field(default_factory=dict)  # old value -> new value (product or item names)


@dataclass(frozen=True)
class Connector:
    name: str
    domain: str
    title: str
    products: Sequence[Product]
    auth: str | None = None
    provenance: Mapping[str, Any] = field(default_factory=dict)
    hosts: tuple[str, ...] = ("sentinel",)  # sentinel, atena (in parallel), standby (atena, if sentinel is down)
    lane: str | None = None  # one provider behind several connectors ("arso": its gate is ``_arso_net``)
    options: Sequence[Opt] = ()
    aliases: Sequence[Alias] = ()
    default: tuple[str, ...] | None = None  # products run when none is named (default: all but imports)
    downloads: Sequence[Download] = ()  # what the scheduler's download queue runs for this connector

    def __post_init__(self):
        names = [p.name for p in self.products]
        if len(set(names)) != len(names):
            raise ValueError(f"{self.name}: product names are not unique")
        if not names:
            raise ValueError(f"{self.name}: no products")
        for d in self.default or ():
            if d not in names:
                raise ValueError(f"{self.name}: default product {d!r} is not a product")

    def product(self, name: str) -> Product:
        for p in self.products:
            if p.name == name:
                return p
        raise KeyError(f"{self.name} has no product {name!r} (it has: {', '.join(p.name for p in self.products)})")

    @property
    def default_products(self) -> tuple[str, ...]:
        return self.default or tuple(p.name for p in self.products if p.mode != "import")

    def job_name(self, product: str) -> str:
        return self.product(product).job or f"{self.name}_{product}"


@dataclass
class Options:
    """What a run was asked to do: the common arguments, then the connector's own in ``extra``
    (also readable as attributes: ``opts.chunk_days``)."""

    start: dt.date | None = None
    end: dt.date | None = None
    only: tuple[str, ...] | None = None  # the items of the product to fetch (feeds, kinds, tables, ...)
    force: bool = False
    once: bool = False  # a poll product: one round, then exit
    dry_run: bool = False  # fetch and write nothing; return the chunk names that would be written
    every: dt.timedelta | None = None  # a poll product: another interval than the declared one
    today: dt.date = field(default_factory=dt.date.today)  # "now" of the plan (tests plan a known day)
    extra: dict[str, Any] = field(default_factory=dict)

    def __getattr__(self, name: str):
        extra = self.__dict__.get("extra") or {}
        if name in extra:
            return extra[name]
        raise AttributeError(name)

    def get(self, name: str, default=None):
        return (self.__dict__.get("extra") or {}).get(name, default)

    def wants(self, item: str) -> bool:
        return self.only is None or item in self.only

    def items(self, default: Sequence[str]) -> list[str]:
        """``--only`` if given (in the order given), else ``default``."""
        return list(self.only) if self.only is not None else list(default)

    def end_or_yesterday(self) -> dt.date:
        return self.end or self.today - dt.timedelta(days=1)


def default_options(spec: Connector, **kw) -> Options:
    """Options as the command line would build them without arguments."""
    extra = {o.dest: (False if o.action == "store_true" and o.default is None else o.default) for o in spec.options}
    extra.update(kw.pop("extra", {}))
    return Options(extra=extra, **kw)
