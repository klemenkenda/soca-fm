"""Past cases (D-203): every problem, failed run and alert that was, with how long it lasted; and our lessons.

``refresh`` takes new ones by itself, before every assessment and every few minutes. That a problem ended is known; why
it ended nobody wrote down, so ``ended`` is "unknown" unless a lesson says it. Words of operators stay in ``assessment``
and are read from there, so they count from the next assessment on, and go when they are deleted.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable
from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.jobs import common as C
from soca_fm.jobs import report

from . import bundle, lessons

Conn = psycopg.Connection[Any]
PASSES_H = 6
SHOWN, LESSONS, ALERTS = 6, 3, 2  # cases that go along with a question; of them lessons, and alerts, all much alike

_PUT = """
INSERT INTO problem_case (origin, ref, machine, key, kind, job, source, level, opened_at, closed_at, title, error, error_first,
  ended, really)
VALUES (%(origin)s, %(ref)s, %(machine)s, %(key)s, %(kind)s, %(job)s, %(source)s, %(level)s, to_timestamp(%(opened)s),
        to_timestamp(%(closed)s), %(title)s, %(error)s, %(error_first)s, %(ended)s, %(really)s)
ON CONFLICT (origin, ref) DO UPDATE SET closed_at = coalesce(excluded.closed_at, problem_case.closed_at),
  title = excluded.title, kind = excluded.kind, job = excluded.job, source = excluded.source, ended = excluded.ended, error = coalesce(excluded.error, problem_case.error), really = excluded.really,
  error_first = coalesce(problem_case.error_first, excluded.error_first)
