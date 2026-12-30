"""What a portal's dashboard of safety says (D-237): of counted rows, without a look at the database.

Years and months are compared only as far as the report reaches: the running year is not set against whole ones."""

from __future__ import annotations

import datetime as dt
from statistics import median
from typing import Any

from soca_fm.store.queries.safety import KINDS

ALL_KINDS = (*KINDS, "other")
YEARS = 5  # whole years behind the usual one, and behind the usual month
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


def rate(counts: list[int], people: int | None) -> float | None:
    """Of the usual year, per 1,000 inhabitants: the median of ``counts``, as one storm would lift a mean to a multiple."""
    return round(1000 * median(counts) / people, 2) if people and counts else None


def peak(rows: list[dict[str, Any]], town: int, years: range) -> dict[str, Any] | None:
    """Of the year with the most among ``years``: the month with the most, and its most frequent kind. The kind is null where
    that is "other", as help to ill people is among it."""
    mine = [r for r in rows if r["entity_id"] == town and r["start"].year in years]

    def most(of: list[dict[str, Any]], key: Any) -> tuple[Any, int]:
        sums: dict[Any, int] = {}
        for r in of:
            sums[key(r)] = sums.get(key(r), 0) + r["n"]
        return max(sums.items(), key=lambda x: (x[1], str(x[0])))

    if not mine:
        return None
    year, n = most(mine, lambda r: r["start"].year)
    mine = [r for r in mine if r["start"].year == year]
    month, in_month = most(mine, lambda r: r["start"].replace(day=1))
    kind, of_kind = most([r for r in mine if r["start"].replace(day=1) == month], lambda r: r["kind"])
    named = kind in KINDS
    return {"year": year, "n": n, "month": month, "month_n": in_month, "kind": kind if named else None, "kind_n": of_kind if named else None}  # fmt: skip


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
