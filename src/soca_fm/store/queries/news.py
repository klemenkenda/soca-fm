"""News for people who are logged in (D-190): what is new on the site, and up to which message one has read.

Who may see a message is asked at every reading: its class and source as for data, the source as it is now, its least role, and when it is about
a dashboard, whether the caller sees that dashboard now. What one may not see is neither listed nor counted.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm.auth.access import ROLES, Access

Conn = psycopg.Connection[Any]
SHOWN = 30


def _visible(access: Access) -> str:
    roles = ", ".join(f"'{r}'" for r in ROLES if access.has_role(r))
    if not roles:
        return "FALSE"
    return (
        f"n.withdrawn_at IS NULL AND n.least_role IN ({roles}) "
        f"AND (CASE WHEN n.source_id IS NULL THEN {access.clause('n.access_class')} "
        f"ELSE {access.clause('n.access_class', 'n.source_id')} END) "
        "AND (n.source_id IS NULL OR EXISTS (SELECT FROM source s "
        f"WHERE s.source_id = n.source_id AND {access.clause('s.access_class', 's.source_id')})) "
        "AND (n.dashboard IS NULL OR EXISTS (SELECT FROM dashboard d "
        f"WHERE d.slug = n.dashboard AND {access.clause('d.access_class')}))"
    )


# unread: after the last one seen, not sent quietly, and not from before the account was made
_UNREAD = (
    "NOT n.quiet AND n.news_id > coalesce((SELECT seen_id FROM news_seen WHERE user_id = %(user)s), 0) "
    "AND n.sent_at >= (SELECT created_at FROM app_user WHERE user_id = %(user)s)"
)


def news(conn: Conn, access: Access, lang: str) -> dict[str, Any]:
    """The newest messages, and how many the caller has not read among all that they may see."""
    tongue = "sl" if lang == "sl" else "en"
    with conn.cursor(row_factory=dict_row) as cur:
        items = cur.execute(
            f"SELECT n.news_id, n.title_{tongue} AS title, n.text_{tongue} AS text, n.link, n.kind, n.sent_at, "
            f"coalesce({_UNREAD}, false) AS unread FROM news n WHERE {_visible(access)} "
            "ORDER BY n.sent_at DESC, n.news_id DESC LIMIT %(shown)s",
            {"user": access.user_id, "shown": SHOWN},
        ).fetchall()
    return {"unread": unread(conn, access), "items": items}


def unread(conn: Conn, access: Access) -> int:
    """How many the caller has not read, for the number at the person's icon."""
    row = conn.execute(
        f"SELECT count(*) FROM news n WHERE {_visible(access)} AND {_UNREAD}", {"user": access.user_id}
    ).fetchone()
    return int(row[0]) if row else 0


def mark_seen(conn: Conn, access: Access, news_id: int) -> None:
    """Read up to this message: never back, and never beyond the newest that the caller sees."""
    conn.execute(
        f"INSERT INTO news_seen (user_id, seen_id) SELECT %(user)s, least(%(id)s, max(n.news_id)) FROM news n "
        f"WHERE {_visible(access)} HAVING max(n.news_id) IS NOT NULL "
        "ON CONFLICT (user_id) DO UPDATE SET seen_id = excluded.seen_id, seen_at = now() "
        "WHERE news_seen.seen_id < excluded.seen_id",
        {"user": access.user_id, "id": news_id},
    )


def may_see(conn: Conn, access: Access, news_id: int) -> bool:
    return (
        conn.execute(f"SELECT FROM news n WHERE n.news_id = %s AND {_visible(access)}", [news_id]).fetchone()
        is not None
    )
