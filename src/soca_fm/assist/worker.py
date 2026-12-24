"""The service ``assist``: answers one request after another, takes over new cases, and tries itself on past ones.

The only place that calls the model. What a request can cost at most is written down before it leaves, so a crash
in the middle can never make the limits forget it.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import time
from typing import Any

import httpx
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from soca_fm.config import get_settings
from soca_fm.ingest import common as ingest

from . import ask, bundle, cases, model, replay, setup
from .model import call

Conn = psycopg.Connection[Any]
Transport = httpx.BaseTransport | None
POLL_S, BEAT_S, SIDE_S = 2.0, 60.0, 600.0
LOCK = 2032_0001  # one call at a time, whoever starts a second worker
NAMES_KEPT = "90 days"  # DATA-PROTECTION.md §2
KEPT, CASES_KEPT = "1 year", "2 years"
log = logging.getLogger("soca_fm.assist")


def _prepare(
    conn: Conn, row: dict[str, Any], names: list[str]
) -> tuple[str, dict[int, dict[str, Any]], dict[str, Any] | None]:
    """(the text, the cases in it by id, how such problems went before)"""
    now = dt.datetime.now(dt.UTC)
    facts, covers = row["facts"], row["covers"]
    alert = row["about"] == "alert"
    alone = len(facts) == 1 and row["about"] != "state"
    shown: dict[int, dict[str, Any]] = {}
    past: list[dict[str, Any]] = []
    for f, c in zip(facts, covers, strict=True):
        since = dt.datetime.fromtimestamp(c["since"], dt.UTC) if c["since"] else now
        for x in cases.similar(conn, f, since, now, cases.SHOWN if alone else 2, live=True):
            shown.setdefault(x["case_id"], x)
        thing = f.get("source" if alert else "job")
        found = cases.counts(conn, f["kind"], thing, since, now, alert)
        if found and found["median_min"] is not None and _longer(now - since, found["median_min"]):
            found["this_one_lasts_longer"] = True
        if found:
            past.append({"kind": f["kind"], "job": thing, **found})
    if alone:
        said = conn.execute(
            "SELECT answer #>> '{cause,en}', verdict, really FROM assessment WHERE verdict IS NOT NULL AND CASE WHEN %s "
            "THEN alert_ids && %s::bigint[] ELSE about = 'problem' AND machine = %s AND key = %s "
            "AND since IS NOT DISTINCT FROM %s END ORDER BY judged_at DESC LIMIT 1",
            [alert, row["alert_ids"], row["machine"], row["key"], row["since"]],
        ).fetchone()
        if said:  # an operator's word on an earlier assessment of this very problem
            facts = [{**facts[0], "earlier_assessment": {
                "cause": bundle.note(said[0] or "not known", facts[0].get("source"), names), "operator_said": said[1],
                "really": bundle.note(said[2], facts[0].get("source"), names) if said[2] else None}}]  # fmt: skip
    first = list(shown.values())[:12]
    _, text = bundle.compose(facts, [cases.for_model(x, names) for x in first], {"past": past}, now.timestamp())
    return text, {x["case_id"]: x for x in first}, (past[0] if alone and past else None)


def _longer(open_for: dt.timedelta, median_min: int) -> bool:
    """Longer than such problems mostly lasted, and by more than a few minutes."""
    return open_for > max(dt.timedelta(minutes=2 * median_min), dt.timedelta(minutes=15))


def _case(c: dict[str, Any], called: dict[str, tuple[str, str]]) -> dict[str, Any]:
    """A case for our own page."""
    en, sl = called.get(c["kind"], (c["title"], None)) if c["origin"] == "alert" else (c["title"], None)
    decision = re.search(r"\((D-\d+)\)$", c["title"])
    return {
        "id": c["case_id"],
        "origin": c["origin"],
        "title": en,
        "title_sl": sl,
        "date": f"{c['opened_at']:%Y-%m-%d}",
        "ended": "unknown" if c["ended"] == "not_yet" else c["ended"],  # lasted_s says that it was open
        "lasted_s": c["lasted_s"],
        "really": c["note"] or c["really"],
        "decision": decision[1] if decision else None,
        "assessment_id": c["assessment_id"],
    }


def _answer(a: model.Answer, job: str | None) -> dict[str, Any]:
    said = {k: model.plain(getattr(a, k)) for k in ("what_en", "what_sl", "cause_en", "cause_sl", "next_en", "next_sl")}
    if not (said["what_en"] and said["what_sl"] and said["next_en"] and said["next_sl"]):
        raise ValueError("empty")
    known = bool(said["cause_en"] and said["cause_sl"]) and a.sure != "unknown"
    return {
        "what": {"sl": said["what_sl"], "en": said["what_en"]},
        "cause": {"sl": said["cause_sl"], "en": said["cause_en"]} if known else None,
        "sure": a.sure if known else "unknown",
        "urgency": a.urgency,
        "passes": a.passes,
        "next": {"sl": said["next_sl"], "en": said["next_en"]},
        "command": bundle.command(a.command, job),
    }


def _fail(conn: Conn, row_id: int, code: str, cost: float | None = 0.0) -> None:
    """``cost`` None: not known, and what was written down before the call stays."""
    conn.execute(
        "UPDATE assessment SET state = 'failed', error = %s, made_at = now(), cost = coalesce(%s, cost) WHERE assessment_id = %s",
        [code, cost, row_id],
    )
    log.warning("assessment %d: %s", row_id, code)


def answer_next(conn: Conn, transport: Transport = None) -> bool:
    """The next request, those of mails first. False: there is none. ``conn`` commits by itself."""
    ask.give_up(conn)
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            "UPDATE assessment SET state = 'thinking' WHERE assessment_id = (SELECT assessment_id FROM assessment "
            "WHERE state = 'queued' ORDER BY for_mail DESC, assessment_id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *"
        ).fetchone()
    if row is None:
        return False
    row_id, limits = row["assessment_id"], setup()
    if limits.why_not:
        _fail(conn, row_id, limits.why_not)
        return True
    try:
        names = ask.account_names(conn)
        cases.refresh(conn, names)
        text, shown, past = _prepare(conn, row, names)
        whole = f"{bundle.RULES}\n\n{text}"
        most = model.highest_cost(whole)
        with ask.purse(conn):
            limit = ask.over(conn, limits, most, "mail" if row["for_mail"] else "click")
            if limit is None:
                conn.execute(
                    "UPDATE assessment SET sent = %s, sent_at = now(), cost = %s, model = %s, past = %s "
                    "WHERE assessment_id = %s",
                    [whole, most, limits.model, Jsonb(past), row_id],
                )
        if limit:
            _fail(conn, row_id, limit)
            return True
    except bundle.NotToBeSent as e:
        log.error("assessment %d: the text holds what must not leave (%s): not sent", row_id, e)
        _fail(conn, row_id, "withheld")
        return True
    except psycopg.OperationalError:
        raise
    except Exception as e:
        log.exception("assessment %d", row_id)
        _fail(conn, row_id, "failed" if not isinstance(e, ValueError) else "withheld")
        return True
    try:
        reply = call(limits, text, transport)
    except model.Failed as e:
        log.warning("assessment %d: %s", row_id, e.reason or e.code)
        _fail(conn, row_id, e.code, e.cost)
        return True
    try:
        answer = _answer(reply.answer, row["facts"][0].get("job") if row["about"] == "problem" else None)
    except ValueError:
        _fail(conn, row_id, "bad_answer", reply.cost)
        return True
    called = ask.alerts.labels(conn)
    used = [
        _case(shown[i], called) for i in dict.fromkeys(reply.answer.cases) if i in shown
    ]  # a case it made up is dropped
    conn.execute(
        "UPDATE assessment SET state = 'done', made_at = now(), model = %s, tokens_in = %s, tokens_out = %s, cost = %s, "
        "answer = %s, cases = %s WHERE assessment_id = %s",
        [reply.model, reply.tokens_in, reply.tokens_out, reply.cost, Jsonb(answer), Jsonb(used), row_id],
    )
    log.info("assessment %d: done, %d + %d tokens, %.4f USD", row_id, reply.tokens_in, reply.tokens_out, reply.cost)
    return True


def purge(conn: Conn) -> None:
    """Who asked and who judged is forgotten first, then the assessments with the words, then the cases."""
    conn.execute(
        f"UPDATE assessment SET asked_by = NULL, judged_by = NULL WHERE asked_at < now() - interval '{NAMES_KEPT}' "
        "AND (asked_by IS NOT NULL OR judged_by IS NOT NULL)"
    )
    conn.execute(f"DELETE FROM assessment WHERE asked_at < now() - interval '{KEPT}'")
    conn.execute(f"DELETE FROM problem_case WHERE origin <> 'lesson' AND opened_at < now() - interval '{CASES_KEPT}'")


def _beat(n: int) -> None:
    for hook in ingest.ON_WRITE:
        hook("assist", "heartbeat", "pass", n)


def run(poll_s: float = POLL_S, passes: int | None = None, transport: Transport = None) -> None:
    """The service. Without a key it only takes over the cases."""
    url = get_settings().database_url
    if not url:
        raise RuntimeError("SOCA_FM_DATABASE_URL is not set (configs/secrets.env): no database to talk to.")
    done, beaten, side = 0, float("-inf"), float("-inf")
    while passes is None or done < passes:
        try:
            with psycopg.connect(url, autocommit=True, connect_timeout=10, application_name="soca_fm.assist") as conn:
                got = conn.execute("SELECT pg_try_advisory_lock(%s)", [LOCK]).fetchone()
                if not got or not got[0]:
                    raise psycopg.OperationalError("another worker of the assistant is running")
                conn.execute(
                    "UPDATE assessment SET state = 'failed', error = 'failed', made_at = now() WHERE state = 'thinking'"
                )
                while passes is None or done < passes:
                    n = 0
                    while answer_next(conn, transport):
                        n += 1
                    if time.monotonic() - side >= SIDE_S:
                        side = time.monotonic()
                        try:
                            cases.refresh(conn, ask.account_names(conn))
                            purge(conn)
                            replay.replay_next(conn, transport)
                        except psycopg.OperationalError:
                            raise
                        except Exception:  # a bad record must not keep the answers away
                            log.exception("cases")
                    done += 1
                    if n or time.monotonic() - beaten >= BEAT_S:
                        _beat(n)
                        beaten = time.monotonic()
                    if passes is None or done < passes:
                        time.sleep(poll_s)
        except psycopg.OperationalError as e:
            if passes is not None:
                raise
            log.warning("database: %s; again in 60 s", e)
            time.sleep(60)
