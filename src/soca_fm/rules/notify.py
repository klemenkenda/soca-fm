"""Notifications: the worker on the queue ``notify`` (plan 11, part C).

The engine puts a job on the queue for every change of an alert that people should hear of
(``alert_opened``, ``alert_escalated``, ``alert_closed``); this worker turns each into messages for
the subscriptions that want it, and writes one row of ``notification`` per message.

    subscription   recipient, channel (mail | webhook | sms), filter, quiet hours. ``filter``:
                   classes (default: hazard), min_level (default: warning), quantities (default: all),
                   team (true: a member of the team), lang (sl | en, default sl), secret (webhook)
    notification   one per alert, change and recipient (a unique index); only reminders repeat

The guards:

- **one message per change of an alert and recipient**: a job that is tried again sends only what
  did not go out the first time;
- **at most PER_HOUR messages an hour to one recipient**; what is held back goes out as one digest
  when the hour allows;
- **reminders once a day** for alarms that stay open and that nobody acknowledged;
- **hazard alerts only to the team** until ``SOCA_FM_RULES_OUTBOUND`` is set (PLAN.md O-5): an alert
  that people outside the project receive must have earned their trust first;
- **the assistant's assessment** (D-203) stands under mails to the team about alerts of our own system and data that open
  or rise. Its message is put aside for at most ASSESS_S while the others go on, then goes with or without it;
- **quiet hours** (``quiet``: {"from": "22:00", "to": "07:00"}, local time): only alarms pass; what
  falls into them is not sent later (the alert page has it).

Channels: ``mail`` (``jobs.alerts.send``), ``webhook`` (POST of JSON, signed: the header
``X-Soca-Signature`` is ``sha256=`` and the HMAC of the body with the subscription's secret; a
failure is tried again with the job, three times), ``sms`` (not connected: it needs a provider and a
decision).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import hmac
import json
import logging
import secrets
import socket
import time
import urllib.request
from collections.abc import Callable
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from soca_fm.assist import message
from soca_fm.config import get_settings
from soca_fm.ingest import common as ingest
from soca_fm.jobs import alerts as mail
from soca_fm.jobs import common as C
from soca_fm.registry import series_names
from soca_fm.registry.road_names import slovenian
from soca_fm.store import jobs

from . import gusts
from .table import CLASSES, LEVELS

QUEUE = "notify"
CHANNELS = ("mail", "webhook", "sms")
PER_HOUR = 10
REMIND = dt.timedelta(days=1)
LOCAL = ZoneInfo("Europe/Ljubljana")
POLL_S = 10.0
EVERY_S = 300.0  # digests and reminders are looked for this often
ASSESS_S = 28.0  # so long a message may wait for the assistant
STEP_S = 1.0  # between looks while one waits
log = logging.getLogger("soca_fm.rules.notify")

Conn = psycopg.Connection[Any]
Send = Callable[["Sub", str, str, dict[str, Any]], None]


@dataclasses.dataclass(frozen=True)
class Sub:
    subscription_id: int
    recipient: str
    channel: str
    classes: tuple[str, ...]
    min_level: str
    quantities: tuple[str, ...]  # (): every quantity
    team: bool
    lang: str
    secret: str
    quiet: tuple[dt.time, dt.time] | None

    def wants(self, a: dict[str, Any], outbound: bool) -> bool:
        """Whether this alert is for this subscription."""
        if a["class"] not in self.classes or LEVELS[a["level"]] < LEVELS[self.min_level]:
            return False
        if self.quantities and a.get("quantity") not in self.quantities:
            return False
        return outbound or self.team or a["class"] != "hazard"

    def asleep(self, at: dt.datetime) -> bool:
        """Inside the quiet hours (local time)."""
        if self.quiet is None:
            return False
        t, (a, b) = at.astimezone(LOCAL).time(), self.quiet
        return a <= t < b if a <= b else t >= a or t < b


def outbound() -> bool:
    """Whether hazard alerts may go to people outside the team (``SOCA_FM_RULES_OUTBOUND``)."""
    return C.setting("SOCA_FM_RULES_OUTBOUND").lower() in ("1", "true", "yes")


def _hhmm(text: str) -> dt.time:
    return dt.datetime.strptime(text, "%H:%M").time()


def subscriptions(conn: Conn) -> list[Sub]:
    out = []
    for sid, recipient, channel, f, quiet in conn.execute(
        "SELECT subscription_id, recipient, channel, filter, quiet FROM subscription WHERE enabled ORDER BY 1"
    ):
        f = f or {}
        out.append(
            Sub(
                subscription_id=sid,
                recipient=recipient,
                channel=channel,
                classes=tuple(f.get("classes") or ("hazard",)),
                min_level=f.get("min_level") or "warning",
                quantities=tuple(f.get("quantities") or ()),
                team=bool(f.get("team")),
                lang=f.get("lang") or "sl",
                secret=f.get("secret") or "",
                quiet=(_hhmm(quiet["from"]), _hhmm(quiet["to"])) if quiet else None,
            )
        )
    return out


def subscribe(
    conn: Conn,
    recipient: str,
    channel: str = "mail",
    classes: tuple[str, ...] = ("hazard",),
    min_level: str = "warning",
    quantities: tuple[str, ...] = (),
    team: bool = False,
    lang: str = "sl",
    quiet: tuple[str, str] | None = None,
) -> tuple[int, str]:
    """Add a subscription. Returns its id and, for a webhook, the secret its messages are signed with."""
    if channel not in CHANNELS:
        raise ValueError(f"channel {channel!r}: one of {', '.join(CHANNELS)}")
    if not set(classes) <= set(CLASSES) or min_level not in LEVELS or lang not in ("sl", "en"):
        raise ValueError("classes of system|data|values|hazard, a level of info|warning|alarm, lang sl or en")
    if quiet is not None:
        _hhmm(quiet[0]), _hhmm(quiet[1])
    secret = secrets.token_hex(32) if channel == "webhook" else ""
    f: dict[str, Any] = {"classes": list(classes), "min_level": min_level, "team": team, "lang": lang}
    if quantities:
        f["quantities"] = list(quantities)
    if secret:
        f["secret"] = secret
    row = conn.execute(
        "INSERT INTO subscription (recipient, channel, filter, quiet) VALUES (%s, %s, %s, %s) RETURNING subscription_id",
        [recipient, channel, Jsonb(f), Jsonb({"from": quiet[0], "to": quiet[1]}) if quiet else None],
    ).fetchone()
    assert row is not None
    return row[0], secret


def acknowledge(conn: Conn, alert_id: int, by: str, note: str = "") -> bool:
    """Somebody has seen the alert: reminders stop; the alert stays until its values end it. False: not open."""
    return (
        conn.execute(
            "UPDATE alert SET state = 'acknowledged', ack_by = %s, ack_at = now(), ack_note = %s "
            "WHERE alert_id = %s AND state = 'open'",
            [by, note or None, alert_id],
        ).rowcount
        == 1
    )


# ------------------------------------------------------------------ what a message says
_ALERT = """
SELECT a.alert_id, a.class, a.level, a.state, a.subject, a.title, a.text, a.opened_at, a.closed_at, a.peak_value,
       a.peak_ts, a.last_value, a.last_ts, a.evidence, r.code AS rule, r.label_en, r.label_sl, r.basis, r.basis_url,
       q.code AS quantity, q.name_en AS quantity_en, q.name_sl AS quantity_sl, coalesce(q.unit, s.unit) AS unit,
       NULLIF(NULLIF(s.meta ->> 'name', s.variable), s.statistic) AS series_name, e.name AS place
  FROM alert a JOIN rule r USING (rule_id)
  LEFT JOIN series s USING (series_id) LEFT JOIN quantity q ON q.quantity_id = s.quantity_id
  LEFT JOIN entity e ON e.entity_id = a.entity_id
 WHERE a.alert_id = %s
