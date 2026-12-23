"""News of the site for people who are logged in (D-190). They are sent on the machine itself, never from here."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from starlette.responses import Response

from soca_fm import auth
from soca_fm.store.queries import news as queries

from .. import models
from ..deps import Caller, Database, Lang
from ..errors import Problem
from ..models.common import ERRORS
from .auth import Changing, _json

router = APIRouter(prefix="/news", tags=["news"], responses=ERRORS)


def _person(access: Caller) -> auth.Access:
    if access.is_anonymous:
        raise Problem(401, "Log in first.")
    if access.via != "session":
        raise Problem(403, "News are for a person who is logged in, not for a token.")
    return access


@router.get("", response_model=models.News, summary="What is new on the site")
def news(db: Database, access: Annotated[auth.Access, Depends(_person)], lang: Lang) -> Response:
    """The newest messages that the caller may see, and how many of all are unread."""
    return _json(queries.news(db.conn, access, lang))


@router.post("/seen", response_model=models.Done, summary="Read up to a message")
def seen(db: Database, access: Changing, body: models.NewsSeen) -> Response:
    """Counts this message and all before it as read, for the caller's own account. An older number changes nothing,
    and one beyond the newest that the caller sees counts as that one."""
    queries.mark_seen(db.conn, access, body.news_id)
    db.conn.commit()
    return _json({"status": "ok"})
