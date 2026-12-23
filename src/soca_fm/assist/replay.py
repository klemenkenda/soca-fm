"""How often the assistant would have been right: past problems, asked about as if they had just begun.

What is compared is only what the record shows: was it over within 6 hours. The simple rule beside it says what was most
often so before. A case sees nothing that came after its beginning, with one exception to keep in mind:
a lesson counts from the day after it was seen, though somebody may have written it later. The error is the one written
down when the problem opened; where only the last one is known, none is given.

``measure``   the simple rule on the whole record, without a model: no key, no cost
``compare``   several models about the same cases, within a sum
``replay_next``  one case with the model in use; the worker calls it when it has nothing else to do
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from itertools import zip_longest
from typing import Any

import httpx
import psycopg
from psycopg.rows import dict_row

from . import around, ask, bundle, cases, model, setup
from .model import call

Conn = psycopg.Connection[Any]
Transport = httpx.BaseTransport | None
log = logging.getLogger("soca_fm.assist.replay")
HOURS = dt.timedelta(hours=cases.PASSES_H)
RUN = "a job failed; the scheduler tries it again"  # the live assistant is asked about problems only, not about runs

_PAST = """
SELECT * FROM problem_case c WHERE origin = ANY (%(origins)s) AND opened_at < now() - %(h)s
  AND opened_at > now() - interval '180 days'
  AND NOT EXISTS (SELECT FROM assistant_replay r WHERE r.case_id = c.case_id AND r.model = ANY (%(not_by)s))