"""

_WORDS: dict[str, dict[str, Any]] = {
    "en": {
        "levels": {"info": "Notice", "warning": "Warning", "alarm": "ALARM"},
        "what": {"opened": "", "escalated": "higher level: ", "closed": "ended: ", "reminder": "still open: "},
        "place": "Place", "value": "Value", "peak": "highest", "threshold": "Threshold", "began": "Began",
        "ended": "Ended", "basis": "Basis", "more": "Details", "at": "at", "digest": "{n} more alerts",
        "digest_text": "These were held back so as not to send more than {k} messages an hour:",
        "test": "Test operation: the alerts of SOCA-DT are not yet an official warning.",
    },
    "sl": {
        "levels": {"info": "Obvestilo", "warning": "Opozorilo", "alarm": "ALARM"},
        "what": {"opened": "", "escalated": "višja stopnja: ", "closed": "končano: ", "reminder": "še vedno: "},
        "place": "Kraj", "value": "Vrednost", "peak": "največ", "threshold": "Meja", "began": "Začetek",
        "ended": "Konec", "basis": "Podlaga", "more": "Podrobnosti", "at": "ob", "digest": "še {n} opozoril",
        "digest_text": "Zadržana, da v eni uri ne pošljemo več kot {k} sporočil:",
        "test": "Poskusno delovanje: opozorila SOCA-DT še niso uradno opozorilo.",
    },
}  # fmt: skip


def _local(t: Any, lang: str) -> str:
    if t is None:
        return ""
    t = t.astimezone(LOCAL)
    return f"{t:%d. %m. %Y %H:%M}" if lang == "sl" else f"{t:%d %b %Y %H:%M}"


def _num(x: Any) -> str:
    return "" if x is None else f"{x:.4g}"


def coming(a: dict[str, Any]) -> dict[str, Any] | None:
    """What a forecast expects, of a warning from a forecast; None for any other alert. Alerts of rule ``gap``
    stored before 28 December 2026 hold a plain number under the same name: how many values were usual."""
    said = (a.get("evidence") or {}).get("expected")
    return said if isinstance(said, dict) and said else None


def title(a: dict[str, Any], lang: str) -> str:
    a = gusts.in_words(a)
    # "Fuel price" leaves open of which fuel: there the name of the series stands for that of the quantity
    own = a.get("series_name") if a.get("quantity") in series_names.SAYS_LITTLE else None
    # the stored title is English; Slovenian is put together from the place, the quantity and the label
    if lang == "sl" and a.get("place") and a.get("quantity_en") and a.get("label_sl"):
        what = a["label_sl"]
        if ahead := coming(a):
            what = f"napovedano nad pragom ({ahead['label_sl']})"
        called = (own and series_names.slovenian(own)) or a.get("quantity_sl") or a["quantity_en"]
        return f"{slovenian(a['place'])}: {called}: {what}"
    if own and a.get("quantity_en"):
        return str(a["title"]).replace(f": {a['quantity_en']}: ", f": {own}: ", 1)
    return str(a["title"])


def render(a: dict[str, Any], what: str, lang: str, site: str = "") -> tuple[str, str]:
    """Subject and plain text of a message about alert ``a`` (a row of ``_ALERT``)."""
    a = gusts.in_words(a)
    w = _WORDS[lang]
    subject = f"[SOCA-DT] {w['levels'][a['level']]}: {w['what'].get(what, '')}{title(a, lang)}"
    unit = f" {a['unit']}" if a.get("unit") else ""
    ev = a.get("evidence") or {}
    lines = [title(a, lang), ""]
    if a.get("place"):
        lines.append(f"{w['place']}: {slovenian(a['place']) if lang == 'sl' else a['place']}")
    if a.get("last_value") is not None:
        peak = ""
        if a.get("peak_value") is not None and a["peak_value"] != a["last_value"]:
            peak = f" ({w['peak']} {_num(a['peak_value'])}{unit} {w['at']} {_local(a['peak_ts'], lang)})"
        lines.append(f"{w['value']}: {_num(a['last_value'])}{unit} {w['at']} {_local(a['last_ts'], lang)}{peak}")
    if ev.get("threshold") is not None:
        label = a["label_sl"] if lang == "sl" else a["label_en"]
        lines.append(f"{w['threshold']}: {_num(ev['threshold'])}{unit} ({label})")
    lines.append(f"{w['began']}: {_local(a['opened_at'], lang)}")
    if a.get("closed_at") is not None:
        lines.append(f"{w['ended']}: {_local(a['closed_at'], lang)}")
    if a.get("text") and lang == "en":
        lines += ["", str(a["text"])]
    if a.get("basis"):
        lines += ["", f"{w['basis']}: {a['basis']}" + (f" ({a['basis_url']})" if a.get("basis_url") else "")]
    if site:
        lines.append(f"{w['more']}: {site}/alerts/{a['alert_id']}")
    if a["class"] == "hazard":
        lines += ["", w["test"]]
    return subject, "\n".join(lines) + "\n"


def payload_of(a: dict[str, Any], what: str) -> dict[str, Any]:
    """What a webhook receives about an alert."""
    keep = ("alert_id", "class", "level", "state", "subject", "title", "rule", "quantity", "unit", "place", "peak_value",
            "last_value", "evidence")  # fmt: skip
    out: dict[str, Any] = {k: a.get(k) for k in keep}
    for k in ("opened_at", "closed_at", "peak_ts", "last_ts"):
        out[k] = a[k].isoformat() if a.get(k) is not None else None
    return {"what": what, "alert": out}


# ------------------------------------------------------------------ channels
def deliver(sub: Sub, subject: str, body: str, payload: dict[str, Any]) -> None:
    """Send one message; raises when it did not go out."""
    if sub.channel == "mail":
        if not mail.send(subject, body, to=sub.recipient):
            raise RuntimeError("mail is not set up on this machine")
    elif sub.channel == "webhook":
        data = json.dumps({**payload, "subject": subject, "text": body}, ensure_ascii=False).encode("utf-8")
        signature = hmac.new(sub.secret.encode("utf-8"), data, hashlib.sha256).hexdigest()
        req = urllib.request.Request(
            sub.recipient,
            data=data,
            method="POST",
            headers={"Content-Type": "application/json", "X-Soca-Signature": f"sha256={signature}"},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            if r.status >= 300:
                raise RuntimeError(f"webhook answered {r.status}")
    else:
        raise RuntimeError("SMS is not connected: it needs a provider and a decision (plan 11, step 11)")


# ------------------------------------------------------------------ the work
@dataclasses.dataclass
class Told:
    sent: int = 0
    held: int = 0
    quiet: int = 0
    skipped: int = 0  # already sent, or not for anybody
    failed: list[str] = dataclasses.field(default_factory=list)


_SENT_LAST_HOUR = """
SELECT count(*) FROM notification
 WHERE channel = %s AND recipient = %s AND status IN ('sent', 'digest') AND sent_at > now() - interval '1 hour'
