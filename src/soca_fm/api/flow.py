"""The data flow as a diagram: from the sources to what a user may see, counted in records.

No SQL and no files: ``build`` takes the counts (``store.queries.flow``) and the supervisor's record
of the downloads, and returns the nodes and links of a Sankey diagram with a line per source.

The columns of the diagram, left to right:

0. ``domain:*``   the field of the source (weather, energy, ...); the smallest are one node
1. ``step:*``     how far the download of the record's source is: complete, still downloading, a
                  source that is only collected live (it has no archive to download), or a register
                  downloaded whole now and then (places, buildings, zones: nothing over time)
2. ``store:*``    where a collected record is kept: the database (a forecast's values too), the lake,
                  the table of events, or a register (a row of a place, a building, a grid cell)
3. ``kind:*``     what it is: a measurement, a model's value, a statistic, an event, ...
4. ``access:*``   who may see it in the pages and dashboards

What is still to download is a guess, drawn as one (``step:waiting``). The downloads count parts (a
station and a year, a month of a grid), not records, and parts differ in size by orders of magnitude:
scaling a source's records by its parts gave 8 billion for one source. So a download is weighed by
the files of its own product where the loader's ledger knows them (rows per loaded file whose name
begins with a word of the download's command: ``halfhourly``, ``daily``, ``recent``); else by the
smallest such figure of the source; else, for a source of the lake, by the source's records per part
that is here. A download with none of these has no guess and is named in ``waiting_unknown``.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

Row = Mapping[str, Any]

DOMAINS_SHOWN = 8  # the rest are one node, "other"
SMALL_KIND = 0.002  # a kind with less than this share of the records joins "other"


def plans(downloads: Mapping[str, Any] | None, sources: Iterable[str]) -> dict[str, tuple[int, int]]:
    """{source: (parts done, parts planned)} from the supervisor's downloads. A download is a job
    ``dl_<source>[_<product>...]``; the longest source name that begins it is its source."""
    names = sorted(sources, key=len, reverse=True)
    out: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for d in (downloads or {}).values():
        job, plan = str(d.get("job") or ""), d.get("plan") or {}
        if not job.startswith("dl_") or not plan.get("total"):
            continue
        rest = job[3:]
        source = next((n for n in names if rest == n or rest.startswith(n + "_")), None)
        if source:
            out[source][0] += int(plan.get("done") or 0)
            out[source][1] += int(plan["total"])
    return {k: (v[0], v[1]) for k, v in out.items()}


def _source_of(job: str, names: list[str]) -> str | None:
    rest = job[3:] if job.startswith("dl_") else ""
    return next((n for n in names if rest == n or rest.startswith(n + "_")), None)


def waiting(
    downloads: Mapping[str, Any] | None,
    records: Mapping[str, int],
    words: Mapping[str, list[tuple[str, int, int]]],
) -> tuple[dict[str, int], list[str]]:
    """({source: records still to download, a guess}, [downloads without a guess]). ``records``: what
    each source has here; ``words``: per source (first word of a file name, files, rows) of its loaded
    files. See the head of this module for how a download is weighed."""
    names = sorted(records, key=len, reverse=True)
    done_of: dict[str, int] = defaultdict(int)
    todo = []
    for command, d in (downloads or {}).items():
        plan = d.get("plan") or {}
        source = _source_of(str(d.get("job") or ""), names)
        if not source or not plan.get("total"):
            continue
        done_of[source] += int(plan.get("done") or 0)
        if int(plan["total"]) > int(plan.get("done") or 0):
            todo.append((source, str(command), int(plan["total"]) - int(plan.get("done") or 0)))
    out: dict[str, int] = defaultdict(int)
    unknown = []
    for source, command, left in todo:
        tokens = set(re.split(r"[^a-z0-9]+", command.lower()))
        known = [(w, f, r) for w, f, r in words.get(source, []) if f > 0 and r > 0]
        own = [(f, r) for w, f, r in known if w.split("_")[0] in tokens]
        if own:
            density = sum(r for _, r in own) / sum(f for f, _ in own)
        elif known:
            density = min(r / f for _, f, r in known)
        elif done_of[source] > 0 and records.get(source, 0) > 0:
            density = records[source] / done_of[source]
        else:
            unknown.append(command)
            continue
        out[source] += round(left * density)
    return dict(out), sorted(unknown)


def _here(s: Mapping[str, Any]) -> int:
    """The records of a source that are here, in any store."""
    return int(s["db"] + s["lake"] + s["events"] + s.get("registers", 0))


def step(plan: tuple[int, int] | None) -> str:
    """How far the download of a source is: ``live`` (it has none), ``complete`` or ``downloading``."""
    if not plan or plan[1] <= 0:
        return "live"
    return "complete" if plan[0] >= plan[1] else "downloading"


def build(
    series_rows: Iterable[Row],
    event_rows: Iterable[Row],
    source_rows: Iterable[Row],
    downloads: Mapping[str, Any] | None,
    aggregates: Mapping[str, int] | None = None,
    file_rows: Iterable[Row] = (),
    forecast_rows: Iterable[Row] = (),
    register_rows: Iterable[Row] = (),
) -> dict[str, Any]:
    per: dict[str, dict[str, Any]] = {}
    for r in source_rows:
        per[r["source"]] = {
            "source": r["source"], "domain": r["domain"], "series": 0, "db": 0, "lake": 0, "events": 0, "registers": 0,
            "parts_done": None, "parts_planned": None, "step": "live", "waiting": 0,
        }  # fmt: skip
    for name, plan in plans(downloads, per).items():
        per[name]["parts_done"], per[name]["parts_planned"] = plan
        per[name]["step"] = step(plan)
    series_rows, event_rows, register_rows = list(series_rows), list(event_rows), list(register_rows)
    # a source with registers and nothing over time is not "live": it is downloaded whole now and then
    over_time = {r["source"] for r in series_rows if r["records"]} | {r["source"] for r in event_rows}
    forecast_rows = list(forecast_rows)
    over_time |= {r["source"] for r in forecast_rows if r["records"]}
    for r in register_rows:
        s = per.get(r["source"])
        if s is not None and s["step"] == "live" and r["source"] not in over_time and r["records"]:
            s["step"] = "register"
    # (domain, step, store, kind, access) -> records
    cells: dict[tuple[str, str, str, str, str], int] = defaultdict(int)
    for r in series_rows:
        s = per.get(r["source"])
        if s is None:
            continue
        store = "lake" if r["backend"] == "lake" else "db"
        if r["kind"] != "reading":  # single readings of road sections are records, but no series (D-126)
            s["series"] += int(r["series"])
        s[store] += int(r["records"])
        cells[(s["domain"], s["step"], store, str(r["kind"] or "other"), r["access_class"])] += int(r["records"])
    for r in event_rows:
        s = per.get(r["source"])
        if s is None:
            continue
        s["events"] += int(r["records"])
        cells[(s["domain"], s["step"], "event", "event", r["access_class"])] += int(r["records"])
    for r in forecast_rows:
        s = per.get(r["source"])
        if s is None:
            continue
        s["db"] += int(r["records"])
        cells[(s["domain"], s["step"], "db", str(r["kind"] or "forecast"), r["access_class"])] += int(r["records"])
    for r in register_rows:
        s = per.get(r["source"])
        if s is None:
            continue
        s["registers"] += int(r["records"])
        cells[(s["domain"], s["step"], "register", "register", r["access_class"])] += int(r["records"])
    total = sum(cells.values())
    words: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
    for r in file_rows:
        words[r["source"]].append((str(r["word"]), int(r["files"]), int(r["rows"] or 0)))
    guess, unknown = waiting(downloads, {n: _here(s) for n, s in per.items()}, words)
    for name, n in guess.items():
        per[name]["waiting"] = n
    by_domain: dict[str, int] = defaultdict(int)
    for (domain, *_), n in cells.items():
        by_domain[domain] += n
    for s in per.values():
        by_domain[s["domain"]] += s["waiting"]
    shown = {d for d, _ in sorted(by_domain.items(), key=lambda x: -x[1])[:DOMAINS_SHOWN] if d != "other"}
    by_kind: dict[str, int] = defaultdict(int)
    for (_, _, _, kind, _), n in cells.items():
        by_kind[kind] += n
    small = {k for k, n in by_kind.items() if total and n < SMALL_KIND * total and k not in ("event", "register")}

    # a band keeps the field of its source all the way, so the page can colour it
    links: dict[tuple[str, str, str], int] = defaultdict(int)
    for (domain, state, store, kind, access), n in cells.items():
        d = f"domain:{domain if domain in shown else 'other'}"
        k = f"kind:{'other' if kind in small else kind}"
        links[(d, f"step:{state}", domain)] += n
        links[(f"step:{state}", f"store:{store}", domain)] += n
        links[(f"store:{store}", k, domain)] += n
        links[(k, f"access:{access}", domain)] += n
    for s in per.values():
        if s["waiting"]:
            links[(f"domain:{s['domain'] if s['domain'] in shown else 'other'}", "step:waiting", s["domain"])] += s[
                "waiting"
            ]
    links = {k: v for k, v in links.items() if v > 0}

    order = ["domain", "step", "store", "kind", "access"]
    value: dict[str, int] = defaultdict(int)
    for (a, b, _), n in links.items():
        value[b] += n
        if a.startswith("domain:"):
            value[a] += n
    nodes = [
        {"id": i, "column": order.index(i.split(":")[0]), "records": n}
        # the largest first; what only waits stands below what is here
        for i, n in sorted(
            value.items(), key=lambda x: (order.index(x[0].split(":")[0]), x[0] == "step:waiting", -x[1])
        )
    ]
    agg = dict(aggregates or {})
    return {
        "nodes": nodes,
        "links": [
            {"source": a, "target": b, "domain": d, "records": n}
            for (a, b, d), n in sorted(links.items(), key=lambda x: (-x[1], x[0]))
        ],
        "sources": sorted(per.values(), key=lambda s: (-(_here(s) + s["waiting"]), s["source"])),
        "facts": {
            "sources": len(per),
            "sources_with_records": sum(1 for s in per.values() if _here(s) > 0),
            "series": sum(s["series"] for s in per.values()),
            "collected": total,
            "waiting": sum(s["waiting"] for s in per.values()),
            "waiting_unknown": unknown,
            "parts_done": sum(s["parts_done"] or 0 for s in per.values()),
            "parts_planned": sum(s["parts_planned"] or 0 for s in per.values()),
            "downloading": sorted(n for n, s in per.items() if s["step"] == "downloading"),
            "db": sum(s["db"] for s in per.values()),
            "lake": sum(s["lake"] for s in per.values()),
            "events": sum(s["events"] for s in per.values()),
            "registers": sum(s["registers"] for s in per.values()),
            "hourly": agg.get("obs_1h"),
            "daily": agg.get("obs_1d"),
        },
    }


__all__ = ["build", "plans", "step", "waiting"]
