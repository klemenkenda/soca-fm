"""The shapes of the answers. They make the OpenAPI document; the tests hold every answer against them.

Handlers serialise what the store gives directly (``cache.dumps``) and do not pass it through these
models again: that would double the time of a large answer. A field that is in an answer and not in
its model, or the other way round, fails the tests.
"""

from .common import Credit, Health, Problem, Ready
from .data import DataQuery, DataSeries, LatestItem, LatestPage, QueryData, SeriesData
from .events import Event, EventDetail, EventPage, EventType, EventTypeList
from .registry import (
    Entity,
    EntityDetail,
    EntityPage,
    FeatureCollection,
    Neighbourhood,
    Quantity,
    QuantityPage,
    Series,
    SeriesDetail,
    SeriesPage,
    Source,
    SourceDetail,
    SourcePage,
)

__all__ = [
    "Credit",
    "DataQuery",
    "DataSeries",
    "Entity",
    "EntityDetail",
    "EntityPage",
    "Event",
    "EventDetail",
    "EventPage",
    "EventType",
    "EventTypeList",
    "FeatureCollection",
    "Health",
    "LatestItem",
    "LatestPage",
    "Neighbourhood",
    "Problem",
    "Quantity",
    "QuantityPage",
    "QueryData",
    "Ready",
    "Series",
    "SeriesData",
    "SeriesDetail",
    "SeriesPage",
    "Source",
    "SourceDetail",
    "SourcePage",
]
