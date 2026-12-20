"""One module per group of endpoints; ``ALL`` is what the application mounts under ``/api/v1``."""

from . import auth, data, entities, health, latest, ops, quantities, series, sources

ALL = [
    health.router,
    sources.router,
    quantities.router,
    entities.router,
    series.router,
    data.router,
    latest.router,
    auth.router,
    ops.router,
]