"""


def _row(conn: Conn, a: dict[str, Any], sub: Sub, what: str) -> tuple[int, str] | None:
    """The notification row of this message: (id, status), new or from an earlier attempt; None: done before."""
    if what == "reminder":
        if conn.execute(
            "SELECT 1 FROM notification WHERE alert_id = %s AND what = 'reminder' AND channel = %s AND recipient = %s "
            "AND coalesce(sent_at, now()) > now() - interval '20 hours'",
            [a["alert_id"], sub.channel, sub.recipient],
        ).fetchone():
            return None
        new = conn.execute(
            "INSERT INTO notification (alert_id, channel, recipient, what) VALUES (%s, %s, %s, 'reminder') "
            "RETURNING notification_id, status",
            [a["alert_id"], sub.channel, sub.recipient],
        ).fetchone()
    else:
        new = conn.execute(
            "INSERT INTO notification (alert_id, channel, recipient, what) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (alert_id, what, channel, recipient) WHERE what <> 'reminder' DO NOTHING "
            "RETURNING notification_id, status",
            [a["alert_id"], sub.channel, sub.recipient, what],
        ).fetchone()
        if new is None:
            new = conn.execute(
                "SELECT notification_id, status FROM notification WHERE alert_id = %s AND what = %s AND channel = %s "
                "AND recipient = %s",
                [a["alert_id"], what, sub.channel, sub.recipient],
            ).fetchone()
    assert new is not None
    return None if new[1] not in ("pending", "failed") else (new[0], new[1])


def _assessed(sub: Sub) -> bool:
    """The assessment is for the team, and in mails only."""
    return sub.team and sub.channel == "mail"


def ask_first(conn: Conn, job: dict[str, Any]) -> int | None:
    """The id of the assessment this job should wait for a little; None: send at once. Asks only when a mail to the team
    would go out now. Whatever fails here, the message goes."""
    p = job["payload"]
    what = p.get("what") or job["kind"].removeprefix("alert_")
    if what not in ("opened", "escalated"):
        return None
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            a = cur.execute(_ALERT, [p["alert_id"]]).fetchone()
        if a is None or a["state"] == "closed" or a["class"] == "hazard":
            return None
        now, out = dt.datetime.now(dt.UTC), outbound()
        for sub in subscriptions(conn):
            if not _assessed(sub) or not sub.wants(a, out) or (sub.asleep(now) and a["level"] != "alarm"):
                continue
            told = conn.execute(
                "SELECT 1 FROM notification WHERE alert_id = %s AND what = %s AND channel = %s AND recipient = %s "
                "AND status NOT IN ('pending', 'failed')",
                [a["alert_id"], what, sub.channel, sub.recipient],
            ).fetchone()
            hour = conn.execute(_SENT_LAST_HOUR, [sub.channel, sub.recipient]).fetchone()
            if not told and hour is not None and hour[0] < PER_HOUR:
                return message.begin(conn, a)
    except Exception:
        log.exception("the assistant")
    return None


def handle(
    conn: Conn,
    job: dict[str, Any],
    send: Send = deliver,
    site: str | None = None,
    assessment: Callable[[str], str] | None = None,
) -> Told:
    """The messages of one job of the queue. A failed message is tried again with the job. ``assessment``: the
    assistant's words in a language."""
    p = job["payload"]
    what = p.get("what") or job["kind"].removeprefix("alert_")
    told = Told()
    with conn.cursor(row_factory=dict_row) as cur:
        a = cur.execute(_ALERT, [p["alert_id"]]).fetchone()
    if a is None or (what == "reminder" and a["state"] != "open"):
        return told
    site = (C.setting("SOCA_FM_SITE_URL") if site is None else site).rstrip("/")
    now = dt.datetime.now(dt.UTC)
    out = outbound()
    for sub in subscriptions(conn):
        if not sub.wants(a, out):
            continue
        row = _row(conn, a, sub, what)
        if row is None:
            told.skipped += 1
            continue
        nid = row[0]
        if sub.asleep(now) and a["level"] != "alarm":
            conn.execute("UPDATE notification SET status = 'quiet' WHERE notification_id = %s", [nid])
            told.quiet += 1
            continue
        if conn.execute(_SENT_LAST_HOUR, [sub.channel, sub.recipient]).fetchone()[0] >= PER_HOUR:  # type: ignore[index]
            conn.execute("UPDATE notification SET status = 'held' WHERE notification_id = %s", [nid])
            told.held += 1
            continue
        subject, body = render(a, what, sub.lang, site)
        if assessment is not None and _assessed(sub):
            body += f"\n{assessment(sub.lang)}\n"
        try:
            send(sub, subject, body, payload_of(a, what))
        except Exception as e:
            conn.execute(
                "UPDATE notification SET status = 'failed', error = %s WHERE notification_id = %s",
                [f"{type(e).__name__}: {e}"[:500], nid],
            )
            told.failed.append(f"{sub.channel} {sub.subscription_id}: {type(e).__name__}")
            continue
        conn.execute(
            "UPDATE notification SET status = 'sent', sent_at = now(), error = NULL WHERE notification_id = %s", [nid]
        )
        told.sent += 1
    return told


