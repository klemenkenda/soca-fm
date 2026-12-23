"""Open problems and the e-mails about them.

A problem is opened when a check first finds it and closed when the check no longer does. Mail goes
out when a critical problem opens, when it closes and once a day while it stays open; mails are at
least GAP_S apart, so one outage of many feeds is one mail. Warnings show on the web page and are
only listed in mails sent for another reason.

Above a mail about critical problems stands what the assistant thinks of them (D-203), where it is switched on. It is
asked by a program of its own; the mail goes when its text is there, or after about half a minute without it.

Settings (configs/secrets.env): SOCA_FM_ALERT_TO (empty = no mail), SOCA_FM_SMTP (default mail.ijs.si).
"""

from __future__ import annotations

import json
import logging
import smtplib
import socket
import ssl
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from soca_fm import admins_only

from . import common as C
from .assessment import WAIT_S, Assessor

GAP_S = 600
REMIND_S = 86400
log = logging.getLogger("soca_fm.jobs.alerts")


def send(subject: str, body: str, to: str | None = None, pdf: tuple[str, bytes] | None = None) -> bool:
    """One mail, to ``to`` or else to SOCA_FM_ALERT_TO; ``pdf``: the name and content of a file with it. False: no
    address, nothing sent."""
    to = to or C.setting("SOCA_FM_ALERT_TO")
    if not to:
        return False
    host = socket.getfqdn()
    host = host if "." in host and "local" not in host else f"{socket.gethostname()}.ijs.si"
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = subject, f"SOCA-FM {host.split('.')[0]} <soca-fm@{host}>", to
    m["Date"], m["Message-ID"], m["Auto-Submitted"] = (
        formatdate(localtime=True),
        make_msgid(domain=host),
        "auto-generated",
    )
    m.set_content(body)
    if pdf:
        m.add_attachment(pdf[1], maintype="application", subtype="pdf", filename=pdf[0])
    with smtplib.SMTP(C.setting("SOCA_FM_SMTP", "mail.ijs.si"), 25, timeout=30, local_hostname=host) as s:
        s.starttls(context=ssl.create_default_context())
        s.send_message(m)
    log.info("mail sent: %s", subject)
    return True


def _hm(t: float) -> str:
    return time.strftime("%d %b %H:%M", time.localtime(t))


def _said(p: dict) -> tuple[str, str]:
    """Title and text of a problem in a mail. A mail can reach people who are not admins: of a source for admins
    only it says no more than that there is something to look at."""
    if p.get("admins_only") or any(admins_only.named(p.get(k)) for k in ("job", "title", "text")):
        return "a source for admins only has a problem", "See the page of the jobs."
    return p["title"], p["text"]


def _more(head: str, ps: list) -> str:
    return f"[SOCA-FM] {head}{_said(ps[0])[0]}" + (f" and {len(ps) - 1} more" if len(ps) > 1 else "")


