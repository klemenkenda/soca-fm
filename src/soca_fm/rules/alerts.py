"""Alerts in the table: what ``evaluate.step`` decided, written once.

One transaction per rule and subject. Inside it a lock on that pair makes two evaluators take
turns; the second then reads what the first wrote and finds nothing left to do. The partial unique
index ``alert_one_open`` stays as the guard behind it.

An alert that opens or ends leaves a job in the queue ``notify`` (kind ``alert_opened``,
``alert_escalated``, ``alert_closed``; the worker of part C turns it into messages). ``opened`` is
said only of an alert that is still open after the pass, ``closed`` only of one that was open before
it: what began and ended while nobody looked is history, not news.

Rules of one family are steps of a ladder (first, second, third high-water level). Every step has
its own alert with its own beginning and end (D-048); the news is about the top one. An alert
opens as ``escalated`` when a lower step is open on the subject, and silently when a higher one
is; an alert that ends below an open higher one ends silently too.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from typing import Any

import pandas as pd
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from soca_fm.store import jobs

from .evaluate import Episode, Samples, step
from .table import Rule

Conn = psycopg.Connection[Any]


@dataclasses.dataclass(frozen=True)
class Subject:
    """What an alert is about."""

    subject: str  # 'series:1234', 'source:nap'
    title: str
    text: str = ""
    series_id: int | None = None
    entity_id: int | None = None


@dataclasses.dataclass
class Done:
    """What one call changed."""

    opened: list[int] = dataclasses.field(default_factory=list)  # alert ids, open after the call
    closed: list[int] = dataclasses.field(default_factory=list)  # were open before it
    past: int = 0  # began and ended inside the samples
    updated: int = 0


_LOCK = "SELECT pg_advisory_xact_lock(%s, hashtext(%s))"
_OPEN_ONE = """
SELECT alert_id, opened_at, last_ts, last_value, peak_value, peak_ts, evidence
  FROM alert WHERE rule_id = %s AND subject = %s AND state <> 'closed' FOR UPDATE
"""
_OPEN_OF_RULES = """
SELECT rule_id, subject, alert_id, series_id, opened_at, last_ts, last_value, peak_value, peak_ts, evidence
  FROM alert WHERE rule_id = ANY(%s) AND state <> 'closed'
"""
_LAST_END_SERIES = "SELECT max(closed_at) FROM alert WHERE series_id = %s AND rule_id = %s AND state = 'closed'"
_LAST_END = "SELECT max(closed_at) FROM alert WHERE rule_id = %s AND subject = %s AND state = 'closed'"
_OPEN_ON_SUBJECT = "SELECT alert_id, rule_id FROM alert WHERE subject = %s AND state <> 'closed'"
_INSERT = """
INSERT INTO alert (rule_id, class, level, series_id, entity_id, subject, state, opened_at, closed_at,
                   peak_value, peak_ts, last_value, last_ts, evidence, title, text)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (rule_id, subject) WHERE state <> 'closed' DO NOTHING
RETURNING alert_id
"""
_UPDATE = """
UPDATE alert SET last_ts = %s, last_value = %s, peak_value = %s, peak_ts = %s, evidence = %s,
                 closed_at = %s, state = CASE WHEN %s THEN 'closed' ELSE state END
 WHERE alert_id = %s