_HELD = """
SELECT n.notification_id, n.channel, n.recipient, n.what, n.alert_id
  FROM notification n WHERE n.status = 'held' ORDER BY n.notification_id
"""


def digests(conn: Conn, send: Send = deliver, site: str | None = None) -> int:
    """What was held back, one message per recipient, once the hour allows. Returns the messages sent."""
    site = (C.setting("SOCA_FM_SITE_URL") if site is None else site).rstrip("/")
    held: dict[tuple[str, str], list[tuple[int, str, int]]] = {}
    for nid, channel, recipient, what, alert_id in conn.execute(_HELD):
        held.setdefault((channel, recipient), []).append((nid, what, alert_id))
    subs = {(s.channel, s.recipient): s for s in subscriptions(conn)}
    sent = 0
    for key, rows in held.items():
        sub = subs.get(key)
        if sub is None:  # the subscription is gone: nobody to tell
            conn.execute(
                "UPDATE notification SET status = 'dropped' WHERE notification_id = ANY(%s)", [[r[0] for r in rows]]
            )
            continue
        if conn.execute(_SENT_LAST_HOUR, list(key)).fetchone()[0] >= PER_HOUR:  # type: ignore[index]
            continue
        w = _WORDS[sub.lang]
        items, lines = [], [w["digest_text"].format(k=PER_HOUR), ""]
        with conn.cursor(row_factory=dict_row) as cur:
            for _nid, what, alert_id in rows:
                a = cur.execute(_ALERT, [alert_id]).fetchone()
                if a is None:
                    continue
                subject, _ = render(a, what, sub.lang, site)
                lines.append(
                    f"- {subject.removeprefix('[SOCA-DT] ')}" + (f"  {site}/alerts/{alert_id}" if site else "")
                )
                items.append(payload_of(a, what))
        subject = f"[SOCA-DT] {w['digest'].format(n=len(items))}"
        try:
            send(sub, subject, "\n".join(lines) + "\n", {"what": "digest", "alerts": items})
        except Exception as e:
            log.warning("digest to subscription %s not sent: %s", sub.subscription_id, e)
            continue
        conn.execute(
            "UPDATE notification SET status = 'digest', sent_at = now() WHERE notification_id = ANY(%s)",
            [[r[0] for r in rows]],
        )
        sent += 1
    return sent