ORDER BY opened_at DESC, case_id DESC LIMIT 2000
"""


def _known(conn: Conn, origins: Sequence[str], not_by: Sequence[str] = ()) -> Iterator[dict[str, Any]]:
    """Cases with a known end, the newest first, each with ``over`` and what was known of its kind ``before`` it.
    ``not_by``: without those that one of these models was asked about."""
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(_PAST, {"origins": list(origins), "h": HOURS, "not_by": list(not_by)}).fetchall()
    for c in rows:
        c["over"] = c["closed_at"] is not None and c["closed_at"] <= c["opened_at"] + HOURS
        c["before"] = cases.counts(conn, c["kind"], c["job"], c["opened_at"], c["opened_at"])
        yield c


def text_of(conn: Conn, row: dict[str, Any], names: Sequence[str]) -> str:
    """The text that would have left at the beginning of the case. Raises ``bundle.NotToBeSent``."""
    return _text_and_cases(conn, row, names)[0]


def _text_and_cases(conn: Conn, row: dict[str, Any], names: Sequence[str]) -> tuple[str, list[int]]:
    """The text, and the ids of the past cases in it."""
    at = row["opened_at"]
    facts = {"machine": bundle.MACHINES.get(row["machine"], "main"), "kind": row["kind"], "means": bundle.KINDS.get(row["kind"], RUN),
             "level": row["level"], "job": row["job"], "source": row["source"], "open_min": 0,
             "error_kind" if bundle.closed(row["source"]) else "error_text": row["error_first"]}  # fmt: skip
    parts = bundle.error_kinds.read(row["error_first"] or "")
    facts |= {"failed_parts_by_kind": parts or None, **around.then(conn, row)}
    facts = {k: v for k, v in facts.items() if v is not None}
    before = [cases.for_model(c, names) for c in cases.similar(conn, facts, at, at)]
    for c in before:  # the text of an error may be from the end of that case: known at ``at`` only if it was over
        if c.get("lasted_min") is None and "really" not in c:
            c.pop("error", None)
    text = bundle.compose([facts], before, {"past": [row["before"]]} if row["before"] else None, at.timestamp())[1]
    return text, [c["id"] for c in before]


def _answer(
    row: dict[str, Any], given: list[int], name: str, got: model.Reply | model.Failed, usd: float
) -> dict[str, Any]:
    """An answer beside what happened, for a person to read. Why the problem ended nobody wrote down."""
    lasted = None if row["closed_at"] is None else round((row["closed_at"] - row["opened_at"]).total_seconds() / 60)
    out: dict[str, Any] = {
        "case": row["case_id"], "model": name, "problem": row["title"], "began": f"{row['opened_at']:%Y-%m-%dT%H:%MZ}",
        "error": row["error_first"], "over_within_6h": row["over"], "lasted_min": lasted,
        "simple_rule_said_over": cases.simple_rule(row["before"]), "usd": usd,
    }  # fmt: skip
    if isinstance(got, model.Failed):
        return {**out, "failed": got.code, "reason": got.reason}
    said = got.answer.model_dump()
    return {
        **out,
        "answer": {k: model.plain(v) if k.endswith(("_en", "_sl")) else v for k, v in said.items()},
        "cases_given": given,
        "cases_made_up": [i for i in said["cases"] if i not in given],
    }


# ------------------------------------------------------------------ without a model
def measure(conn: Conn, origins: Sequence[str] = ("scheduler", "run")) -> dict[str, Any]:
    """The simple rule, and "always over", on every case of the record that had one of its kind before it."""

    def shares(rows: list[dict[str, Any]]) -> dict[str, int]:
        return {
            "n": len(rows),
            "over_within_6h": sum(c["over"] for c in rows),
            "simple_rule_right": sum(cases.simple_rule(c["before"]) == c["over"] for c in rows),
        }

    known = list(_known(conn, origins))
    judged = [c for c in known if c["before"]]
    kinds = sorted({(c["origin"], c["kind"]) for c in judged})
    return {
        "cases": len(known),
        "first_of_their_kind": len(known) - len(judged),
        "all": shares(judged),
        "jobs": len({(c["kind"], c["job"]) for c in judged}),
        "by_kind": {f"{o}:{k}": shares([c for c in judged if (c["origin"], c["kind"]) == (o, k)]) for o, k in kinds},
    }


# ------------------------------------------------------------------ with a model
def _put(conn: Conn, row: dict[str, Any], name: str, most: float) -> float:
    """Noted with the highest cost before the request, so a stop in between cannot make it look free. Returns what asking
    this model about this case has cost before: it stays in the sum."""
    old = conn.execute(
        "SELECT cost::float8 FROM assistant_replay WHERE case_id = %s AND model = %s", [row["case_id"], name]
    ).fetchone()
    conn.execute(
        "INSERT INTO assistant_replay (case_id, model, passed, simple, cost) VALUES (%s, %s, %s, %s, %s) "
        "ON CONFLICT (case_id, model) DO UPDATE SET at = now(), said = NULL, simple = excluded.simple, "
        "cost = assistant_replay.cost + excluded.cost",
        [row["case_id"], name, row["over"], cases.simple_rule(row["before"]), most],
    )
    return float(old[0]) if old else 0.0


def _ask(
    conn: Conn, limits: Any, row: dict[str, Any], text: str, most: float, transport: Transport
) -> model.Reply | model.Failed:
    """One request and its row. A request that brought nothing and cost nothing leaves no row."""
    where, before = [row["case_id"], limits.model], _put(conn, row, limits.model, most)
    got: model.Reply | model.Failed
    try:
        got = call(limits, text, transport)
    except model.Failed as e:
        got = e
        if e.cost == 0 and not before:
            conn.execute("DELETE FROM assistant_replay WHERE case_id = %s AND model = %s", where)
            return got
    said = None if isinstance(got, model.Failed) else got.answer.passes
    conn.execute(
        "UPDATE assistant_replay SET said = %s, cost = coalesce(%s + %s, cost) WHERE case_id = %s AND model = %s",
        [said, got.cost, before, *where],
    )
    return got


def replay_next(conn: Conn, transport: Transport = None) -> bool:
    """One past problem with a known end, asked about as if it had just begun. False: nothing to try, or no money now.
    When enough cases were judged it goes on only with those closed since, at most one a day."""
    limits = setup()
    if limits.why_not or not limits.replay:
        return False
    judged = conn.execute(
        "SELECT count(*) FILTER (WHERE said IS NOT NULL), max(at), max(at) > now() - interval '1 day' FROM assistant_replay "
        "WHERE model = %s",
        [limits.model],
    ).fetchone()
    assert judged is not None
    enough = judged[0] >= ask.ENOUGH
    if enough and judged[2]:
        return False
    row = next(
        (
            c
            for c in _known(conn, ["scheduler"], [limits.model])
            if c["before"] and (not enough or (c["closed_at"] is not None and c["closed_at"] > judged[1]))
        ),
        None,
    )
    if row is None:
        return False
    try:
        text = text_of(conn, row, ask.account_names(conn))
    except bundle.NotToBeSent:
        log.error("case %d: the text holds what must not leave: not sent", row["case_id"])
        return False
    most = model.highest_cost(bundle.RULES + text)
    if ask.over(conn, limits, most, "replay"):
        return False
    got = _ask(conn, limits, row, text, most, transport)
    return not (isinstance(got, model.Failed) and got.cost == 0)


def pick(known: Iterable[dict[str, Any]], n: int) -> list[dict[str, Any]]:
    """As many that were over as were not, and of different kinds and jobs first: nearly all end within 6 hours, so
    without this a model that always says "yes" would look good."""
    groups: dict[bool, dict[Any, list[dict[str, Any]]]] = {True: {}, False: {}}
    for c in known:
        if c["before"]:
            groups[c["over"]].setdefault((c["kind"], c["job"]), []).append(c)
    sides = [[c for turn in zip_longest(*groups[over].values()) for c in turn if c] for over in (True, False)]
    return [c for pair in zip_longest(*sides) for c in pair if c][:n]


def compare(
    conn: Conn,
    models: Sequence[str],
    n_cases: int,
    most_usd: float,
    transport: Transport = None,
    say: Callable[[str], None] = print,
    dry: bool = False,
    again: bool = False,
    keep: Callable[[dict[str, Any]], None] = lambda answer: None,
) -> dict[str, Any]:
    """Each model about the same cases, case by case, so that a stop leaves all models with the same ones. Only cases
    that none of them was asked about before; ``again``: those they were asked about first, to see what a change brought.

    It stops before a request that could pass ``most_usd`` or the limit of the day or month; that limit counts whole
    here and not by the share of the replay, since a person starts this. A model that is refused is left out from then
    on. ``answers`` has every answer beside what happened, for a person to read: whether the cause and the next step are
    good no count can tell. ``keep`` gets each one as soon as it is there, before anything is said: it is paid for, and what
    listens to ``say`` may be gone. ``dry``: the cases, the text and the highest cost, no request."""
    # a person starts this: it needs the key and good names of models, not the switch of the service
    limits, names = dataclasses.replace(setup(), on=True, model=models[0]), ask.account_names(conn)
    why_not = next((w for m in models if (w := dataclasses.replace(limits, model=m).why_not)), None)
    chosen = []
    rows = pick(_known(conn, ["scheduler"], models), n_cases)
    if again:
        first = conn.execute(
            "SELECT case_id FROM assistant_replay WHERE model = ANY (%s) GROUP BY 1 ORDER BY min(at), 1 LIMIT %s",
            [list(models), n_cases],
        ).fetchall()
        rows = [c for c in _known(conn, ["scheduler"]) if c["before"] and (c["case_id"],) in first]
    for row in rows:
        try:
            chosen.append((row, *_text_and_cases(conn, row, names)))
        except bundle.NotToBeSent:
            say(f"case {row['case_id']}: its text holds what must not leave; left out")
    highest = [model.highest_cost(bundle.RULES + text) for _, text, _ in chosen]
    say(
        f"{len(chosen)} cases, {len(models)} models: at most {sum(highest) * len(models):.2f} USD; it stops before {most_usd:.2f} USD"
    )
    out: dict[str, Any] = {
        "cases": len(chosen),
        "over_within_6h": sum(row["over"] for row, *_ in chosen),
        "simple_rule_right": 0,
        "highest_usd": round(sum(highest) * len(models), 4),
        "spent_usd": 0.0,
        "stopped": None,
        "first_request": chosen[0][1] if chosen else None,
        "models": {m: {"asked": 0, "right": 0, "right_of_over": 0, "right_of_not_over": 0, "unknown": 0, "failed": {},
                       "made_up_cases": 0, "tokens_in": 0, "tokens_out": 0, "usd": 0.0} for m in models},
        "answers": [],
    }  # fmt: skip
    if dry or not chosen:
        return out
    if why_not:
        return {**out, "stopped": why_not}
    left = list(models)
    whole = 0  # cases that every model that is left was asked about
    for (row, text, given), most in zip(chosen, highest, strict=True):
        # all models or none about a case, so the sum for all of them has to fit
        if out["spent_usd"] + most * len(left) > most_usd:
            out["stopped"] = "most_usd"
        else:
            out["stopped"] = ask.over(conn, limits, most * len(left))
        if out["stopped"] or not left:
            break
        for name in list(left):
            began = time.monotonic()
            got = _ask(conn, dataclasses.replace(limits, model=name), row, text, most, transport)
            took = round(time.monotonic() - began, 1)
            mine = out["models"][name]
            cost = most if got.cost is None else got.cost
            mine["asked"] += 1
            mine["usd"] += cost
            out["spent_usd"] += cost
            one = {**_answer(row, given, name, got, cost), "seconds": took}
            out["answers"].append(one)
            keep(one)
            say(
                f"case {row['case_id']}, {name}: {one.get('reason') or one.get('failed') or one['answer']['passes']}, {took} s, {out['spent_usd']:.4f} USD so far"
            )
            if isinstance(got, model.Failed):
                mine["failed"][got.code] = mine["failed"].get(got.code, 0) + 1
                if got.code in ("refused", "no_provider", "no_key"):
                    left.remove(name)
                    say(f"{name}: {got.code}; not asked again")
                continue
            mine["tokens_in"] += got.tokens_in
            mine["tokens_out"] += got.tokens_out
            mine["made_up_cases"] += len(one["cases_made_up"])
            mine["unknown"] += got.answer.passes == "unknown"
            if got.answer.passes == ("yes" if row["over"] else "no"):
                mine["right"] += 1
                mine["right_of_over" if row["over"] else "right_of_not_over"] += 1
        whole += 1
        out["simple_rule_right"] += cases.simple_rule(row["before"]) == row["over"]
    out["cases_asked"] = whole
    return out
