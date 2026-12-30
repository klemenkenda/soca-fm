"""What a portal's dashboard of safety says (D-237): of counted rows, without a look at the database.

Years and months are compared only as far as the report reaches: the running year is not set against whole ones."""

from __future__ import annotations

import datetime as dt
from typing import Any

from soca_fm.store.queries.safety import KINDS

ALL_KINDS = (*KINDS, "other")
YEARS = 5  # whole years for the rate per 1,000 inhabitants, and for the usual month
MONTHS = 24


def whole_years(first: dt.date, last: dt.date) -> tuple[int, int]:
    """The first and the last calendar year that the records cover whole; the last is missing days at most at its very end."""
    start = first.year + (first > dt.date(first.year, 1, 7))
    return start, last.year if (last.month, last.day) >= (
        12,
        31,
    ) else last.year - 1


def by_kind(rows: list[dict[str, Any]], town: int, years: range) -> dict[str, list[int]]:
    """Of one municipality, {kind: number in each year}; a year without one is 0, as the report covers it."""
    of = {(r["kind"], r["start"].year): r["n"] for r in rows if r["entity_id"] == town}
    return {k: [of.get((k, y), 0) for y in years] for k in ALL_KINDS}


def rate(count: float, people: int | None, years: int) -> float | None:
    """A year per 1,000 inhabitants."""
    return round(1000 * count / people / years, 2) if people and years > 0 else None


def months(rows: list[dict[str, Any]], town: int, last: dt.date) -> list[dict[str, Any]]:
    """The last ``MONTHS`` whole months, each beside the median of the same month in the ``YEARS`` before it: one storm would
    lift a mean for years."""
    of: dict[tuple[int, int], int] = {}
    for r in rows:
        if r["entity_id"] == town:
            key = (r["start"].year, r["start"].month)
            of[key] = of.get(key, 0) + r["n"]
    whole = last + dt.timedelta(days=1)  # the month of the last record is whole only when that is its last day
    at = whole.year * 12 + whole.month - 1
    out = []
    for i in range(at - MONTHS, at):
        y, m = i // 12, i % 12 + 1
        before = sorted(of.get((y - n, m), 0) for n in range(1, YEARS + 1))
        out.append({"month": dt.date(y, m, 1), "n": of.get((y, m), 0), "usual": before[YEARS // 2]})
    return out
