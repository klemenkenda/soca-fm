"""What the queries need to know about who asks: an SQL condition for classed rows.

``soca_fm.auth.Access`` (plan 17) is the one implementation. The store names only this part of it,
so that it imports nothing from above itself. Every function of ``store.queries`` that returns rows
of source, series, entity, relation or their values takes an ``Access`` and puts its ``clause``
into the WHERE: rows are never fetched and then filtered.
"""

from __future__ import annotations

from typing import Protocol


class Access(Protocol):
    @property
    def everything(self) -> bool:
        """An admin or a job of ours: sees every class and every source."""
        ...

    def clause(
        self, class_column: str, source_column: str | None = None, place: str | None = None, *, event: str | None = None
    ) -> str:
        """An SQL condition made only of the class words and integers, never of request values."""
        ...

    def has_scope(self, scope: str) -> bool:
        """Whether the caller holds a scope (``ops``: system and data alerts, plan 11)."""
        ...