_DUE_REMINDERS = """
SELECT a.alert_id FROM alert a
 WHERE a.state = 'open' AND a.level = 'alarm'
   AND EXISTS (SELECT 1 FROM notification n WHERE n.alert_id = a.alert_id AND n.status IN ('sent', 'digest'))
   AND NOT EXISTS (SELECT 1 FROM notification n WHERE n.alert_id = a.alert_id AND n.status IN ('sent', 'digest')
                   AND n.sent_at > now() - %s)
"""


def reminders(conn: Conn) -> int:
    """Jobs for the alarms that stay open, unacknowledged, a day after anybody was last told."""
    n = 0
    today = dt.datetime.now(LOCAL).date().isoformat()
    for (alert_id,) in conn.execute(_DUE_REMINDERS, [REMIND]).fetchall():
        payload = {"alert_id": alert_id, "what": "reminder", "at": dt.datetime.now(dt.UTC).isoformat()}
        if jobs.enqueue(QUEUE, "alert_reminder", payload, dedupe_key=f"alert:{alert_id}:reminder:{today}", conn=conn):
            n += 1
    return n


def _do(conn: Conn, job: dict[str, Any], assessment: Callable[[str], str] | None = None) -> None:
    """The messages of one job, and what became of it."""
    try:
        told = handle(conn, job, assessment=assessment)
    except Exception as e:
        log.exception("job %s", job["job_id"])
        jobs.fail(job["job_id"], f"{type(e).__name__}: {e}", conn=conn)
        return
    result = dataclasses.asdict(told)
    if told.failed:
        jobs.fail(job["job_id"], "; ".join(told.failed), conn=conn)
    else:
        jobs.finish(job["job_id"], result, conn=conn)
    if told.sent or told.held or told.failed:
        log.info("alert %s, %s: %s", job["payload"].get("alert_id"), job["kind"], result)


