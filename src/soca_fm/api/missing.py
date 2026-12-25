"""The page of missing data (D-204): the counts of ``soca_fm.completeness`` as rows of cells on one axis."""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

import psycopg

from soca_fm import admins_only, completeness
from soca_fm.completeness import reasons
from soca_fm.store.queries import missing as queries

from .access import Access

Conn = psycopg.Connection[Any]
SPANS = {"month": "day", "year": "week", "all": "year"}  # what a cell is
LIVE = 90  # days: a source with values since then is live, else an archive
STILL = 3 * 3600  # seconds: a paused download of which a part came since then is fetched elsewhere
MANY = 400  # cells of one answer at most


def next_cell(day: dt.date, unit: str) -> dt.date:
    if unit in ("day", "week"):
        return day + dt.timedelta(days=1 if unit == "day" else 7)
    if unit == "year":
        return dt.date(day.year + 1, 1, 1)
    return completeness.month_start(completeness.month_number(day) + 1)


def cell_of(day: dt.date, unit: str) -> dt.date:
    """The beginning of the cell a day is in."""
    if unit == "week":
        return day - dt.timedelta(days=day.weekday())
    return day if unit == "day" else day.replace(day=1) if unit == "month" else day.replace(month=1, day=1)


def axis(since: dt.date, until: dt.date, unit: str) -> list[dt.date]:
    out: list[dt.date] = []
    day = cell_of(since, unit)
    while day < until and len(out) < MANY:
        out.append(day)
        day = next_cell(day, unit)
    return out


def _span(conn: Conn, access: Access, span: str, today: dt.date) -> list[dt.date]:
    until = today + dt.timedelta(days=1)
    if span == "month":
        return axis(today - dt.timedelta(days=30), until, "day")
    if span == "year":
        return axis(today - dt.timedelta(days=52 * 7), until, "week")
    return axis(queries.first_month(conn, access) or today, until, "year")


def _share(row: dict[str, Any]) -> float | None:
    return round(row["missing"] / row["due"], 4) if row["due"] else None


def _why(looked: list[dict[str, Any]], ran: tuple[int, int, int] | None) -> dict[str, Any] | None:
    """The reason of a day from what was looked up of its gaps; None: it has none."""
    if not looked:
        return None
    in_files, absent, unread, unknown = (
        sum(r[k] or 0 for r in looked) for k in ("in_files", "absent", "unread", "unknown")
    )
    return reasons.why(in_files, absent, unread, unknown, ran)


def _hidden(access: Access) -> frozenset[str]:
    """Sources only a logged in admin may know of (D-202). The queries leave them out already; this is the second lock."""
    return frozenset() if access.everything and access.via != "token" else admins_only.NAMES


def _cell(row: dict[str, Any], fewer: bool, why: dict[str, Any] | None = None, once: bool = False) -> dict[str, Any]:
    keep = ("came", "due", "missing", "series", "short", "silent", "untold", "whole", "doubtful", "hidden")
    if once and row["due"] == 0:  # not a gap: nobody asked
        why = {"code": "not_asked", "n": None, "of": None}
    return {"start": row["start"], **{k: row[k] for k in keep}, "fewer": fewer, "why": why}


def _fetching(downloads: Sequence[dict[str, Any]], now: dt.datetime) -> dict[tuple[str, str], dict[str, Any]]:
    """The feeds whose history is still being downloaded: parts still to come, of all. Of a source with several feeds
    the command has to say which (``--dataset``); else it cannot be told. ``paused``: all that lack parts are held on
    this machine, and no part came lately, as another one may fetch them and bring them here."""
    of: dict[tuple[str, str], dict[str, Any]] = {}
    for d in downloads:
        if not (parts := d["parts"]):
            continue
        feed = ""
        if d["source"] in completeness.split_sources():
            if not (said := re.search(r"--dataset[ =](\w+)", d["command"])):
                continue
            feed = said[1]
        sums = of.setdefault((d["source"], feed), {"missing": 0, "total": 0, "paused": True})
        sums["missing"] += parts["missing"]
        sums["total"] += parts["total"]
        if parts["missing"] and (d["activity"] != "paused" or now.timestamp() - (d["last_part"] or 0) < STILL):
            sums["paused"] = False
    return {k: v for k, v in of.items() if v["missing"]}


