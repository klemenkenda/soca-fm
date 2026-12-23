"""The assessment for a mail of the scheduler (D-203): ``python -m soca_fm.assist mail [--key KEY]``.

The scheduler starts this as a program of its own, goes on with its work, and sends the mail when the text is there or
the time is up. So nothing that goes wrong here can hold a mail back. Prints plain English text, as the mails are.
"""

from __future__ import annotations

import time
from typing import Any

import psycopg

from soca_fm.config import get_settings

from . import ask

WAIT_S = 24  # less than the scheduler waits (jobs/assessment.py)
POLL_S = 0.5
HEAD = "Assessment by the assistant (a language model wrote it; it can be wrong)"
URGENCY = {"nothing": "nothing to do", "watch": "watch it", "today": "act today", "now": "act now"}
WHY = {
    "off": "it is switched off",
    "no_key": "it has no key",
    "limit_day": "its limit of cost for the day is reached",
    "limit_month": "its limit of cost for the month is reached",
    "timeout": "no answer came in time",
    "withheld": "the text held something that must not leave the server",
}


def none(why: str) -> str:
    return f"No assessment by the assistant: {why}."


def text_of(row: dict[str, Any]) -> str:
    """An assessment as ``ask.one`` gives it, in the words of a mail."""
    a = row["answer"]
    if row["state"] != "done" or not a:
        return none(WHY.get(str(row["error"]), "it could not be made"))
    past, about = row["past"], row["covers"]
    many = f"the {len(about)} problems that were open when it was asked"
    lines = [
        HEAD,
        f"About: {about[0]['title'] if row['about'] == 'problem' else many}",
        f"- What happened: {a['what']['en']}",
        f"- Likely cause ({a['sure']} certainty): {a['cause']['en']}" if a["cause"] else "- Likely cause: not known",
        f"- How urgent: {URGENCY[a['urgency']]}",
        f"- Next step: {a['next']['en']}",
    ]
    if a["command"]:
        lines.append(f"  {a['command']['text']}")
    if past:
        where = "in this job" if past["of"] == "same_kind_and_job" else "in other jobs"
        lines.append(
            f"- Earlier problems of this kind {where}: {past['n']}, over within 6 hours: {past['over_within_6h']}"
        )
    lines += [f"- Like: {c['title']} ({c['date']})" for c in a["cases"][:3]]
    return "\n".join(lines)


def assess(conn: psycopg.Connection[Any], key: str | None, wait_s: float = WAIT_S) -> str:
    """Ask about the problem ``key`` of this machine, or about all open ones, and wait a little for the answer.
    ``conn`` commits by itself. What nobody took up in time is taken back, so it is not paid for after the mail."""
    until = time.monotonic() + wait_s
    try:
        if key is None:
            made = ask.request(conn, "state", None, None, None, for_mail=True)
        else:
            made = ask.request(conn, "problem", get_settings().role, key, None, for_mail=True)
    except ask.Unknown:
        return none("the problem was over before it was asked")
    except ask.LeftOut:
        return none("nothing about this may leave the server")
    while True:
        row = ask.one(conn, made)
        if row is None or row["state"] in ("done", "failed"):
            return text_of(row) if row else none("it could not be made")
        if time.monotonic() >= until:
            break
        time.sleep(POLL_S)
    conn.execute(
        "UPDATE assessment SET state = 'failed', error = 'timeout', made_at = now() "
        "WHERE assessment_id = %s AND state = 'queued' AND for_mail",
        [made],
    )
    return none(WHY["timeout"])


def run(key: str | None) -> str:
    url = get_settings().database_url
    if not url:
        return none("this machine has no database")
    try:
        with psycopg.connect(url, autocommit=True, connect_timeout=5, application_name="soca_fm.assist.mail") as conn:
            conn.execute("SET statement_timeout = '10s'")
            return assess(conn, key)
    except psycopg.Error:
        return none("the database does not answer")
