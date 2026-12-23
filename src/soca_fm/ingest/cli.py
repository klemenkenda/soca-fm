"""Command-line entry point: ``python -m soca_fm.ingest <source> [product] [options]``.

    python -m soca_fm.ingest list                         all sources, their products and credentials
    python -m soca_fm.ingest energy_charts                the default products of a source
    python -m soca_fm.ingest arso_hydro recent            one product
    python -m soca_fm.ingest energy_charts archive --start 2020-01-01 --only price --dry-run

The arguments of a connector are built from its ``SPEC`` (contract.py): the common ones
(``--start --end --only --force --once --dry-run``), its own options, and the older spellings
as hidden aliases. Modules that are not connectors (provenance) keep their own parser.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib
import logging
import pkgutil
import shlex
import sys
import time

from .common import parse_date, setup_logging
from .contract import Connector, Options

# modules of the package that are not sources
HELPERS = frozenset({"cli", "common", "geo", "http", "timeutil", "textutil", "chunks", "meta", "contract", "poller", "recent", "updates"})
log = logging.getLogger("soca_fm.ingest")


# --------------------------------------------------------------------------- finding the modules
def _is_source(m) -> bool:
    return hasattr(m, "NAME") and hasattr(m, "run")


def discover(errors: dict | None = None) -> dict:
    """All sources by their name. A module that cannot be imported is logged as an error (the
    scheduler counts it) and, if ``errors`` is given, recorded there as {module: message}."""
    mods = {}
    pkg = importlib.import_module(__package__)
    for info in pkgutil.iter_modules(pkg.__path__):
        if info.name.startswith("_") or info.name in HELPERS:
            continue
        try:
            m = importlib.import_module(f"{__package__}.{info.name}")
        except Exception as e:  # one broken source must not stop the others (live pollers!)
            log.error("source %s cannot be imported: %s: %s", info.name, type(e).__name__, e)
            if errors is not None:
                errors[info.name] = f"{type(e).__name__}: {e}"
            continue
        if _is_source(m):
            mods[m.NAME] = m
    return dict(sorted(mods.items()))


def load(name: str):
    """The module of one source. Its import error is an error: the source was asked for."""
    full = f"{__package__}.{name}"
    try:
        m = importlib.import_module(full)
        if _is_source(m) and m.NAME == name:
            return m
    except ModuleNotFoundError as e:
        if e.name != full:  # the module exists, something it needs does not
            raise
    errors: dict = {}
    mods = discover(errors)  # the name differs from the file name (traffic -> traffic_si)
    if name in mods:
        return mods[name]
    if errors:
        raise ImportError(
            f"source {name!r} not found; these modules could not be imported: "
            + "; ".join(f"{k} ({v})" for k, v in errors.items())
        )
    raise KeyError(name)


# --------------------------------------------------------------------------- arguments of a connector
def rewrite(spec: Connector, argv: list[str]) -> list[str]:
    """Old spellings -> the common arguments (see ``contract.Alias``). Products named by an old
    flag come first in the result."""
    aliases = {a.flag: a for a in spec.aliases}
    out, products, i = [], [], 0
    while i < len(argv):
        tok = argv[i]
        flag, eq, val = tok.partition("=")
        a = aliases.get(flag)
        if a is None:
            out.append(tok)
            i += 1
            continue
        if a.takes_value and a.value is None:
            if not eq:
                i += 1
                if i >= len(argv):
                    raise SystemExit(f"{spec.name}: {flag} needs a value")
                val = argv[i]
        else:
            val = a.value
        i += 1
        if a.to == "none":
            continue
        if a.map and val is not None:
            val = ",".join(a.map.get(v, v) for v in val.split(","))
        if a.to == "product":
            products += [v for v in val.split(",") if v]
        elif a.to in ("start", "end"):
            if a.year:
                val = f"{int(val):04d}-01-01" if a.to == "start" else f"{int(val):04d}-12-31"
            out += [f"--{a.to}", val]
        elif a.to == "only":
            out += ["--only", val]
        elif a.to == "every":
            out += ["--every-minutes", val]
        elif a.to.startswith("--"):
            out += [a.to] if val is None else [a.to, val]
        else:
            raise ValueError(f"{spec.name}: alias {a.flag} -> {a.to!r} is not understood")
    return ([",".join(dict.fromkeys(products))] if products else []) + out


def add_spec_arguments(p: argparse.ArgumentParser, spec: Connector) -> None:
    names = ", ".join(f"{x.name} ({x.mode})" for x in spec.products)
    p.add_argument(
        "product",
        nargs="?",
        default=None,
        help=f"one of: {names}; a comma list for several (default: {','.join(spec.default_products)})",
    )
    p.add_argument("--start", default=None, help="first day (YYYY-MM-DD)")
    p.add_argument("--end", default=None, help="last day, inclusive (default: yesterday)")
    p.add_argument("--only", default=None, help="comma list: only these items of the product")
    p.add_argument("--force", action="store_true", help="fetch again what is on disk")
    p.add_argument("--once", action="store_true", help="a poll product: one round, then exit")
    p.add_argument("--dry-run", action="store_true", help="fetch nothing; print the chunks that would be written")
    p.add_argument("--every-minutes", type=float, default=None, help=argparse.SUPPRESS)
    for o in spec.options:
        kw: dict = {"help": o.help or None, "dest": o.dest}
        if o.action:
            kw.update(action=o.action, default=o.default if o.default is not None else False)
        else:
            kw.update(type=o.type, default=o.default)
            if o.choices:
                kw["choices"] = list(o.choices)
        p.add_argument(o.flag, **kw)


def to_options(spec: Connector, ns: argparse.Namespace) -> tuple[list[str], Options]:
    """(products, options) from parsed arguments."""
    products = [x for x in (ns.product or "").split(",") if x] or list(spec.default_products)
    for name in products:
        spec.product(name)  # KeyError names the products that exist
    return products, Options(
        start=parse_date(ns.start) if ns.start else None,
        end=parse_date(ns.end) if ns.end else None,
        only=tuple(x.strip() for x in ns.only.split(",") if x.strip()) if ns.only is not None else None,
        force=ns.force,
        once=ns.once,
        dry_run=ns.dry_run,
        every=dt.timedelta(minutes=ns.every_minutes) if ns.every_minutes else None,
        extra={o.dest: getattr(ns, o.dest) for o in spec.options},
    )


def parse_command(module, argv: list[str]) -> tuple[list[str], Options]:
    """(products, options) of a connector for the arguments after its name."""
    spec: Connector = module.SPEC
    p = argparse.ArgumentParser(prog=f"python -m soca_fm.ingest {spec.name}", add_help=False)
    add_spec_arguments(p, spec)
    p.add_argument("--repeat-minutes", type=float, default=None)
    try:
        return to_options(spec, p.parse_args(rewrite(spec, argv)))
    except KeyError as e:
        raise SystemExit(str(e.args[0])) from None


def progress_of(command: str) -> tuple[int, int, int] | None:
    """(chunks done, planned, of those still open) for an ingest command, from the local archive
    alone; None when the source has no plan for it. For the dashboard and the scheduler."""
    from . import chunks

    plans = _plans(command)
    if not plans:
        return None
    source = load(shlex.split(command)[0]).NAME
    each = [chunks.progress(source, p) for p in plans]
    return sum(e[0] for e in each), sum(e[1] for e in each), sum(e[2] for e in each)


def detail_of(command: str) -> dict | None:
    """What is here and what is missing of an ingest command, by year (``chunks.detail``); None as above."""
    from . import chunks

    plans = _plans(command)
    if not plans:
        return None
    return chunks.detail(load(shlex.split(command)[0]).NAME, [c for p in plans for c in p])


def _plans(command: str) -> list[list]:
    """The chunks of each product of a command that can be planned without asking the provider."""
    parts = shlex.split(command)
    module = load(parts[0])
    if not hasattr(module, "SPEC"):
        return []
    products, opts = parse_command(module, parts[1:])
    out = []
    for name in products:
        prod = module.SPEC.product(name)
        if prod.mode == "poll" or not prod.chunked or prod.plan_needs_network or not hasattr(module, "plan"):
            continue  # a plan that asks the provider is not made for a progress bar
        out.append(list(module.plan(name, opts)))
    return out


def run_spec(module, products: list[str], opts: Options) -> int:
    """Run the products one after another. One that fails is logged; the exit code says so."""
    failed = 0
    for name in products:
        try:
            out = module.run(name, opts)
            if opts.dry_run:
                for n in out or []:
                    print(f"{module.NAME} {name}: {n}")
        except Exception as e:
            failed += 1
            log.error("%s %s failed: %s: %s", module.NAME, name, type(e).__name__, e, exc_info=opts.dry_run)
    return 1 if failed else 0


# --------------------------------------------------------------------------- main
def _list(mods: dict) -> None:
    w = max(map(len, mods), default=4)
    for name, m in sorted(mods.items(), key=lambda kv: (kv[1].DOMAIN, kv[0])):
        print(f"{m.DOMAIN:<9} {name:<{w}}  auth: {m.AUTH or 'none'}")
        print(f"{'':<9} {'':<{w}}  {m.DESCRIPTION}")
        if hasattr(m, "SPEC"):
            print(f"{'':<9} {'':<{w}}  products: " + ", ".join(f"{p.name} ({p.mode})" for p in m.SPEC.products))


def _asked(argv: list[str]) -> str | None:
    """The source named on the command line (the first word that is not an option)."""
    return next((a for a in argv if not a.startswith("-")), None)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # a Windows console in a legacy code page: "→" must not end the run
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    argv = list(sys.argv[1:] if argv is None else argv)
    asked = _asked(argv)
    # Only the source that was asked for is imported: its import error ends the run, and another
    # source's broken import cannot disturb it. "list" and the help import everything.
    if asked and asked != "list":
        try:
            mods = {asked: load(asked)}
        except KeyError:
            mods = discover()
    else:
        mods = discover()
    p = argparse.ArgumentParser(
        prog="python -m soca_fm.ingest", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="source", required=True)
    sub.add_parser("list", help="list available sources")
    for name, m in mods.items():
        sp = sub.add_parser(name, help=m.DESCRIPTION, description=m.DESCRIPTION)
        if hasattr(m, "SPEC"):
            add_spec_arguments(sp, m.SPEC)
        else:
            m.add_arguments(sp)
        sp.add_argument(
            "--repeat-minutes",
            type=float,
            default=None,
            help="run again every N minutes, forever (generic refresh loop for any source)",
        )
    if asked in mods and hasattr(mods[asked], "SPEC"):
        i = argv.index(asked)
        argv = argv[: i + 1] + rewrite(mods[asked].SPEC, argv[i + 1 :])
    args = p.parse_args(argv)
    setup_logging(args.verbose)
    if args.source == "list":
        _list(mods)
        return 0
    module = mods[args.source]
    if hasattr(module, "SPEC"):
        try:
            products, opts = to_options(module.SPEC, args)
        except KeyError as e:
            p.error(str(e.args[0]))

        def once() -> int:
            return run_spec(module, products, opts)
    else:

        def once() -> int:
            module.run(args)
            return 0

    if not args.repeat_minutes:
        return once()
    while True:  # generic refresh loop: a failed round is logged and retried next round
        try:
            once()
        except Exception as e:
            log.error("%s failed: %s", args.source, e)
        log.info("%s: next run in %.0f min", args.source, args.repeat_minutes)
        time.sleep(args.repeat_minutes * 60)


if __name__ == "__main__":
    sys.exit(main())