"""
_KEPT = ("below_since", "stale_since", "closed_reason")  # the keys of the evidence this module owns


def _ts(v: Any) -> pd.Timestamp | None:
    return None if v is None else pd.Timestamp(v).tz_convert("UTC")


def _py(t: pd.Timestamp | None) -> dt.datetime | None:
    """For the database, which keeps microseconds (a span such as ``GIVE_UP * max_age`` can bring nanoseconds)."""
    return None if t is None else t.floor("us").to_pydatetime()


def episode(row: dict[str, Any]) -> Episode:
    """An open alert of the table as ``step`` wants it."""
    ev = row["evidence"] or {}
    opened = _ts(row["opened_at"])
    assert opened is not None
    return Episode(
        opened_at=opened,
        last_ts=_ts(row["last_ts"]) or opened,
        last_value=row["last_value"],
        peak_value=row["peak_value"],
        peak_ts=_ts(row["peak_ts"]),
        below_since=_ts(ev.get("below_since")),
        stale_since=_ts(ev.get("stale_since")),
        alert_id=row["alert_id"],
    )


def _evidence(old: dict[str, Any], e: Episode) -> dict[str, Any]:
    ev = {k: v for k, v in old.items() if k not in _KEPT}
    if e.below_since is not None:
        ev["below_since"] = e.below_since.isoformat()
    if e.stale_since is not None:
        ev["stale_since"] = e.stale_since.isoformat()
    if e.reason:
        ev["closed_reason"] = e.reason
    return ev


def open_alerts(conn: Conn, rules: list[Rule]) -> dict[tuple[int, str], dict[str, Any]]:
    """{(rule id, subject): row} of the open alerts of these rules."""
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(_OPEN_OF_RULES, [[r.rule_id for r in rules]]).fetchall()
    return {(r["rule_id"], r["subject"]): r for r in rows}


def worth_a_look(open_row: dict[str, Any] | None, s: Samples, now: pd.Timestamp) -> bool:
    """Without a lock: whether these samples could change anything. ``apply`` decides for good."""
    if open_row is None:
        return any(s.fire)
    before = episode(open_row)
    after = step(before, None, s, now)
    return len(after) != 1 or after[0] != before


def apply(
    conn: Conn,
    rule: Rule,
    who: Subject,
    s: Samples,
    now: pd.Timestamp,
    family: dict[int, Rule] | None = None,
    notify: bool = True,
) -> Done:
    """Bring the alerts of ``rule`` on ``who`` up to these samples. ``family``: the rules of the
    same family by id, to tell an escalation from a beginning."""
    assert rule.rule_id is not None
    done = Done()
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        cur.execute(_LOCK, [rule.rule_id, who.subject])
        row = cur.execute(_OPEN_ONE, [rule.rule_id, who.subject]).fetchone()
        after = None
        if row is None:
            if who.series_id is not None:
                last = cur.execute(_LAST_END_SERIES, [who.series_id, rule.rule_id]).fetchone()
            else:
                last = cur.execute(_LAST_END, [rule.rule_id, who.subject]).fetchone()
            after = _ts(last["max"]) if last else None
        before = episode(row) if row else None
        for e in step(before, after, s, now):
            if e.alert_id is not None:
                assert row is not None and before is not None
                if e == before:
                    continue
                ended = e.closed_at is not None
                cur.execute(
                    _UPDATE,
                    [_py(e.last_ts), e.last_value, e.peak_value, _py(e.peak_ts), Jsonb(_evidence(row["evidence"] or {}, e)),
                     _py(e.closed_at), ended, e.alert_id],
                )  # fmt: skip
                done.updated += 1
                if ended:
                    done.closed.append(e.alert_id)
                    _event(cur, rule, e.alert_id)
                    lower, higher = _steps(cur, rule, who, family)
                    if higher is None:
                        _tell(cur, rule, e.alert_id, "closed", e.closed_at, notify, still=lower)
                continue
            ended = e.closed_at is not None
            evidence = _evidence({"rule": rule.code, **e.evidence}, e)
            lower, higher = (None, None) if ended else _steps(cur, rule, who, family)
            if lower is not None:
                evidence["escalated_from"] = lower
            new = cur.execute(
                _INSERT,
                [rule.rule_id, rule.cls, rule.level, who.series_id, who.entity_id, who.subject,
                 "closed" if ended else "open", _py(e.opened_at), _py(e.closed_at), e.peak_value, _py(e.peak_ts),
                 e.last_value, _py(e.last_ts), Jsonb(evidence), who.title, who.text or None],
            ).fetchone()  # fmt: skip
            if new is None:  # cannot be, under the lock: somebody opened it without one
                continue
            _event(cur, rule, new["alert_id"])
            if ended:
                done.past += 1
            else:
                done.opened.append(new["alert_id"])
                if higher is None:
                    what = "escalated" if lower is not None else "opened"
                    _tell(cur, rule, new["alert_id"], what, e.opened_at, notify)
    return done


# A hazard alert is also an event (plan 10's type ``threshold_exceedance``), so that past exceedances
# are found among the events of a place and a time: written when the alert opens, its end when it
# closes. The event keeps the access class of its series; one that is not public is restricted to
# the engine's source, so only who sees everything sees it (a grant on the series' source does not
# reach it). Nothing is written while the event type or the engine's source is missing.
EVENT_SOURCE = "soca_rules"
_EVENT = """
INSERT INTO event (type, source_id, ext_id, t_start, t_end, geom, entity_id, severity, magnitude, access_class, attrs)
SELECT 'threshold_exceedance', so.source_id, 'alert:' || a.alert_id, a.opened_at, a.closed_at, e.geom, a.entity_id,
       CASE a.level WHEN 'info' THEN 1 WHEN 'warning' THEN 2 ELSE 3 END, a.peak_value,
       coalesce(s.access_class, 'public'),
       jsonb_strip_nulls(jsonb_build_object('alert_id', a.alert_id, 'rule', r.code, 'series_id', a.series_id,
           'title', a.title, 'threshold', a.evidence->'threshold', 'unit', s.unit, 'quantity', q.code))
  FROM alert a JOIN rule r USING (rule_id) JOIN source so ON so.name = %(source)s
  LEFT JOIN series s ON s.series_id = a.series_id LEFT JOIN quantity q ON q.quantity_id = s.quantity_id
  LEFT JOIN entity e ON e.entity_id = a.entity_id
 WHERE a.alert_id = %(id)s AND a.class = 'hazard' AND r.kind <> 'forecast_exceedance'  -- that did not happen (yet)
   AND EXISTS (SELECT FROM event_type WHERE code = 'threshold_exceedance')