@dataclasses.dataclass
class Waiting:
    job: dict[str, Any]
    assessment_id: int
    until: float


def _waited(conn: Conn, w: Waiting) -> bool:
    """Send the message if its assessment is there, or the time is up."""
    try:
        row = message.ready(conn, w.assessment_id)
        if row is None and time.monotonic() < w.until:
            return False
        said = {lang: message.text(row, lang) for lang in message.WORDS}
    except Exception:  # also a query that took too long: only a lost connection is a reason to stop
        if conn.closed:
            raise  # the job goes back to the queue with the new connection
        log.exception("the assistant")
        said = {}
    _do(conn, w.job, said.__getitem__ if said else None)
    return True


_SAME = "SELECT alert_id FROM alert WHERE subject = (SELECT subject FROM alert WHERE alert_id = %s)"


def _in_order(conn: Conn, job: dict[str, Any], waiting: list[Waiting]) -> None:
    """What waits about the same thing goes first, with its assessment or without: "ended" must not come before "opened".
    The same thing and not the same alert, as a higher level is an alert of its own."""
    if not waiting:
        return
    same = {i for (i,) in conn.execute(_SAME, [job["payload"]["alert_id"]]).fetchall()}
    for w in [w for w in waiting if w.job["payload"]["alert_id"] in same]:
        w.until = 0.0
        _waited(conn, w)
        waiting.remove(w)


