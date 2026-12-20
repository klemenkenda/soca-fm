"""Ingestion: one module per data source (see docs/DATA_SOURCES.md).

A connector declares what it is and how it runs (``contract.py``, plan 09)::

    NAME, DOMAIN, DESCRIPTION, AUTH, PROVENANCE      the facts, also read by the catalogue
    SPEC = Connector(name=NAME, ..., products=[Product("archive", mode="backfill"), ...])
    run(product, opts) -> list of chunk names written (in a dry run: that would be written)
    plan(product, opts) -> list[Chunk]               for products that consist of chunks

and uses the shared helpers: ``timeutil`` (the only place that names a time zone), ``textutil``,
``http`` (session, one retry loop), ``chunks`` (what is left to do), ``meta`` (SeriesMeta),
``poller`` (feeds that show only the present).

Run with ``python -m soca_fm.ingest <source> [product] [options]``; ``list`` shows all.
Modules not yet migrated still define ``add_arguments(parser)`` and ``run(args)``.
"""
