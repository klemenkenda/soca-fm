"""Send, list and withdraw news (D-190): short messages of what is new, for people who are logged in.

A message has a title and one or two sentences in both languages and a link within the site. Text only: it is shown as
it stands. This runs on the machine itself with the login of the owner of the tables; the application may only read.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import re
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from soca_fm.auth import access as accounts
from soca_fm.auth import audit
from soca_fm.auth.access import CLASSES, ROLES, Access
from soca_fm.store.queries import news as queries

Conn = psycopg.Connection[Any]
LOCAL = ZoneInfo("Europe/Ljubljana")
KINDS = ("dashboard", "source", "fix", "feature")
TITLE, TEXT = 90, 300  # letters; the table refuses longer ones too
LINK = re.compile(r"/(?!/)[A-Za-z0-9/_.~%?&=:,#+-]*")
# pages that need a role: the first part of the address -> the least role (web/src/pages.tsx, a test compares them)
PAGES = {
    "": "viewer", "map": "viewer", "objects": "viewer", "forecasts": "viewer", "alerts": "viewer",
    "dashboards": "viewer", "board": "viewer", "situation": "viewer", "licences": "viewer", "series": "viewer",
    "entities": "viewer", "scenarios": "viewer", "catalogue": "viewer", "account": "viewer",
    "people": "admin", "ops": "operator",
}  # fmt: skip


class Refused(ValueError):
    """The message cannot be sent as written; the text says why."""


@dataclasses.dataclass(frozen=True)
class Message:
    title_sl: str
    text_sl: str
    title_en: str
    text_en: str
    link: str
    kind: str
    at: dt.datetime | None = None  # only for what is sent quietly: when it really was
    quiet: bool = False
    role: str = "viewer"
    source: str | None = None
    access_class: str = "public"


def read(path: Path) -> list[Message]:
    """The messages of a file: a JSON list, each {"sl": {"title", "text"}, "en": {"title", "text"}, "link",
    "kind"} and, where wanted, "at" ("2026-12-22 18:40", local time), "quiet", "role", "source", "class"."""
    known = {"sl", "en", "link", "kind", "at", "quiet", "role", "source", "class"}
    out = []
    items = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(items, list):
        raise Refused("the file must hold a list")
    for i, m in enumerate(items, 1):
        try:
            if more := set(m) - known:
                raise Refused(f"unknown: {', '.join(sorted(more))}")
            if not isinstance(m.get("quiet", False), bool):
                raise Refused("quiet is true or false")
            out.append(
                Message(
                    m["sl"]["title"], m["sl"]["text"], m["en"]["title"], m["en"]["text"], m["link"], m["kind"],
                    at=moment(m["at"]) if m.get("at") else None, quiet=m.get("quiet", False),
                    role=m.get("role", "viewer"), source=m.get("source"), access_class=m.get("class", "public"),
                )
            )  # fmt: skip
        except KeyError as missing:
            raise Refused(f"message {i}: {missing} is missing") from None
        except ValueError as wrong:
            raise Refused(f"message {i}: {wrong}") from None
    return out


def moment(text: str) -> dt.datetime:
    when = dt.datetime.fromisoformat(text)
    return when if when.tzinfo else when.replace(tzinfo=LOCAL)


def prepare(conn: Conn, m: Message) -> dict[str, Any]:
    """The row to write, or Refused."""
    row: dict[str, Any] = {"link": m.link, "kind": m.kind, "quiet": m.quiet, "sent_at": m.at or dt.datetime.now(dt.UTC)}
    for name, most in (("title_sl", TITLE), ("text_sl", TEXT), ("title_en", TITLE), ("text_en", TEXT)):
        text = " ".join(str(getattr(m, name)).split())
        if not text:
            raise Refused(f"{name} is empty")
        if len(text) > most:
            raise Refused(f"{name} has {len(text)} letters, at most {most}")
        row[name] = text
    if not LINK.fullmatch(m.link):
        raise Refused(f"{m.link!r} is not an address within the site, such as /dashboards/rivers")
    if m.at and not m.quiet:
        raise Refused("a date of its own is only for what is sent quietly")
    if m.at and m.at > dt.datetime.now(dt.UTC):
        raise Refused("the date is in the future")
    if m.kind not in KINDS:
        raise Refused(f"kind is one of {', '.join(KINDS)}")
    parts = re.split(r"[?#]", m.link)[0].strip("/").split("/")
    if parts[0] not in PAGES:
        raise Refused(f"there is no page /{parts[0]}")
    if m.role not in ROLES or m.access_class not in CLASSES:
        raise Refused(f"role is one of {', '.join(ROLES)}, class one of {', '.join(CLASSES)}")
    row["least_role"] = max(m.role, PAGES[parts[0]], key=ROLES.index)

    # a page of a source brings that source with it: who may not see the one is not told of the other
    source = m.source
    if parts[:2] == ["catalogue", "sources"] and len(parts) > 2:
        if source not in (None, parts[2]):
            raise Refused(f"the link leads to the source {parts[2]!r}, not to {source!r}")
        source = parts[2]
    elif m.kind == "source":
        raise Refused("news of a source lead to its page, /catalogue/sources/<name>")

    row |= {"access_class": m.access_class, "source_id": None, "dashboard": None}
    if source:
        found = conn.execute("SELECT source_id, access_class FROM source WHERE name = %s", [source]).fetchone()
        if found is None:
            raise Refused(f"there is no source {source!r}")
        row["source_id"] = found[0]
        row["access_class"] = max(m.access_class, found[1], key=CLASSES.index)
    if parts[0] == "dashboards" and len(parts) > 1:
        row["dashboard"] = parts[1]
        closed = _closed_behind(conn, parts[1])
        if closed and not source:
            raise Refused(f"the dashboard shows what is not public: name the source ({', '.join(closed)})")
    same = conn.execute(
        "SELECT news_id FROM news WHERE withdrawn_at IS NULL AND link = %s AND title_sl = %s",
        [row["link"], row["title_sl"]],
    ).fetchone()
    if same is not None:
        raise Refused("the same message was sent already")
    return row


def _closed_behind(conn: Conn, slug: str) -> list[str]:
    """The sources that are not public behind a dashboard that is not for everybody; the public ones hold none."""
    from soca_fm.api import uses

    found = conn.execute("SELECT access_class, spec FROM dashboard WHERE slug = %s", [slug]).fetchone()
    if found is None:
        raise Refused(f"there is no dashboard {slug!r}")
    if found[0] == "public":
        return []
    shown = uses.sources_of(conn, Access.system(), found[1])
    rows = conn.execute(
        "SELECT name FROM source WHERE source_id = ANY(%s) AND access_class <> 'public' ORDER BY name", [sorted(shown)]
    ).fetchall()
    return [r[0] for r in rows]


def write(conn: Conn, row: dict[str, Any]) -> int:
    """The message, in the caller's transaction, with a line in the audit log. Its number."""
    names = list(row)
    made = conn.execute(
        f"INSERT INTO news ({', '.join(names)}) VALUES ({', '.join(f'%({n})s' for n in names)}) RETURNING news_id", row
    ).fetchone()
    assert made is not None
    audit.write(conn, None, "news.send", f"news:{made[0]}", {"link": row["link"], "quiet": row["quiet"]})
    return int(made[0])


def readers(conn: Conn, news_id: int) -> int:
    """How many accounts that are switched on see this message."""
    ids = [r[0] for r in conn.execute("SELECT user_id FROM app_user WHERE enabled").fetchall()]
    return sum(queries.may_see(conn, accounts.for_user(conn, user_id), news_id) for user_id in ids)


def withdraw(conn: Conn, news_id: int) -> bool:
    done = conn.execute(
        "UPDATE news SET withdrawn_at = now() WHERE news_id = %s AND withdrawn_at IS NULL", [news_id]
    ).rowcount
    if done:
        audit.write(conn, None, "news.withdraw", f"news:{news_id}")
    return bool(done)
