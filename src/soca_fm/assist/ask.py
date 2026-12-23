"""Asking for an assessment and reading it. A request is a row; the worker does the rest. Nothing here calls anybody."""

from __future__ import annotations

import contextlib
import datetime as dt
import json
from collections.abc import Iterator
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from soca_fm.jobs import report
from soca_fm.store.queries.access import Access

from . import CHAT_SHARE, MAIL_SHARE, REPLAY_SHARE, Setup, alerts, around, bundle, model

Conn = psycopg.Connection[Any]
WAIT = dt.timedelta(minutes=10)  # nobody took the request up: it is given up, and not paid for later
MAIL_WAIT = dt.timedelta(seconds=25)  # the same for a mail: it has gone by then (jobs/assessment.py)
PROBLEMS_MAX = 20
ZONE = ZoneInfo("Europe/Ljubljana")


class Unknown(Exception):
    """There is no such open problem."""


class LeftOut(Exception):
    """Nothing of it may leave the server."""


def role(m: dict[str, Any]) -> str:
    return str(m.get("role") or ("sentinel" if m.get("here") else "atena"))


def _time(t: float | None) -> dt.datetime | None:
    return dt.datetime.fromtimestamp(t, dt.UTC) if t else None


class Now:
    """The open problems at this moment, with what may be said of them and their fingerprints."""

    def __init__(self) -> None:
        self.at = dt.datetime.now(dt.UTC).timestamp()
        self.machines = [(role(m), m) for m in report.machines()]
        self.open = [(r, m, p) for r, m in self.machines for p in m["alerts"]]

    def prints(self) -> dict[tuple[str, str], tuple[dt.datetime | None, str]]:
        return {(r, str(p["key"])): (_time(p.get("since")), bundle.fingerprint(p, m, self.at)) for r, m, p in self.open}

    def state_print(self) -> str:
        parts = sorted([r, str(p["key"]), int(p.get("since") or 0) if p["key"] != "supervisor" else 0,
                        bundle.fingerprint(p, m, self.at)] for r, m, p in self.open)  # fmt: skip
        return json.dumps(parts, separators=(",", ":"))


def account_names(conn: Conn) -> list[str]:
    rows = conn.execute("SELECT login, name, email FROM app_user").fetchall()
    whole = {x for r in rows for x in r if x}
    return sorted(whole | {w for x in whole if "@" not in x for w in x.split() if len(w) > 3})


def request(
    conn: Conn, about: str, machine: str | None, key: str | None, by: int | None, *, for_mail: bool = False
) -> int:
    """The id of the assessment: the one there is if nothing has changed since, else a new request."""
    now = Now()
    picked = [x for x in now.open if about == "state" or (x[0] == machine and x[2]["key"] == key)]
    if not picked:
        raise Unknown
    names = account_names(conn)
    order = sorted(picked, key=lambda x: (x[2].get("level") != "critical", -(x[2].get("since") or 0)))
    facts, covers, took = [], [], bundle.Counter[str]()
    for r, m, p in order:
        found = bundle.facts(p, m, now.at, names)
        if found is not None and len(facts) < PROBLEMS_MAX:
            facts.append(found[0] | around.facts(r, m, p, now.machines, now.open, now.at))
            covers.append({"machine": r, "key": p["key"], "title": p.get("title") or p["key"], "since": p.get("since")})
            took += found[1]
    if not facts:
        raise LeftOut
    if about == "state":
        machine = key = since = None
        print_ = now.state_print()
    else:
        since, print_ = now.prints()[str(machine), str(key)]
        if key == "supervisor":  # its beginning is counted back from now, so it is never twice the same
            since = None
    return _put(conn, [about, machine, key, since, print_], facts, covers, dict(took), for_mail, by, None)


def request_alerts(
    conn: Conn, access: Access | None, alert_ids: list[int], by: int | None, *, for_mail: bool = False
) -> int:
    """The same for alerts: one, or the whole group on a line of the page. One request for all of them. ``access`` None:
    our own program asks."""
    ids = sorted(set(alert_ids))
    if access is not None and not alerts.visible(conn, access, ids):
        raise Unknown
    now, known = Now(), alerts.rows(conn, ids)
    print_ = alerts.fingerprint(ids, known, now)
    if not print_:
        raise Unknown  # all have ended
    facts, covers = alerts.facts(conn, ids, known, now, account_names(conn))
    if not facts:
        raise LeftOut
    return _put(conn, ["alert", None, None, None, print_], facts, covers, {}, for_mail, by, ids)


