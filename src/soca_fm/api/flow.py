"""The data flow as a diagram: from the sources to what a user may see, counted in records.

No SQL and no files: ``build`` takes the counts (``store.queries.flow``) and the supervisor's record
of the downloads, and returns the nodes and links of a Sankey diagram with a line per source.

The columns of the diagram, left to right:

0. ``domain:*``   the field of the source (weather, energy, ...); the smallest are one node
1. ``step:*``     how far the download of the record's source is: complete, still downloading, or a
                  source that is only collected live (it has no archive to download)
2. ``store:*``    where a collected record is kept: the database, the lake, the table of events
3. ``kind:*``     what it is: a measurement, a model's value, a statistic, an event, ...
4. ``access:*``   who may see it in the pages and dashboards

The diagram counts only records that are here. What is still to download is given in parts (a
station and a year, a month of a grid), per source, and not in records: parts differ in size by orders
of magnitude (a year of half-hourly values, a block of monthly ones), so scaling the records by the
parts gave 8 billion for one source and a diagram of little else.
"""

from __future__ import annotations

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
) -> dict[str, Any]:
    per: dict[str, dict[str, Any]] = {}
    for r in source_rows:
        per[r["source"]] = {
            "source": r["source"], "domain": r["domain"], "series": 0, "db": 0, "lake": 0, "events": 0,
            "parts_done": None, "parts_planned": None, "step": "live",
        }  # fmt: skip
    for name, plan in plans(downloads, per).items():
        per[name]["parts_done"], per[name]["parts_planned"] = plan
        per[name]["step"] = step(plan)
    # (domain, step, store, kind, access) -> records
    cells: dict[tuple[str, str, str, str, str], int] = defaultdict(int)
    for r in series_rows:
        s = per.get(r["source"])
        if s is None:
            continue
        store = "lake" if r["backend"] == "lake" else "db"
        s["series"] += int(r["series"])
        s[store] += int(r["records"])
        cells[(s["domain"], s["step"], store, str(r["kind"] or "other"), r["access_class"])] += int(r["records"])
    for r in event_rows:
        s = per.get(r["source"])
        if s is None:
            continue
        s["events"] += int(r["records"])
        cells[(s["domain"], s["step"], "event", "event", r["access_class"])] += int(r["records"])
    total = sum(cells.values())
    by_domain: dict[str, int] = defaultdict(int)
    for (domain, *_), n in cells.items():
        by_domain[domain] += n
    shown = {d for d, _ in sorted(by_domain.items(), key=lambda x: -x[1])[:DOMAINS_SHOWN] if d != "other"}
    by_kind: dict[str, int] = defaultdict(int)
    for (_, _, _, kind, _), n in cells.items():
        by_kind[kind] += n
    small = {k for k, n in by_kind.items() if total and n < SMALL_KIND * total and k != "event"}

    links: dict[tuple[str, str], int] = defaultdict(int)
    for (domain, state, store, kind, access), n in cells.items():
        d = f"domain:{domain if domain in shown else 'other'}"
        k = f"kind:{'other' if kind in small else kind}"
        links[(d, f"step:{state}")] += n
        links[(f"step:{state}", f"store:{store}")] += n
        links[(f"store:{store}", k)] += n
        links[(k, f"access:{access}")] += n
    links = {k: v for k, v in links.items() if v > 0}

    order = ["domain", "step", "store", "kind", "access"]
    value: dict[str, int] = defaultdict(int)
    for (a, b), n in links.items():
        value[b] += n
        if a.startswith("domain:"):
            value[a] += n
    nodes = [
        {"id": i, "column": order.index(i.split(":")[0]), "records": n}
        for i, n in sorted(value.items(), key=lambda x: (order.index(x[0].split(":")[0]), -x[1]))
    ]
    agg = dict(aggregates or {})
    return {
        "nodes": nodes,
        "links": [{"source": a, "target": b, "records": n} for (a, b), n in sorted(links.items(), key=lambda x: -x[1])],
        "sources": sorted(per.values(), key=lambda s: (-(s["db"] + s["lake"] + s["events"]), s["source"])),
        "facts": {
            "sources": len(per),
            "sources_with_records": sum(1 for s in per.values() if s["db"] + s["lake"] + s["events"] > 0),
            "series": sum(s["series"] for s in per.values()),
            "collected": total,
            "parts_done": sum(s["parts_done"] or 0 for s in per.values()),
            "parts_planned": sum(s["parts_planned"] or 0 for s in per.values()),
            "downloading": sorted(n for n, s in per.items() if s["step"] == "downloading"),
            "db": sum(s["db"] for s in per.values()),
            "lake": sum(s["lake"] for s in per.values()),
            "events": sum(s["events"] for s in per.values()),
            "hourly": agg.get("obs_1h"),
            "daily": agg.get("obs_1d"),
        },
    }


__all__ = ["build", "plans", "step"]
