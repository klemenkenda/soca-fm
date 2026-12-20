"""One module per group of endpoints; ``ALL`` is what the application mounts under ``/api/v1``."""

from . import auth, catalogue, data, entities, events, health, latest, maps, ops, quantities, series, sources

ALL = [
    health.router,
    sources.router,
    catalogue.router,
    maps.router,
    quantities.router,
    entities.router,
    series.router,
    data.router,
    latest.router,
    events.router,
    auth.router,
    ops.router,
]
