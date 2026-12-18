"""Ingestion: one module per data source (see docs/DATA_SOURCES.md).

A source module defines::

    NAME: str            CLI sub-command name
    DOMAIN: str          hydro | aq | meteo | nwp | energy | marine | satellite | static | calendar | socio
    DESCRIPTION: str     one-line description
    AUTH: str | None     credential(s) needed (env var names), or None
    add_arguments(parser) -> None
    run(args) -> None

Run with ``python -m soca_fm.ingest <source> [options]``; ``list`` shows all.
"""
