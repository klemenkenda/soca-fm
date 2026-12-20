"""The store: PostgreSQL with TimescaleDB and PostGIS (plan 04).

    db        the connection pool, COPY, frames
    jobs      the job queue (table ``job``)
    queries   every SQL statement that reads for somebody else lives there, as a function
    grants    which role may do what; called by the migrations
    loader    raw tables into obs, each exactly once; the service, backfill, reconcile, verify (plan 06)
    flags     a provider's remark on a value -> a row of the table ``flag``
    maintenance  compression and the aggregates' history, once after the backfill
    admin     roles, databases and passwords of an installation (``python -m soca_fm.store.admin``)

Needs the ``db`` extra. Nothing here is imported by ``ingest`` or ``jobs``: collection works without a database.
"""
