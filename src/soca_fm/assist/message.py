"""The assessment under a message to the team about an alert (D-203). ``rules/notify.py`` asks here and never waits long.

One question for a storm: all open alerts of the same rule and source that began within half an hour of each other. Alerts
of the scheduler are asked about as its problem, so that the answer its own mail had is used and not paid for twice.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg

from soca_fm.config import get_settings

from . import ask, mail, setup

Conn = psycopg.Connection[Any]
CLASSES = ("system", "data", "values")
TOGETHER = dt.timedelta(minutes=30)
WORDS: dict[str, dict[str, Any]] = {
    "en": {
        "head": mail.HEAD,
        "about": "About", "what": "What happened", "cause": "Likely cause", "unknown": "not known",
        "urgent": "How urgent", "next": "Next step", "past": "Earlier cases of this kind: {n}, over within 6 hours: {over}",
        "sure": {"low": "low certainty", "medium": "medium certainty", "high": "high certainty", "unknown": "not certain"},
        "urgency": mail.URGENCY,
        "none": "No assessment by the assistant: ", "limit": "its limit of cost is reached.",
        "timeout": "no answer came in time.", "failed": "it could not be made.",
    },
    "sl": {
        "head": "Ocena pomočnika (napisal jo je jezikovni model; lahko se moti)",
        "about": "O čem", "what": "Kaj se je zgodilo", "cause": "Verjeten vzrok", "unknown": "ni znan",
        "urgent": "Kako nujno", "next": "Naslednji korak", "past": "Prejšnji taki primeri: {n}, končani v 6 urah: {over}",
        "sure": {"low": "majhna gotovost", "medium": "srednja gotovost", "high": "velika gotovost", "unknown": "ni gotovo"},
        "urgency": {"nothing": "ni treba ukrepati", "watch": "spremljajte", "today": "ukrepajte danes", "now": "ukrepajte takoj"},
        "none": "Brez ocene pomočnika: ", "limit": "dosežena je meja stroškov.",
        "timeout": "odgovora ni bilo pravočasno.", "failed": "ocene ni bilo mogoče narediti.",
    },
}  # fmt: skip

# the alerts of a storm, this one among them
_GROUP = """
WITH one AS (
  SELECT a.rule_id, a.opened_at, coalesce(s.source_id::text, a.subject) AS source
  FROM alert a LEFT JOIN series s USING (series_id) WHERE a.alert_id = %(id)s)
SELECT a.alert_id FROM alert a LEFT JOIN series s USING (series_id) JOIN one USING (rule_id)
WHERE a.state <> 'closed' AND coalesce(s.source_id::text, a.subject) = one.source
  AND abs(extract(epoch FROM a.opened_at - one.opened_at)) <= %(near)s
ORDER BY a.alert_id = %(id)s DESC, a.alert_id LIMIT 1000
"""
_ASKED = """
SELECT assessment_id FROM assessment
WHERE about = 'alert' AND alert_ids && %s::bigint[] AND asked_at > now() - %s AND verdict IS DISTINCT FROM 'wrong'
ORDER BY assessment_id DESC LIMIT 1
"""


def begin(conn: Conn, alert: dict[str, Any]) -> int | None:
    """Ask about the alert (``alert_id``, ``class``, ``subject``). The id of the assessment, new or one of the last half
    hour, also a failed one, so that a storm does not ask again and again. None: there is nothing to ask."""
    if alert["class"] not in CLASSES or setup().why_not:
        return None
    try:
        if alert["subject"].startswith("scheduler:"):
            key = alert["subject"].removeprefix("scheduler:")
            return ask.request(conn, "problem", get_settings().role, key, None, for_mail=True)
        ids = [
            i for (i,) in conn.execute(_GROUP, {"id": alert["alert_id"], "near": TOGETHER.total_seconds()}).fetchall()
        ]
        asked = conn.execute(_ASKED, [ids, TOGETHER]).fetchone()
        return int(asked[0]) if asked else ask.request_alerts(conn, None, ids, None, for_mail=True)
    except (ask.Unknown, ask.LeftOut):
        return None


def ready(conn: Conn, assessment_id: int) -> dict[str, Any] | None:
    """The assessment once there is an answer or none will come; None: not yet."""
    row = ask.one(conn, assessment_id)
    return row if row is None or row["state"] in ("done", "failed") else None


def text(row: dict[str, Any] | None, lang: str) -> str:
    """The lines under the message. ``row`` None: no answer came in time."""
    w = WORDS[lang]
    if row is None:
        return str(w["none"] + w["timeout"])
    a = row["answer"]
    if row["state"] != "done" or not a:
        error = str(row["error"])
        return str(
            w["none"] + w["limit" if error.startswith("limit_") else "timeout" if error == "timeout" else "failed"]
        )
    cause = f"{a['cause'][lang]} ({w['sure'][a['sure']]})" if a["cause"] else w["unknown"]
    lines = [
        w["head"],
        f"{w['about']}: {'; '.join((c.get('title_sl') if lang == 'sl' else None) or c['title'] for c in row['covers'])}",
        f"- {w['what']}: {a['what'][lang]}",
        f"- {w['cause']}: {cause}",
        f"- {w['urgent']}: {w['urgency'][a['urgency']]}",
        f"- {w['next']}: {a['next'][lang]}",
    ]
    if a["command"]:
        lines.append(f"  {a['command']['text']}")
    if row["past"]:
        lines.append("- " + w["past"].format(n=row["past"]["n"], over=row["past"]["over_within_6h"]))
    return "\n".join(lines)