"""
_ROW = dict.fromkeys(("machine", "key", "job", "source", "level", "closed", "error", "error_first", "really"))

# alerts of the rules: the code of the rule and the source, no station, no value, no text
_ALERTS = """
INSERT INTO problem_case (origin, ref, kind, source, level, opened_at, closed_at, title)
SELECT 'alert', a.alert_id::text, r.code, src.name, a.level, a.opened_at, a.closed_at, 'Alert of the rule ' || r.code
FROM alert a JOIN rule r USING (rule_id) LEFT JOIN series s USING (series_id)
LEFT JOIN source src ON src.source_id = s.source_id OR (s.series_id IS NULL AND a.subject = 'source:' || src.name)
WHERE a.class <> 'hazard' AND a.opened_at > now() - interval '2 years' AND NOT coalesce(src.name = ANY (%s), false)
ON CONFLICT (origin, ref) DO UPDATE SET closed_at = excluded.closed_at
WHERE problem_case.closed_at IS DISTINCT FROM excluded.closed_at
"""


def _text(p: dict[str, Any], source: str | None, names: Iterable[str]) -> str | None:
    """The error in the text of a problem, as it may leave."""
    text = str(p.get("text") or "")
    if "Last error: " not in text:
        return None
    what = bundle.error(text.split("Last error: ", 1)[1], source, names)[0]
    return what.get("error_text") or what.get("error_kind") or None


def _of_problem(
    p: dict[str, Any], role: str, names: Iterable[str], began: dict[tuple[str, int], dict[str, Any]] | None = None
) -> dict[str, Any] | None:
    """``began``: the problems as they were written down when they opened."""
    key, job, since = str(p.get("key") or ""), p.get("job"), p.get("since")
    kind = key.split(":", 1)[0]
    source = bundle.source_of(key, job)
    if kind not in bundle.KINDS or not since or bundle.hidden(source):
        return None
    first = (began or {}).get((key, round(since)))
    return {
        **_ROW,
        "origin": "scheduler",
        "ref": f"{role}|{key}|{since:.0f}",
        "machine": role,
        "key": key,
        "kind": kind,
        "job": job,
        "source": source,
        "level": p.get("level"),
        "opened": since,
        "closed": p.get("until"),
        "title": bundle.KINDS[kind].capitalize() + (f": {job}" if job else ""),
        "error": _text(p, source, names),
        "error_first": _text(first, source, names) if first else None,
        "ended": "unknown",
    }


def _failed_runs(runs: dict[str, list[list[Any]]], role: str) -> list[dict[str, Any]]:
    """Runs of a job that failed one after another are one case, until the next good run."""
    out = []
    for job, done in runs.items():
        source, bad = bundle.source_of("", job), None
        if bundle.hidden(source):
            continue
        for _start, end, code, errors, writes, *_ in done:
            good = code == 0 and not (errors and not writes)
            if not good and bad is None:
                bad = end
            elif good and bad is not None:
                out.append({**_ROW, "origin": "run", "ref": f"{role}|{job}|{bad:.0f}", "machine": role, "kind": "run",
                            "job": job, "source": source, "opened": bad, "closed": max(end, bad), "ended": "unknown",
                            "title": f"Failed runs of the job {job}"})  # fmt: skip
                bad = None
    return out


def refresh(conn: Conn, names: Iterable[str] = ()) -> int:
    """Take over what is new. Returns the number of cases in the store."""
    names = list(names)
    machines = report.machines()
    rows: list[dict[str, Any] | None] = []
    record = report._tail_json(C.JOBS / "alerts.jsonl", 5000)
    began = {(str(p.get("key")), round(p["since"])): p for p in record if p.get("what") == "open" and p.get("since")}
    for m in machines:
        role = str(m.get("role") or "sentinel")
        rows += [
            _of_problem({**p, "until": None}, role, names, began if m["here"] else None)
            for p in m["alerts"]
            if p.get("key") != "supervisor"
        ]
        if not m["here"]:
            rows += _failed_runs(m["runs"], role)
            rows += [_of_problem(p, role, names) for p in m.get("solved") or [] if p.get("key")]
    role = str(machines[0].get("role") or "sentinel")
    for p in record:
        if p.get("what") == "closed":
            rows.append(_of_problem(p, role, names, began))
    history: dict[str, list[list[Any]]] = {}
    for r in report._tail_json(C.HISTORY, 20000):
        history.setdefault(r["job"], []).append([r["started"], r["finished"], r["exit"], r["errors"], r["writes"]])
    rows += _failed_runs(history, role)
    for n in lessons.lessons():
        if not bundle.hidden(n.source):
            day = dt.datetime.combine(n.day, dt.time(), dt.UTC).timestamp()
            title = n.title + (f" ({n.written_in})" if n.written_in else "")
            rows.append({**_ROW, "origin": "lesson", "ref": n.id, "kind": n.kind, "job": n.job, "source": n.source, "opened": day,
                         "title": title, "error": n.signs or None, "ended": n.ended, "really": n.really})  # fmt: skip
    secret = [f"%{n}%" for n in bundle.secret_names()]
    good = [r for r in rows if r]
    with conn.transaction():
        # an open problem that is neither open nor closed in the record: nobody knows how it went
        conn.execute("DELETE FROM problem_case WHERE origin = 'scheduler' AND closed_at IS NULL AND NOT ref = ANY (%s)",
                     [[r["ref"] for r in good]])  # fmt: skip
        conn.execute(
            "DELETE FROM problem_case WHERE origin = 'lesson' AND NOT ref = ANY (%s)",
            [[n.id for n in lessons.lessons()]],
        )
        conn.cursor().executemany(_PUT, good)
        conn.execute(_ALERTS, [list(bundle.secret_names())])
        if secret:  # a source that became one for admins only takes its old cases along
            conn.execute(
                "DELETE FROM problem_case WHERE concat_ws(' ', key, kind, job, source, title, error, error_first, really) "
                "ILIKE ANY (%s)",
                [secret],
            )
            # and its assessments their words; what they cost stays, for the limits
            conn.execute(
                "UPDATE assessment SET state = 'failed', error = 'withheld', key = NULL, facts = '[]', covers = '[]', "
                "sent = NULL, answer = NULL, cases = '[]', past = NULL, verdict = NULL, really = NULL, fingerprint = '' "
                "WHERE concat_ws(' ', key, fingerprint, facts, covers, sent, answer, cases, past, really) ILIKE ANY (%s)",
                [secret],
            )
    found = conn.execute("SELECT count(*) FROM problem_case").fetchone()
    return int(found[0]) if found else 0


# ------------------------------------------------------------------ similar ones, as they were known at a time
# A lesson counts from the day after it was learnt; ``live``: at once, whenever the problem began. The same source tells more
# than the same kind; but a lesson or an alert that shares only the source is about something else. At most three lessons are taken, so that they do not crowd out what really happened.
_SIMILAR = """
SELECT * FROM (SELECT *, row_number() OVER (PARTITION BY origin ORDER BY score DESC, opened_at DESC, case_id DESC) AS nth FROM (
SELECT c.case_id, c.origin, c.machine, c.kind, c.job, c.source, c.title, c.error, c.really,
       CASE WHEN c.origin = 'lesson' OR c.closed_at < %(at)s THEN c.ended ELSE 'not_yet' END AS ended, c.opened_at,
       CASE WHEN c.closed_at < %(at)s THEN extract(epoch FROM c.closed_at - c.opened_at)::float8 END AS lasted_s,
       a.assessment_id, a.verdict, a.really AS note, a.answer #>> '{cause,en}' AS thought,
       (c.kind = %(kind)s)::int * 4 + coalesce(c.job = %(job)s, false)::int * 3 + coalesce(c.source = %(source)s, false)::int * 5
         + (c.origin = 'lesson')::int + (a.verdict IS NOT NULL)::int * 3
         + CASE WHEN %(words)s = '' THEN 0 ELSE 4 * ts_rank(c.words, to_tsquery('simple', %(words)s), 1) END AS score
FROM problem_case c
LEFT JOIN LATERAL (
  SELECT * FROM assessment x
  WHERE CASE WHEN c.origin = 'alert' THEN x.alert_ids @> ARRAY[c.ref::bigint]
             ELSE x.about = 'problem' AND x.machine = c.machine AND x.key = c.key
                  AND abs(extract(epoch FROM x.since - c.opened_at)) < 2 END
    AND x.verdict IS NOT NULL AND x.judged_at < %(at)s
  ORDER BY x.judged_at DESC LIMIT 1) a ON c.origin IN ('scheduler', 'alert')
WHERE CASE WHEN c.origin = 'lesson' THEN %(live)s OR c.opened_at + interval '1 day' <= %(at)s
           ELSE c.opened_at < %(at)s AND c.opened_at < %(since)s - interval '2 seconds' END
  AND (c.kind = %(kind)s OR (c.origin IN ('scheduler', 'run') AND (c.job = %(job)s OR c.source = %(source)s))
       OR (%(words)s <> '' AND c.words @@ to_tsquery('simple', %(words)s)))
) scored) counted
WHERE nth <= CASE origin WHEN 'lesson' THEN %(lessons)s WHEN 'alert' THEN %(alerts)s ELSE %(limit)s END
ORDER BY score DESC, opened_at DESC, case_id DESC
LIMIT %(limit)s
"""
# the same kind of problem of the same job, or of any job when it had none: how often it was over within the hours
_COUNTS = """
SELECT (CASE WHEN %(alert)s THEN source ELSE job END IS NOT DISTINCT FROM %(job)s) AS same, count(*),
       count(*) FILTER (WHERE closed_at < %(at)s AND closed_at <= opened_at + %(h)s),
       percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM closed_at - opened_at)) FILTER (WHERE closed_at < %(at)s)