ON CONFLICT (source_id, ext_id) DO UPDATE SET
  t_end = EXCLUDED.t_end, severity = EXCLUDED.severity, magnitude = EXCLUDED.magnitude, attrs = EXCLUDED.attrs,
  last_seen = now()
"""


def _event(cur: psycopg.Cursor[Any], rule: Rule, alert_id: int) -> None:
    if rule.cls == "hazard":
        cur.execute(_EVENT, {"id": alert_id, "source": EVENT_SOURCE})


def _steps(
    cur: psycopg.Cursor[Any], rule: Rule, who: Subject, family: dict[int, Rule] | None
) -> tuple[int | None, int | None]:
    """The open alerts of the nearest lower and of the nearest higher step of the family on this subject."""
    if not family:
        return None, None
    others = [
        (family[r["rule_id"]].rank, r["alert_id"])
        for r in cur.execute(_OPEN_ON_SUBJECT, [who.subject]).fetchall()
        if r["rule_id"] in family and r["rule_id"] != rule.rule_id
    ]
    lower = [o for o in others if o[0] < rule.rank]
    higher = [o for o in others if o[0] > rule.rank]
    return (max(lower)[1] if lower else None), (min(higher)[1] if higher else None)


def _tell(
    cur: psycopg.Cursor[Any],
    rule: Rule,
    alert_id: int,
    what: str,
    at: pd.Timestamp | None,
    notify: bool,
    still: int | None = None,
) -> None:
    if not notify or rule.level == "info":
        return
    payload = {"alert_id": alert_id, "what": what, "at": at.isoformat() if at is not None else None}
    if still is not None:
        payload["still_open"] = still  # the step below, which goes on
    jobs.enqueue("notify", f"alert_{what}", payload, dedupe_key=f"alert:{alert_id}:{what}", conn=cur.connection)


def close(conn: Conn, alert_id: int, at: pd.Timestamp, reason: str, notify: bool = True) -> bool:
    """End an open alert for a reason that is not in its own values. False: it was not open."""
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            "SELECT a.opened_at, a.evidence, r.level FROM alert a JOIN rule r USING (rule_id) "
            "WHERE a.alert_id = %s AND a.state <> 'closed' FOR UPDATE OF a",
            [alert_id],
        ).fetchone()
        if row is None:
            return False
        at = max(at, _ts(row["opened_at"]) or at)
        evidence = {k: v for k, v in (row["evidence"] or {}).items() if k not in _KEPT} | {"closed_reason": reason}
        cur.execute(
            "UPDATE alert SET state = 'closed', closed_at = %s, evidence = %s WHERE alert_id = %s",
            [_py(at), Jsonb(evidence), alert_id],
        )
        cur.execute(_EVENT, {"id": alert_id, "source": EVENT_SOURCE})
        if notify and row["level"] != "info":
            payload = {"alert_id": alert_id, "what": "closed", "at": at.isoformat()}
            jobs.enqueue("notify", "alert_closed", payload, dedupe_key=f"alert:{alert_id}:closed", conn=conn)
    return True


def note(conn: Conn, alert_id: int, extra: dict[str, Any]) -> None:
    """Add to the evidence of an alert."""
    conn.execute("UPDATE alert SET evidence = evidence || %s WHERE alert_id = %s AND NOT evidence @> %s",
                 [Jsonb(extra), alert_id, Jsonb(extra)])  # fmt: skip


def renew(conn: Conn, alert_id: int, who: Subject, extra: dict[str, Any]) -> None:
    """New words and evidence for an open alert whose matter changes while it is open (a forecast)."""
    conn.execute(
        "UPDATE alert SET title = %s, text = %s, evidence = evidence || %s "
        "WHERE alert_id = %s AND state <> 'closed' AND (title <> %s OR NOT evidence @> %s)",
        [who.title, who.text or None, Jsonb(extra), alert_id, who.title, Jsonb(extra)],
    )
