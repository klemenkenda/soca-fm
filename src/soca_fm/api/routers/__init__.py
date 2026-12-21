"""One module per group of endpoints; ``ALL`` is what the application mounts under ``/api/v1``."""

from . import (
    alerts,
    auth,
    catalogue,
    dashboards,
    data,
    entities,
    events,
    forecasts,
    health,
    latest,
    maps,
    ops,
    quantities,
    series,
    sources,
    tiles,
)

ALL = [
    health.router,
    sources.router,
    catalogue.router,
    maps.router,
    tiles.router,
    quantities.router,
    entities.router,
    series.router,
    data.router,
    latest.router,
    events.router,
    alerts.router,
    forecasts.router,
    dashboards.router,
    auth.router,
    ops.router,
]
