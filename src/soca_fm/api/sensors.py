"""Whether the sensors of a place work (D-233): one state per measurement, and one per station.

A value is awaited after the usual time between two of them and the usual delay of its feed. The alerts of the rules go
by a fixed number of hours, and only for some sources; this asks what is usual, for every source.

- ``works``: the newest value is no older than two usual steps (at least an hour) and the usual delay.
- ``late``: older than that.
- ``silent``: older than three usual steps (at least six hours, as in the rule ``stale``) and the usual delay, or than
  the series itself is given (``meta.silent_after_h``).
- ``off``: nothing is awaited. ``season``: it rests now, as in the years before; ``ended``: nothing for ``GONE`` days;
  ``irregular``: its values come without a rhythm; ``archive``: read up to its last value and not asked again until
  the archive has more, so nobody knows that anything is missing, and files handed over, however new their last value is; ``elsewhere``: the same quantity comes from the same station by another feed, as from the live one while the archive is some days behind.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any

from soca_fm.completeness import BY_HAND, GONE, rule_of
from soca_fm.registry.series_names import fuel_rank, slovenian
from soca_fm.store.flags import NOT_EXACT

DAYS = 30
DAY_S = 86400.0
UNKNOWN_DELAY = DAY_S  # of a feed that nothing is known of yet: nobody is blamed too early

Row = dict[str, Any]


def interval(row: Row) -> float | None:
    """The usual seconds between two values: as they come, else as the series says."""
    if (row["step"] or 1) > 1:
        return float(row["step"]) * DAY_S
    if row["usual"]:
        return DAY_S / float(row["usual"])
    return float(row["period_s"]) if row["period_s"] else None


def share(row: Row, today: dt.date) -> float | None:
    """Of the values due in the last ``DAYS`` whole days, the part that came. None: what is due is not known."""
    if not row["usual"] or rule_of(row["source"], row["feed"]).how != "time":
        return None  # of an archive the days that nobody asked for yet would count as missing
    first = today - dt.timedelta(days=DAYS)
    if row["last_ts"].date() < first:
        return 0.0
    days = (today - max(first, row["first_ts"].date() if row["first_ts"] else first)).days
    if days <= 0:
        return None
    due = row["usual"] * math.ceil(days / (row["step"] or 1))
    return round(min(1.0, max(0.0, 1 - row["missing"] / due)), 3)


def judged(row: Row, delay: float | None, now: dt.datetime, today: dt.date) -> Row:
    """The state of a measurement and what it was judged by."""
    step = interval(row)
    behind = UNKNOWN_DELAY if delay is None else delay
    late = behind + max(3600.0, 2 * (step or 0))
    silent = max(late, behind + max(6 * 3600.0, 3 * (step or 0)), (row["own_h"] or 0) * 3600.0)
    age = (now - row["last_ts"]).total_seconds()
    state, reason = "works", None
    rule = rule_of(row["source"], row["feed"])
    if not rule.by_values:
        state, reason = "off", "irregular"
    elif rule.how == "once" and (age > late or row["source"] in BY_HAND):
        state, reason = "off", "archive"
    elif age > silent and row["season"]:
        state, reason = "off", "season"
    elif age > max(GONE * DAY_S, silent):
        state, reason = "off", "ended"
    elif age > silent:
        state = "silent"
    elif age > late:
        state = "late"
    waits = reason not in ("irregular", "archive")
    return {
        "state": state,
        "reason": reason,
        "interval_s": round(step) if step else None,
        "late_after_s": round(late) if waits else None,
        "silent_after_s": round(silent) if waits else None,
        "silent_since": row["last_ts"] if state == "silent" else None,
        "share_30d": 0.0 if reason == "ended" else share(row, today),
    }


def not_missed(rows: list[Row], judgements: list[Row]) -> None:
    """Of one station: what does not come by one feed while the same quantity comes by another is no lack."""
    comes: dict[str, set[tuple[str, str]]] = {}
    for r, j in zip(rows, judgements, strict=True):
        if j["state"] == "works" and r["quantity"]:
            comes.setdefault(r["quantity"], set()).add((r["source"], r["feed"]))
    for r, j in zip(rows, judgements, strict=True):
        if j["state"] in ("silent", "late") and comes.get(r["quantity"], set()) - {(r["source"], r["feed"])}:
            j.update(state="off", reason="elsewhere", silent_since=None)


def of_station(states: list[str]) -> str:
    """``partly``: some of its measurements come and others do not. What is off counts only when all is."""
    on = {s for s in states if s != "off"}
    if not on:
        return "off"
    if len(on) == 1:
        return on.pop()
    return "partly" if "works" in on else "late"


ORDER = ("silent", "late", "partly", "works", "off")  # what needs a look comes first


def page(
    found: list[Row], states: list[str] | None, limit: int, after: tuple[int, str, int] | None
) -> tuple[list[Row], tuple[int, str, int] | None]:
    """The stations in these states after that place in the order, and the place of the last one if more follow."""

    def place(s: Row) -> tuple[int, str, int]:
        return ORDER.index(s["state"]), s["name"], s["entity_id"]

    left = sorted((s for s in found if not states or s["state"] in states), key=place)
    left = [s for s in left if after is None or place(s) > after]
    return left[:limit], place(left[limit - 1]) if len(left) > limit else None


def stations(
    rows: list[Row], delays: dict[tuple[int, str], float], alerts: dict[int, list[Row]], now: dt.datetime, today: dt.date, lang: str
) -> list[Row]:  # fmt: skip
    """The stations with their measurements, from the rows of ``queries.orgs.sensors``."""
    found: dict[int, Row] = {}
    judgements = [judged(r, delays.get((r["source_id"], r["feed"])), now, today) for r in rows]
    at: dict[int, list[int]] = {}
    for i, r in enumerate(rows):
        at.setdefault(r["entity_id"], []).append(i)
    for there in at.values():
        not_missed([rows[i] for i in there], [judgements[i] for i in there])
    for r, judgement in zip(rows, judgements, strict=True):
        place = found.setdefault(
            r["entity_id"],
            {
                **{k: r[k] for k in ("entity_id", "type", "kind", "lon", "lat", "municipality_id")},
                "name": r["place"],
                "river": r.get("river"),
                "sources": {},
                "series": [],
            },
        )
        source = place["sources"].setdefault(
            r["source"],
            {"name": r["source"], "title": r["source_title"], "publisher": r["publisher"], "restricted": False},
        )
        source["restricted"] |= r["restricted"]
        first, second = ("quantity_sl", "quantity_en") if lang == "sl" else ("quantity_en", "quantity_sl")
        place["series"].append(
            {
                **{k: r[k] for k in ("series_id", "source", "quantity", "variable", "name", "unit")},
                "name_sl": slovenian(r["name"]) if r["name"] else None,
                **{k: r[k] for k in ("last_ts", "last_value")},
                "quantity_name": r[first] or r[second],
                "flag": NOT_EXACT.get(r["flag"]),
                "marks": r.get("marks"),
                "live": r["source"] not in BY_HAND,
                **judgement,
                "alerts": alerts.get(r["series_id"], []),
            }
        )
    for place in found.values():
        if all(s["quantity"] == "fuel_price" for s in place["series"]):
            place["series"].sort(key=lambda s: (fuel_rank(s["variable"]), -s["last_ts"].timestamp()))
        place["sources"] = list(place["sources"].values())
        place["state"] = of_station([s["state"] for s in place["series"]])
        place["last_ts"] = max(s["last_ts"] for s in place["series"])
        place["silent_since"] = place["last_ts"] if place["state"] == "silent" else None
    return list(found.values())
