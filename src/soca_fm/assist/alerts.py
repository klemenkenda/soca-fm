"""What may be said of alerts of the rules (D-203): the rule, the source, the level, times and counts.

No name of a station, no measured value and no text of an alert, also of public sources: the owner's consent does not
hold them. Hazards are not assessed at all, as without a place and a value there is nothing to say of them.
"""

from __future__ import annotations

import json
from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.store.queries import alerts as queries
from soca_fm.store.queries.access import Access

from . import bundle

Conn = psycopg.Connection[Any]
CLASSES = ("system", "data", "values")
GROUPS_MAX = 20
MEANS = {
    "stale": "no new values for longer than usual",
    "flatline": "the same value for too long",
    "range": "values that are not possible",
    "spike": "single values far from those around them",
    "jump": "a level that changed at once",
    "gap": "many values are missing",
    "neighbour": "values far from those of the stations near by",
    "scheduler": "a problem of the scheduler",
}

_ROWS = """
SELECT a.alert_id, a.class, a.level, a.state, a.opened_at, a.subject, a.entity_id, r.code, r.kind,
       coalesce(src.name, CASE WHEN a.subject LIKE 'source:%%' THEN substr(a.subject, 8) END) AS source
FROM alert a JOIN rule r USING (rule_id) LEFT JOIN series s USING (series_id) LEFT JOIN source src USING (source_id)
WHERE a.alert_id = ANY (%s)
"""
_AROUND = """
SELECT r.code, count(*) FROM alert a JOIN rule r USING (rule_id) LEFT JOIN series s USING (series_id)
LEFT JOIN source src USING (source_id)
WHERE a.state <> 'closed' AND a.class = ANY (%(classes)s) AND NOT a.alert_id = ANY (%(ids)s)
  AND (src.name = %(source)s OR a.subject = 'source:' || %(source)s)
GROUP BY 1 ORDER BY 2 DESC LIMIT 6
"""
# the series of a source that had a value within a week, those that had one within 6 hours, and the usual step of values:
# without it a source that reports once a day would look silent
_LIVE = """
SELECT count(*), count(*) FILTER (WHERE l.ts > now() - interval '6 hours'),
       (extract(epoch FROM percentile_disc(0.5) WITHIN GROUP (ORDER BY s.period)) / 60)::int
FROM series s JOIN source src USING (source_id) JOIN series_latest l USING (series_id)
WHERE src.name = %s AND l.ts > now() - interval '7 days'
"""