def _put(
    conn: Conn,
    args: list[Any],
    facts: list[Any],
    covers: list[Any],
    took: dict[str, int],
    for_mail: bool,
    by: int | None,
    alert_ids: list[int] | None,
) -> int:
    """The request in the store, or the one there is. ``args``: about, machine, key, since, fingerprint."""
    with conn.transaction():
        give_up(conn)
        row = conn.execute(
            "INSERT INTO assessment (about, machine, key, since, fingerprint, facts, covers, taken_out, for_mail, asked_by, "
            "alert_ids) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING assessment_id",
            [*args, Jsonb(facts), Jsonb(covers), Jsonb(took), for_mail, by, alert_ids],
        ).fetchone()
        row = (
            row
            or conn.execute(
                "SELECT assessment_id FROM assessment WHERE about = %s AND machine IS NOT DISTINCT FROM %s AND key IS NOT DISTINCT "
                "FROM %s AND since IS NOT DISTINCT FROM %s AND fingerprint = %s AND state <> 'failed' "
                "AND verdict IS DISTINCT FROM 'wrong'",
                args,
            ).fetchone()
        )
        assert row is not None
        if not for_mail:  # somebody clicked on what a mail had asked: now a person waits for it
            conn.execute(
                "UPDATE assessment SET for_mail = false, asked_by = %s, asked_at = now() "
                "WHERE assessment_id = %s AND state = 'queued' AND for_mail",
                [by, row[0]],
            )
    return int(row[0])


def give_up(conn: Conn) -> None:
    """Requests that nobody took up in time. That of a mail does not rest on the program that asked for it."""
    conn.execute(
        "UPDATE assessment SET state = 'failed', error = 'timeout', made_at = now() "
        "WHERE state = 'queued' AND asked_at < now() - CASE WHEN for_mail THEN %s ELSE %s END",
        [MAIL_WAIT, WAIT],
    )


# ------------------------------------------------------------------ money
def begins(at: dt.datetime | None = None) -> tuple[dt.datetime, dt.datetime]:
    """When this day and this month began, here."""
    day = (at or dt.datetime.now(dt.UTC)).astimezone(ZONE).replace(hour=0, minute=0, second=0, microsecond=0)
    return day, day.replace(day=1)


_SPENT = """
WITH spent AS (
  SELECT sent_at AS at, cost, CASE WHEN for_mail THEN 'mail' ELSE 'click' END AS why FROM assessment WHERE sent_at >= %(month)s
  UNION ALL SELECT at, cost, 'replay' FROM assistant_replay WHERE at >= %(month)s
  UNION ALL SELECT at, cost, 'chat' FROM chat_use WHERE at >= %(month)s AND cost > 0)
SELECT coalesce(sum(cost) FILTER (WHERE at >= %(day)s), 0)::float8 AS day, coalesce(sum(cost), 0)::float8 AS month,
       coalesce(sum(cost) FILTER (WHERE at >= %(day)s AND why = %(why)s), 0)::float8 AS day_why,
       coalesce(sum(cost) FILTER (WHERE why = %(why)s), 0)::float8 AS month_why,
       count(*) FILTER (WHERE at >= %(day)s) AS calls_today
FROM spent
"""
SHARES = {"click": 1.0, "mail": MAIL_SHARE, "replay": REPLAY_SHARE, "chat": CHAT_SHARE}
PURSE = 2032_0002


@contextlib.contextmanager
def purse(conn: Conn) -> Iterator[None]:
    """While one looks what is left and writes down what it takes, no other program does."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", [PURSE])
        yield


def spent(conn: Conn, why: str = "click") -> dict[str, Any]:
    day, month = begins()
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(_SPENT, {"day": day, "month": month, "why": why}).fetchone()
    assert row is not None
    return row


def over(conn: Conn, limits: Setup, cost: float, why: str = "click") -> str | None:
    """Which limit a request that may cost this much would pass: limit_month, limit_day, or None."""
    s, share = spent(conn, why), SHARES[why]
    if s["month"] + cost > limits.month_usd or s["month_why"] + cost > limits.month_usd * share:
        return "limit_month"
    if s["day"] + cost > limits.day_usd or s["day_why"] + cost > limits.day_usd * share:
        return "limit_day"
    return None


USUAL = "x" * 9000  # about as long as a request is


def ready(conn: Conn, now: Setup) -> dict[str, Any]:
    """Whether a click would be answered, what was spent, and how often the assistant was right."""
    why = now.why_not or over(conn, now, model.highest_cost(USUAL))
    day, month = begins()
    opens = {
        "limit_day": (day + dt.timedelta(days=1, hours=2)).replace(hour=0),
        "limit_month": (month + dt.timedelta(days=32)).replace(day=1, hour=0),
    }.get(why or "")
    s = spent(conn)
    judged = conn.execute(
        "SELECT count(*), count(*) FILTER (WHERE verdict = 'right') FROM assessment WHERE verdict IS NOT NULL"
    ).fetchone()
    replay = conn.execute(
        "SELECT count(*), count(*) FILTER (WHERE said = CASE WHEN passed THEN 'yes' ELSE 'no' END), "
        "count(*) FILTER (WHERE simple = passed) FROM assistant_replay WHERE model = %s AND said IS NOT NULL",
        [now.model],
    ).fetchone()
    cases = conn.execute("SELECT count(*) FROM problem_case").fetchone()
    assert judged and replay and cases
    return {
        "ready": why is None,
        "why": why,
        "opens_at": opens,
        "cost": {"day": s["day"], "day_limit": now.day_usd, "month": s["month"], "month_limit": now.month_usd,
                 "currency": "USD", "calls_today": s["calls_today"]},
        "judged": {"n": judged[0], "right": judged[1]},
        "replay": {"n": replay[0], "right": replay[1], "simple_rule_right": replay[2], "enough": replay[0] >= ENOUGH}
        if replay[0] else None,
        "cases": cases[0],
    }  # fmt: skip


ENOUGH = 30  # past cases asked about, before a share says anything


# ------------------------------------------------------------------ reading
_ITEM = """
SELECT assessment_id AS id, about, machine, key, alert_ids, since, fingerprint, state, asked_at, made_at, model, answer, error, covers, cases,
       past, verdict, really, judged_at, (SELECT login FROM app_user WHERE user_id = judged_by) AS judged_by