def overview(
    conn: Conn, access: Access, span: str, now: dt.datetime, downloads: Sequence[dict[str, Any]] = ()
) -> dict[str, Any]:
    """A row per source and feed, those with the most missing first. ``downloads``: those of history the caller may
    see; a feed still being fetched says so, also before its first value."""
    today = now.astimezone(completeness.ZONE).date()
    unit, starts = SPANS[span], _span(conn, access, span, today)
    hidden = _hidden(access)
    late = {(r["source"], r["feed"]): r for r in queries.delays(conn, access)}
    by: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in queries.cells(conn, access, unit, starts[0]):
        by[r["source"], r["feed"]].append(r)
    looked: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    ran: dict[Any, tuple[int, int, int]] = {}
    if unit == "day":
        until = starts[-1] + dt.timedelta(days=1)
        ran = queries.runs(conn, access, starts[0], until)
        for r in queries.lookups(conn, access, starts[0], until):
            looked[r["source"], r["feed"], r["start"]].append(r)
    rows, irregular = [], []
    known, places = queries.feeds(conn, access), queries.feed_places(conn, access)
    fetching, titles = _fetching(downloads, now), {f["source"]: f["title"] for f in known}
    here = {(f["source"], f["feed"]) for f in known}
    known += [
        {"source": s, "feed": f, "title": titles[s], "first_ts": None, "last_ts": None}
        for s, f in sorted(fetching)
        if s in titles and (s, f) not in here
    ]
    for f in known:
        source, feed = f["source"], f["feed"]
        if source in hidden:
            continue
        name = {
            "source": source, "feed": feed, "place_name": places.get((source, feed)), "title": f["title"],
            "first": f["first_ts"], "last": f["last_ts"],
        }  # fmt: skip
        if completeness.rule_of(source, feed).how == "irregular":
            irregular.append(name)
            continue
        mine = by.get((source, feed), [])
        due, missing = sum(r["due"] for r in mine), sum(r["missing"] for r in mine)
        delay, once = late.get((source, feed)), completeness.rule_of(source, feed).how == "once"
        rows.append(
            {
                **name,
                "live": f["last_ts"] is not None and f["last_ts"] >= now - dt.timedelta(days=LIVE),
                "due": due,
                "missing": missing,
                "complete": missing <= completeness.COMPLETE * due and (source, feed) not in fetching,
                "fetching": fetching.get((source, feed)),
                "delay_h": round(delay["delay_s"] / 3600, 1) if delay and not once else None,
                "delay_from": "once" if once else delay["delay_from"] if delay else None,
                # fewer than once: what is usual now is under 85 % of what the same series brought at their best
                "cells": [
                    _cell(
                        r,
                        r["usual"] < 0.85 * r["once"],
                        _why(looked[source, feed, r["start"]], ran.get((source, r["start"]))),
                        once,
                    )
                    for r in mine
                ],
            }
        )
    rows.sort(key=lambda r: (not r["live"], -(r["missing"] / r["due"] if r["due"] else 0), r["source"], r["feed"]))
    return {
        "span": span, "unit": unit, "starts": starts, "counted_at": queries.counted_at(conn, access), "rows": rows,
        "irregular": irregular,
    }  # fmt: skip