class Alerts:
    """``open``: {key: {level, title, text, since, mailed}}; ``closed``: solved, but not yet mailed. ``awaited`` in a
    problem: since when its mail waits for the assistant; it is stored, so a restart does not begin the wait again."""

    def __init__(self, saved: dict | None = None):
        saved = saved or {}
        self.open: dict = saved.get("open", {})
        self.closed: list = saved.get("closed", [])
        self.notes: list = saved.get("notes", [])
        self.last_mail = saved.get("last_mail", 0.0)
        self.mail_error: str | None = saved.get("mail_error")
        self.assessor = Assessor()
        self.said: str | None = None  # by the assistant, for the mail that is due
        self.asked: set[tuple[str, float]] = set()  # the problems it was asked about: key and since

    def dump(self) -> dict:
        return {
            "open": self.open,
            "closed": self.closed,
            "notes": self.notes,
            "last_mail": self.last_mail,
            "mail_error": self.mail_error,
        }

    @staticmethod
    def _log(what: str, key: str, p: dict) -> None:
        with (C.JOBS / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), "what": what, "key": key, **p}, ensure_ascii=False) + "\n")

    def note(self, text: str) -> None:
        """A message for the next mail that is not a problem (e.g. the machine was restarted)."""
        self.notes.append(text)

    def update(self, found: dict[str, dict]) -> None:
        found = {k: {**p, "admins_only": True} if admins_only.named(k) else p for k, p in found.items()}
        now = time.time()
        for k, p in found.items():
            if k in self.open:
                self.open[k].update(p)
                if p["level"] != "critical" and self.open[k].pop("awaited", None):
                    self._forget()  # should it rise again, it is asked about anew
            else:
                self.open[k] = {**p, "since": now, "mailed": None}
                log.warning("problem: %s: %s", p["title"], p["text"])
                self._log("open", k, self.open[k])
        for k in [k for k in self.open if k not in found]:
            p = {**self.open.pop(k), "until": now}
            log.info("solved: %s", p["title"])
            self._log("closed", k, p)
            if p.get("mailed") or p.get("awaited"):  # it was told, or would have been without the wait
                self.closed.append(p)

    def _assessment(self, now: float) -> str | None:
        """What the assistant says of the critical problems that are due; empty: nothing; None: the mail waits."""
        due = {
            k: p
            for k, p in self.open.items()
            if p["level"] == "critical" and (not p["mailed"] or now - p["mailed"] > REMIND_S)
        }
        if not due:
            self._forget()
            return ""
        no = "No assessment by the assistant: "
        try:
            if not self.assessor.on():
                return ""
            if "database" in self.open:
                return no + "the database does not answer."
            # with those that ended in the wait: a row of short problems must not put the mail off again and again
            began = min((p["awaited"] for p in [*due.values(), *self.closed] if p.get("awaited")), default=None)
            if began is None:
                for p in due.values():
                    p["awaited"] = now
                self._forget()
                self.assessor.start(next(iter(due)) if len(due) == 1 else None)
                self.asked = {(k, p["since"]) for k, p in due.items()}
                return None
            if self.asked and not self.asked <= {(k, p["since"]) for k, p in due.items()}:
                self._forget()
                return no + "what it was asked about has changed since."
            if self.said is None:
                self.said = self.assessor.text()
            if self.said is None and 0 <= now - began < WAIT_S:
                return None
            self.assessor.stop()
        except Exception:  # whatever it is: the mail goes
            log.exception("the assistant")
        return self.said or no + "no answer came in time."

    def _forget(self) -> None:
        self.asked, self.said = set(), None
        try:
            self.assessor.stop()
        except Exception:
            log.exception("the assistant")

    def mail(self, url: str) -> None:
        now = time.time()
        crit = [p for p in self.open.values() if p["level"] == "critical"]
        warn = [p for p in self.open.values() if p["level"] != "critical"]
        new = [p for p in crit if not p["mailed"]]
        due = [p for p in crit if p["mailed"] and now - p["mailed"] > REMIND_S]
        if not (new or due or self.closed or self.notes) or now - self.last_mail < GAP_S:
            return
        said = self._assessment(now)
        if said is None:
            return  # the next look, in a few seconds
        self.last_mail = now  # also after a failure: try again in GAP_S
        subject = (
            _more("", new)
            if new
            else _more("still open: ", due)
            if due
            else _more("solved: ", self.closed)
            if self.closed
            else f"[SOCA-FM] {self.notes[0]}"[:150]
        )
        parts = [said] if said else []
        parts += self.notes
        for head, ps in (("Needs attention", crit), ("Warnings", warn)):
            if ps:
                parts.append(
                    head + "\n" + "\n".join(f"- {_said(p)[0]} (since {_hm(p['since'])})\n  {_said(p)[1]}" for p in ps)
                )
        if self.closed:
            parts.append(
                "Solved\n" + "\n".join(f"- {_said(p)[0]} ({_hm(p['since'])} to {_hm(p['until'])})" for p in self.closed)
            )
        try:
            sent = send(subject, "\n\n".join([*parts, url]) + "\n")
            self.mail_error = None if sent else "no address set"
        except Exception as e:
            self.mail_error = C.clean(f"{type(e).__name__}: {e}")
            log.error("mail failed: %s", self.mail_error)
            return
        for p in new + due:
            p["mailed"] = now
        for p in self.open.values():
            p.pop("awaited", None)
        self.closed, self.notes = [], []
        self._forget()