def _queue(conn: Conn, worker: str, waiting: list[Waiting]) -> int:
    """Everything that is in the queue now, and what waited long enough. Returns the jobs taken from the queue."""
    n = 0
    while (job := jobs.claim(QUEUE, worker, conn=conn)) is not None:
        n += 1
        _in_order(conn, job, waiting)
        asked = ask_first(conn, job)
        if asked is None:
            _do(conn, job)
        else:
            waiting.append(Waiting(job, asked, time.monotonic() + ASSESS_S))
    waiting[:] = [w for w in waiting if not _waited(conn, w)]
    return n


def _beat(n: int) -> None:
    for hook in ingest.ON_WRITE:
        hook("notify", "heartbeat", "pass", n)


def run(poll_s: float = POLL_S, passes: int | None = None) -> None:
    """The service: one job after another; digests and reminders every few minutes."""
    url = get_settings().database_url
    if not url:
        raise RuntimeError("SOCA_FM_DATABASE_URL is not set (configs/secrets.env): no database to talk to.")
    worker = f"notify@{socket.gethostname()}"
    done = 0
    while passes is None or done < passes:
        try:
            with psycopg.connect(url, autocommit=True, connect_timeout=10, application_name="soca_fm.notify") as conn:
                # what this machine's worker held when it stopped goes back to the queue
                conn.execute(
                    "UPDATE job SET status = 'queued', locked_by = NULL, locked_at = NULL "
                    "WHERE queue = %s AND status = 'running' AND locked_by = %s",
                    [QUEUE, worker],
                )
                last, waiting = 0.0, list[Waiting]()
                while waiting or passes is None or done < passes:
                    n = _queue(conn, worker, waiting)
                    if time.monotonic() - last > EVERY_S:
                        last = time.monotonic()
                        reminders(conn)
                        digests(conn)
                    done += 1
                    _beat(n)
                    if waiting or passes is None or done < passes:
                        time.sleep(min(poll_s, STEP_S) if waiting else poll_s)
        except psycopg.OperationalError as e:
            log.warning("database: %s; again in 60 s", e)
            time.sleep(60)