def detail(
    conn: Conn, access: Access, source: str, feed: str, unit: str, since: dt.date, until: dt.date
) -> dict[str, Any] | None:
    """One source nearer: its own cells, and the places (or series without one) with something missing in them."""
    known = [f for f in queries.feeds(conn, access, source) if f["feed"] == feed]
    if not known or source in _hidden(access):
        return None
    starts = axis(since, until, unit)
    whole = queries.cells(conn, access, unit, starts[0], until, source)
    split, once = source in completeness.split_sources(), completeness.rule_of(source, feed).how == "once"
    gaps = queries.places(conn, access, source, unit, starts[0], until, feed=feed if split else None)
    by_day: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    ran: dict[Any, tuple[int, int, int]] = {}
    if unit == "day":
        ran = queries.runs(conn, access, starts[0], until)
        for r in queries.lookups(conn, access, starts[0], until, source):
            if r["feed"] == feed:
                by_day[r["start"]].append(r)
                by_day[r["series_id"], r["start"]].append(r)
    of: dict[Any, dict[str, Any]] = {}
    for g in gaps:
        key = ("place", g["place"]) if g["place"] is not None and g["name"] else ("series", g["series_id"])
        row = of.setdefault(
            key,
            {"place": g["place"] if key[0] == "place" else None, "name": g["name"] or g["key"], "series": set(),
             "missing": 0, "cells": {}},
        )  # fmt: skip
        row["series"].add(g["series_id"])
        row["missing"] += g["due"] - g["came"]
        cell = row["cells"].setdefault(
            g["start"], {"start": g["start"], "due": 0, "came": 0, "missing": 0, "whole": 0, "looked": []}
        )
        cell["looked"] += by_day.get((g["series_id"], g["start"]), [])
        cell["due"] += g["due"]
        cell["came"] += g["came"]
        cell["missing"] += g["due"] - g["came"]
        cell["whole"] = max(cell["whole"], g["whole"])
    for row in of.values():
        for cell in row["cells"].values():
            cell["why"] = _why(cell.pop("looked"), ran.get((source, cell["start"])))
    places = sorted(of.values(), key=lambda r: (-r["missing"], r["name"]))
    return {
        "source": source, "feed": feed, "title": known[0]["title"], "unit": unit, "starts": starts,
        "cells": [
            _cell(r, r["usual"] < 0.85 * r["once"], _why(by_day.get(r["start"], []), ran.get((source, r["start"]))), once)
            for r in whole
            if r["feed"] == feed
        ],
        "n_places": len(places),
        "places": [
            {**p, "series": len(p["series"]), "cells": [p["cells"][k] for k in sorted(p["cells"])]}
            for p in places[: queries.PLACES]
        ],
    }  # fmt: skip


def at_place(conn: Conn, access: Access, entity: int, now: dt.datetime) -> dict[str, Any] | None:
    """The last 31 days of one place: its series with something missing."""
    today = now.astimezone(completeness.ZONE).date()
    starts = _span(conn, access, "month", today)
    until = starts[-1] + dt.timedelta(days=1)
    if (known := queries.judged_at(conn, access, entity)) is None:
        return None
    judged = {s["key"]: (s["source"], completeness.feed_of(s["source"], s["key"])) for s in known}
    judged = {k: f for k, f in judged.items() if f[0] not in _hidden(access) and completeness.rule_of(*f).by_values}
    names = sorted({f[0] for f in judged.values()})
    due = {
        (r["source"], r["feed"], r["start"])
        for name in names
        for r in queries.cells(conn, access, "day", starts[0], until, name)
        if r["due"] > 0
    }
    ran = queries.runs(conn, access, starts[0], until) if names else {}
    of: dict[int, dict[str, Any]] = {}
    gaps = queries.places(conn, access, None, "day", starts[0], until, entity=entity) if names else []
    looked = {
        (r["series_id"], r["start"]): r
        for name in sorted({g["source"] for g in gaps})
        for r in queries.lookups(conn, access, starts[0], until, name)
    }
    for g in gaps:
        if g["key"] not in judged:
            continue
        feed = judged[g["key"]]
        row = of.setdefault(
            g["series_id"],
            {
                "series_id": g["series_id"],
                "key": g["key"],
                "cells": [],
                "waiting": [d for d in starts if (*feed, d) not in due],
            },
        )
        found = looked.get((g["series_id"], g["start"]))
        why = _why([found] if found else [], ran.get((feed[0], g["start"])))
        missing = g["due"] - g["came"]
        row["cells"].append(
            {
                "start": g["start"],
                "due": g["due"],
                "came": g["came"],
                "missing": missing,
                "whole": g["whole"],
                "why": why,
            }
        )
    series = sorted(of.values(), key=lambda r: (-sum(c["missing"] for c in r["cells"]), r["key"]))
    return {"entity_id": entity, "starts": starts, "judged": len(judged), "series": series}