FROM assessment WHERE
"""


def _view(
    row: dict[str, Any], now: Now, prints: dict[tuple[str, str], tuple[Any, str]], known: dict[int, Any]
) -> dict[str, Any]:
    out = {k: v for k, v in row.items() if k not in ("fingerprint", "really", "judged_at", "judged_by", "verdict", "cases", "covers")}  # fmt: skip
    if row["about"] == "state":
        out["outdated"], out["over"] = row["fingerprint"] != now.state_print(), False
    elif row["about"] == "alert":
        print_ = alerts.fingerprint(row["alert_ids"], known, now)
        out["outdated"], out["over"] = bool(print_) and print_ != row["fingerprint"], not print_
    else:
        since, print_ = prints.get((row["machine"], row["key"]), (None, ""))
        same = bool(print_) and (row["since"] is None or since == row["since"])
        out["outdated"], out["over"] = same and print_ != row["fingerprint"], not same
    if out["answer"]:
        out["answer"] = {**out["answer"], "cases": row["cases"]}
    out["covers"] = [{k: c.get(k) for k in ("machine", "key", "title", "title_sl")} for c in row["covers"]]
    out["verdict"] = (
        {"verdict": row["verdict"], "really": row["really"], "by": row["judged_by"], "at": row["judged_at"]}
        if row["verdict"]
        else None
    )
    return out


def _views(conn: Conn, rows: list[dict[str, Any]], access: Access | None) -> list[dict[str, Any]]:
    """``access``: whoever reads it; about alerts only what they may see. None: our own programs."""
    now = Now()
    prints = now.prints()
    ids = sorted({i for r in rows for i in r["alert_ids"] or []})
    known = alerts.rows(conn, ids) if ids else {}
    seen = alerts.queries.seen(conn, access, ids) if ids and access is not None else set(ids)
    return [_view(r, now, prints, known) for r in rows if seen.issuperset(r["alert_ids"] or [])]


def one(conn: Conn, assessment_id: int, access: Access | None = None) -> dict[str, Any] | None:
    give_up(conn)
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(_ITEM + "assessment_id = %s", [assessment_id]).fetchall()
    return next(iter(_views(conn, rows, access)), None)


def newest(conn: Conn, only_open: bool, limit: int = 100, access: Access | None = None) -> list[dict[str, Any]]:
    """The newest first. ``only_open``: one of each problem that is open now, that fits it best, one of the state, and
    of alerts the newest that holds an open one."""
    give_up(conn)
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            _ITEM + "asked_at > now() - interval '1 year' ORDER BY assessment_id DESC LIMIT %s",
            [1000 if only_open else limit],
        ).fetchall()
    items = _views(conn, rows, access)
    if not only_open:
        return items
    best: dict[Any, dict[str, Any]] = {}
    covered: set[int] = set()  # alerts that a newer one speaks of
    for i in items:
        about = (i["about"], i["machine"], i["key"])
        if i["over"]:
            continue
        if i["about"] == "alert":
            if not covered.issuperset(i["alert_ids"]):
                best[i["id"]] = i
            covered |= set(i["alert_ids"])
        elif about not in best or (best[about]["outdated"] and not i["outdated"]):
            best[about] = i
    return list(best.values())


def judge(conn: Conn, assessment_id: int, verdict: str, really: str | None, by: int | None) -> bool:
    """An operator's word on an answer; it can be changed. False: there is no such answer."""
    return (
        conn.execute(
            "UPDATE assessment SET verdict = %s, really = %s, judged_by = %s, judged_at = now() "
            "WHERE assessment_id = %s AND state = 'done'",
            [verdict, really or None, by, assessment_id],
        ).rowcount
        == 1
    )


def sent(conn: Conn, assessment_id: int) -> dict[str, Any] | None:
    """Exactly what left the server for it, and what the cleaning of texts took out."""
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            "SELECT sent AS text, sent_at, taken_out, tokens_in, tokens_out, cost::float8 AS cost FROM assessment "
            "WHERE assessment_id = %s",
            [assessment_id],
        ).fetchone()
    if row:
        row["taken_out"] = [{"kind": k, "n": n} for k, n in sorted(row["taken_out"].items())]
    return row