def rows(conn: Conn, ids: list[int]) -> dict[int, dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        return {r["alert_id"]: r for r in cur.execute(_ROWS, [ids]).fetchall()}


def labels(conn: Conn) -> dict[str, tuple[str, str]]:
    """What people call each rule: {code: (English, Slovenian)}."""
    found = conn.execute("SELECT code, label_en, label_sl FROM rule").fetchall()
    return {code: (en or sl or code, sl or en or code) for code, en, sl in found}


def visible(conn: Conn, access: Access, ids: list[int]) -> bool:
    return queries.seen(conn, access, ids) == set(ids)


def fingerprint(ids: list[int], known: dict[int, dict[str, Any]], now: Any) -> str:
    """The same while nothing has changed that an assessment rests on; empty: none of them is open any more."""
    open_ = [known[i] for i in ids if i in known and known[i]["state"] != "closed"]
    if not open_:
        return ""
    age_h = (now.at - min(r["opened_at"] for r in open_).timestamp()) / 3600
    sources = {r["source"] for r in open_ if r["source"]}
    around = sorted(
        f"{m}:{p['key']}" for m, _, p in now.open if bundle.source_of(str(p["key"]), p.get("job")) in sources
    )
    parts = [
        ids,
        sorted({r["level"] for r in open_}),
        4 * len(open_) // len(ids),  # in quarters: one of hundreds that ends changes nothing
        sum(age_h >= s for s in bundle.AGE_STEPS_H),
        around,
    ]
    return json.dumps(parts, separators=(",", ":"))


def _jobs(source: str, now: Any, names: list[str]) -> list[dict[str, Any]]:
    """How the jobs that fetch this source go."""
    out = []
    for role, m in now.machines:
        for name, job in (m.get("jobs") or {}).items():
            if name.startswith("dl_") or bundle.source_of("", name) != source:
                continue
            said = bundle.error(str(job["last_error"]), source, names)[0] if job.get("last_error") else {}
            out.append(
                {
                    "job": name,
                    "machine": bundle.MACHINES.get(role, "main"),
                    "failed_runs_in_a_row": job.get("fails") or 0,
                    "last_good_run_min_ago": bundle._minutes(now.at, job.get("last_ok") or job.get("last_write")),
                    "open_problems": [
                        str(p["key"]).split(":")[0] for r, _, p in now.open if r == role and p.get("job") == name
                    ],
                    **{k: v for k, v in said.items() if v},
                }
            )
    return out[:4]


def facts(
    conn: Conn, ids: list[int], known: dict[int, dict[str, Any]], now: Any, names: list[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(facts, what they cover) of the open ones, one for each rule, level and source. Field by field."""
    groups: dict[tuple[str, str, str | None, str | None], list[dict[str, Any]]] = {}
    for i in ids:
        r = known.get(i)
        if r is None or r["state"] == "closed" or r["class"] not in CLASSES:
            continue
        key = r["subject"].split(":", 1)[1] if r["kind"] == "scheduler" else None
        source = bundle.source_of(key, None) if key else r["source"]
        if not bundle.hidden(source, r["subject"], r["code"]):
            groups.setdefault((r["code"], r["level"], source, key), []).append(r)
    out, covers, called = [], [], labels(conn)
    for (code, level, source, key), found in sorted(groups.items(), key=lambda g: -len(g[1]))[:GROUPS_MAX]:
        first = min(r["opened_at"] for r in found)
        fact: dict[str, Any] = {
            "alert_of_rule": code,
            "rule_name": dict(zip(("en", "sl"), called.get(code, (code, code)), strict=True)),
            "kind": code,
            "means": MEANS.get(found[0]["kind"], "a rule of ours was met"),
            "class": found[0]["class"],
            "level": level,
            "source": source,
            "n_alerts": len(found),
            "n_places": len({r["entity_id"] for r in found if r["entity_id"]}),
            "open_since": bundle._utc(first.timestamp()),
            "open_min": bundle._minutes(now.at, first.timestamp()),
            "last_one_min_ago": bundle._minutes(now.at, max(r["opened_at"] for r in found).timestamp()),
            "acknowledged": sum(r["state"] == "acknowledged" for r in found),
        }
        if key:
            here = next(((m, p) for _, m, p in now.open if m.get("here") and p["key"] == key), None)
            problem = bundle.facts(here[1], here[0], now.at, names) if here else None
            if here and problem is None:
                continue  # it names what must not leave
            fact |= {"problem": problem[0]} if problem else {}
        elif source:
            live = conn.execute(_LIVE, [source]).fetchone()
            fact |= {
                "series_of_the_source": {
                    "live_this_week": live[0],
                    "with_values_in_6h": live[1],
                    "usual_step_min": live[2],
                }
                if live
                else None,
                "other_open_alerts_of_the_source": dict(
                    conn.execute(_AROUND, {"classes": list(CLASSES), "ids": ids, "source": source}).fetchall()
                ),
                "jobs": _jobs(source, now, names),
            }
        out.append({k: v for k, v in fact.items() if v not in (None, "", {}, [])})
        en, sl = called.get(code, (code, code))
        n = f" ({len(found)})" if len(found) > 1 else ""
        covers.append(
            {"machine": None, "key": code, "since": first.timestamp(),
             "title": f"{en}: {source or key or 'our own system'}{n}",
             "title_sl": f"{sl}: {source or key or 'naš sistem'}{n}"}
        )  # fmt: skip
    return out, covers