# ------------------------------------------------------------------ the last 24 hours
def _day_of_hours(now: dt.datetime) -> list[dt.datetime]:
    """The hours shown: 24 whole ones, and the one before them, as the count may be an hour old."""
    to = now.astimezone(dt.UTC).replace(minute=0, second=0, microsecond=0)
    return [to - dt.timedelta(hours=h) for h in range(25, 0, -1)]


def _hour(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in ("start", "due", "came", "missing", "series", "short", "silent")}


def last_day(conn: Conn, access: Access, now: dt.datetime) -> dict[str, Any]:
    """A row per source and feed that comes within the day, those with the most missing first."""
    starts, hidden = _day_of_hours(now), _hidden(access)
    by: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in queries.hours(conn, access, starts[0]):
        if r["source"] not in hidden:
            by[r["source"], r["feed"]].append(r)
    rows, places = [], queries.feed_places(conn, access)
    for (source, feed), mine in by.items():
        due, missing = sum(r["due"] for r in mine), sum(r["missing"] for r in mine)
        if due == 0:  # it comes once a day or later: its days are judged, not its hours
            continue
        complete = missing <= completeness.COMPLETE * due
        rows.append(
            {
                "source": source,
                "feed": feed,
                "place_name": places.get((source, feed)),
                "due": due,
                "missing": missing,
                "complete": complete,
                "cells": [_hour(r) for r in mine],
            }
        )
    rows.sort(key=lambda r: (-r["missing"] / r["due"], r["source"], r["feed"]))
    return {"starts": starts, "rows": rows}


def last_day_of(conn: Conn, access: Access, source: str, feed: str, now: dt.datetime) -> dict[str, Any] | None:
    """The places of one source with something missing in the last 24 hours, the worst first."""
    known = queries.feeds(conn, access, source)
    if source in _hidden(access) or not any(f["feed"] == feed for f in known):
        return None
    starts = _day_of_hours(now)
    waiting = {
        r["start"] for r in queries.hours(conn, access, starts[0], source) if r["feed"] == feed and r["due"] == 0
    }
    of: dict[Any, dict[str, Any]] = {}
    for g in queries.places_by_hour(conn, access, source, starts[0]):
        if completeness.feed_of(source, g["key"]) != feed:
            continue
        placed = g["place"] is not None and g["name"]
        row = of.setdefault(
            ("place", g["place"]) if placed else ("series", g["series_id"]),
            {
                "place": g["place"] if placed else None,
                "name": g["name"] or g["key"],
                "of": set(),
                "missing": 0,
                "by": {},
            },
        )
        row["of"].add(g["series_id"])
        row["missing"] += g["due"] - g["came"]
        cell = row["by"].setdefault(g["start"], {"start": g["start"], "due": 0, "came": 0, "missing": 0})
        cell["due"] += g["due"]
        cell["came"] += g["came"]
        cell["missing"] += g["due"] - g["came"]
    places = sorted(of.values(), key=lambda r: (-r["missing"], r["name"]))
    return {
        "source": source, "feed": feed, "starts": starts, "waiting": sorted(waiting), "n_places": len(places),
        "places": [
            {"place": p["place"], "name": p["name"], "series": len(p["of"]), "missing": p["missing"],
             "cells": [p["by"][k] for k in sorted(p["by"])]}
            for p in places[: queries.PLACES]
        ],
    }  # fmt: skip
