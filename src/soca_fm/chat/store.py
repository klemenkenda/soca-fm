"""Conversations (D-205): a question is a row, the worker answers it, the page reads it. Nothing here calls anybody.

A person reads and deletes only their own. Words go after ``KEPT``; what a question cost stays, without words and soon
without the person.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.assist import Setup, ask

from . import A_DAY, PROVIDER, model_name, talk

Conn = psycopg.Connection[Any]
Row = dict[str, Any]
KEPT, COST_KEPT = "7 days", "1 year"  # DATA-PROTECTION.md §2
WAIT = dt.timedelta(minutes=2)  # nobody took it up
USUAL_USD = 0.01  # about the most one round can cost


class Full(Exception):
    """No question can be taken now. ``why``: off, no_key, day, month, person or busy."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


class Unknown(Exception):
    """No such question of this person."""


def _asked(conn: Conn, user_id: int) -> int:
    day, _ = ask.begins()
    row = conn.execute("SELECT count(*) FROM chat_use WHERE user_id = %s AND at >= %s", [user_id, day]).fetchone()
    return int(row[0]) if row else 0


def ready(conn: Conn, limits: Setup, user_id: int) -> Row:
    """Whether a question would be answered, how many this person has left today, and when it opens again."""
    left = max(0, A_DAY - _asked(conn, user_id))
    over = None if limits.why_not else ask.over(conn, limits, USUAL_USD, "chat")
    why = limits.why_not or {"limit_day": "day", "limit_month": "month"}.get(over or "") or (None if left else "person")
    day, month = ask.begins()
    tomorrow = (day + dt.timedelta(days=1, hours=2)).replace(hour=0)
    opens = {"day": tomorrow, "person": tomorrow, "month": (month + dt.timedelta(days=32)).replace(day=1, hour=0)}
    model = {"model": limits.model or None, "model_name": model_name(limits.model or "") or None, "provider": PROVIDER}
    return {"ready": why is None, "why": why, "left_today": left, "opens_at": opens.get(why or ""), **model}


def put(
    conn: Conn, limits: Setup, user_id: int, question: str, lang: str, page: str | None, after: int | None, full: bool
) -> int:
    """A new question; the number of its turn. In one transaction, so that two clicks do not pass a limit together."""
    with conn.transaction():
        conn.execute("SELECT 1 FROM app_user WHERE user_id = %s FOR UPDATE", [user_id])
        now = ready(conn, limits, user_id)
        if not now["ready"]:
            raise Full(now["why"])
        waiting = conn.execute(
            "SELECT 1 FROM chat_turn WHERE user_id = %s AND state IN ('queued', 'working') AND asked_at > now() - %s",
            [user_id, WAIT],
        ).fetchone()
        if waiting:
            raise Full("busy")
        if after is not None and turn(conn, user_id, after) is None:
            raise Unknown
        made = conn.execute(
            "INSERT INTO chat_turn (user_id, after_id, question, lang, page, full_role) VALUES (%s, %s, %s, %s, %s, %s) RETURNING turn_id",
            [user_id, after, question, lang, page, full],
        ).fetchone()
        assert made is not None
        conn.execute("INSERT INTO chat_use (turn_id, user_id) VALUES (%s, %s)", [made[0], user_id])
    return int(made[0])


_TURN = """
SELECT t.turn_id AS id, t.question, t.lang, t.state, t.step, t.error, t.outcome, t.written_by, t.why, t.text,
       t.blocks, t.suggestions, t.asked_at, t.made_at
FROM chat_turn t WHERE t.user_id = %(user)s
"""


def turn(conn: Conn, user_id: int, turn_id: int) -> Row | None:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(_TURN + " AND t.turn_id = %(id)s", {"user": user_id, "id": turn_id}).fetchone()


def turns(conn: Conn, user_id: int) -> list[Row]:
    """All that is kept of this person, the oldest first."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(_TURN + " ORDER BY t.turn_id", {"user": user_id}).fetchall()


def sent(conn: Conn, user_id: int, turn_id: int) -> str | None:
    """Exactly what left the server for this question."""
    row = conn.execute(
        "SELECT sent FROM chat_turn WHERE user_id = %s AND turn_id = %s",
        [user_id, turn_id],
    ).fetchone()
    return row[0] if row else None


def delete(conn: Conn, user_id: int) -> int:
    """All words of this person, at once; the worker finds its row gone and stops."""
    return conn.execute("DELETE FROM chat_turn WHERE user_id = %s", [user_id]).rowcount


def use(conn: Conn, turn_id: int | None = None) -> int:
    """The row that counts the cost of a question; a new one without a question for the trial."""
    if turn_id is None:
        row = conn.execute("INSERT INTO chat_use DEFAULT VALUES RETURNING use_id").fetchone()
    else:
        row = conn.execute("SELECT use_id FROM chat_use WHERE turn_id = %s", [turn_id]).fetchone()
    assert row is not None
    return int(row[0])


def reserve(conn: Conn, limits: Setup, use_id: int, most: float) -> str | None:
    """Write down what the next round can cost at most; or the limit that it would pass."""
    with ask.purse(conn):
        limit = ask.over(conn, limits, most, "chat")
        if limit is None:
            conn.execute(
                "UPDATE chat_use SET cost = cost + %s, model = %s WHERE use_id = %s", [most, limits.model, use_id]
            )
    return {"limit_day": "day", "limit_month": "month"}.get(limit or "")


def settle(conn: Conn, use_id: int, most: float, cost: float | None, tokens_in: int = 0, tokens_out: int = 0) -> None:
    """What the round did cost, in place of the most."""
    conn.execute(
        "UPDATE chat_use SET cost = greatest(0, cost - %s + %s), rounds = rounds + 1, tokens_in = tokens_in + %s, "
        "tokens_out = tokens_out + %s WHERE use_id = %s",
        [most, most if cost is None else cost, tokens_in, tokens_out, use_id],
    )


def purge(conn: Conn) -> None:
    conn.execute(f"DELETE FROM chat_turn WHERE asked_at < now() - interval '{KEPT}'")
    conn.execute(f"UPDATE chat_use SET user_id = NULL WHERE at < now() - interval '{KEPT}' AND user_id IS NOT NULL")
    conn.execute(f"DELETE FROM chat_use WHERE at < now() - interval '{COST_KEPT}'")


assert talk.TOKENS_OUT * talk.PRICE_MAX["completion"] / 1e6 < USUAL_USD