FROM problem_case
WHERE CASE WHEN %(alert)s THEN origin = 'alert' ELSE origin IN ('scheduler', 'run') END AND kind = %(kind)s AND opened_at < %(since)s - interval '2 seconds'
  AND (closed_at < %(at)s OR opened_at < %(at)s - %(h)s)
GROUP BY 1
"""


# words that stand in nearly every error and so make nothing alike
_USUAL = set(["failed", "error", "errors", "runtimeerror", "valueerror", "exception", "nothing", "written", "chunk", "chunks", "first", "other", "with", "from", "that", "this", "none", "after", "while", "when", "could", "cannot", "have", "been", "without", "request", "response", "account", "address", "path", "machine"])  # fmt: skip


def _words(text: str) -> str:
    found = [w for w in re.findall(r"[a-z]{4,}|\b[45]\d\d\b", text.lower()) if w not in _USUAL]
    return " | ".join(list(dict.fromkeys(found))[:20])


def similar(
    conn: Conn, facts: dict[str, Any], since: dt.datetime, at: dt.datetime, limit: int = SHOWN, live: bool = False
) -> list[dict[str, Any]]:
    """The most similar cases that began before ``since``, with what was known of them at the time ``at``."""
    text = f"{facts.get('error_kind', '')} {facts.get('error_text', '')}"
    args = {"kind": facts["kind"], "job": facts.get("job"), "source": facts.get("source"), "words": _words(text),
            "since": since, "at": at, "limit": limit, "live": live, "lessons": LESSONS, "alerts": ALERTS}  # fmt: skip
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(_SIMILAR, args).fetchall()


def counts(
    conn: Conn, kind: str, job: str | None, since: dt.datetime, at: dt.datetime, alert: bool = False
) -> dict[str, Any] | None:
    """How such problems went before; None: there was none. ``alert``: alerts of a rule, and ``job`` is their source."""
    args = {"kind": kind, "job": job, "since": since, "at": at, "h": dt.timedelta(hours=PASSES_H), "alert": alert}
    rows = {bool(r[0]): r[1:] for r in conn.execute(_COUNTS, args).fetchall()}
    if not rows:
        return None
    same = True in rows
    what = "source" if alert else "job"
    n, passed, median = rows[same]
    return {"of": f"same_kind_and_{what}" if same else f"same_kind_other_{what}s", "n": n, "over_within_6h": passed,
            "median_min": None if median is None else round(median / 60)}  # fmt: skip


def simple_rule(past: dict[str, Any]) -> bool:
    """What was most often so before: over within 6 hours?"""
    return bool(past["over_within_6h"] * 2 >= past["n"])


def for_model(c: dict[str, Any], names: Iterable[str] = ()) -> dict[str, Any]:
    """A case as it leaves."""
    out = {
        "id": c["case_id"],
        "day": f"{c['opened_at']:%Y-%m-%d}",
        "what": c["title"],
        "machine": bundle.MACHINES.get(c["machine"] or ""),
        "source": c["source"],
        "error": c["error"],
        "lasted_min": None if c["lasted_s"] is None else round(c["lasted_s"] / 60),
        "ended": c["ended"],
        "really": bundle.note(c["note"], c["source"], names) if c["note"] else c["really"],
    }
    if c["verdict"] == "wrong":
        out["operator_said_wrong"] = bundle.note(c["thought"] or "the cause was not known", c["source"], names)
    return {k: v for k, v in out.items() if v is not None}
