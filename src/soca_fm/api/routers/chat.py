"""The helper on the pages (D-205): ask, read the answer, delete. Everybody sees only their own conversations."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request
from starlette.responses import Response

from soca_fm import auth
from soca_fm.chat import setup, store

from .. import cache, errors, models
from ..access import Access
from ..deps import Database, Viewer
from ..errors import not_found
from ..models.common import ERRORS, NOT_FOUND, Problem

router = APIRouter(prefix="/chat", tags=["chat"], responses=ERRORS)


def _person(access: Viewer) -> Access:
    if access.via != "session" or access.user_id is None:
        raise errors.Problem(403, "The helper answers in the application, not with a token.")
    return access


Person = Annotated[Access, Depends(_person)]


def _changing(request: Request, access: Person) -> Access:
    """With the proof that our own page sent the request."""
    if not auth.csrf_ok(request.method, request.headers, access):
        raise errors.Problem(403, f"Send the header {auth.CSRF_HEADER}: {auth.CSRF_VALUE} with this request.")
    return access


Changing = Annotated[Access, Depends(_changing)]
TurnId = Annotated[int, Path(ge=1, le=2**62)]


def _private(body: Any) -> Response:
    return Response(cache.dumps(body), media_type=cache.JSON, headers={"Cache-Control": "no-store"})


def _me(access: Access) -> int:
    assert access.user_id is not None  # _person looked
    return access.user_id


@router.get("", response_model=models.ChatReady, summary="Whether the helper takes a question now")
def ready(db: Database, access: Person) -> Response:
    """`why` and `opens_at` say what is in the way: switched off, or a limit of the day or month."""
    return _private(store.ready(db.conn, setup(), _me(access)))


@router.get("/questions", response_model=models.ChatTurns, summary="Your questions and their answers")
def turns(db: Database, access: Person) -> Response:
    """All that is kept, the oldest first. Each is deleted 7 days after it was asked."""
    return _private({"items": store.turns(db.conn, _me(access))})


@router.post(
    "/questions",
    response_model=models.ChatTurn,
    summary="Ask the helper",
    responses={
        **NOT_FOUND,
        409: {"model": Problem, "description": "Off, a limit is reached, or one is being answered."},
    },
)
def put(db: Database, access: Changing, body: models.ChatQuestion) -> Response:
    """The question goes to a language model at OpenRouter, with names and results of public data. Everything that you may
    see on the site can be asked about; values of data that are not public, and who asks, do not go there. Ask again with the `id` until `state` is done or failed."""
    full = access.pending_role is None
    try:
        made = store.put(db.conn, setup(), _me(access), body.question.strip(), body.lang, body.page, body.after, full)
    except store.Unknown:
        raise not_found("question") from None
    except store.Full as e:
        raise errors.Problem(409, f"No question can be taken now: {e.why}.") from None
    db.conn.commit()
    return _private(store.turn(db.conn, _me(access), made))


@router.delete("/questions", response_model=models.ChatDeleted, summary="Delete all your questions and answers")
def delete(db: Database, access: Changing) -> Response:
    """Their words are gone at once, also those of a question that is being answered."""
    gone = store.delete(db.conn, _me(access))
    db.conn.commit()
    return _private({"deleted": gone})


@router.get(
    "/questions/{turn_id}", response_model=models.ChatTurn, summary="One question and its answer", responses=NOT_FOUND
)
def turn(turn_id: TurnId, db: Database, access: Person) -> Response:
    """While it is worked on, `step` says what is being done."""
    found = store.turn(db.conn, _me(access), turn_id)
    if found is None:
        raise not_found("question")
    return _private(found)


@router.get(
    "/questions/{turn_id}/sent", response_model=models.ChatSent, summary="What left the server", responses=NOT_FOUND
)
def sent(turn_id: TurnId, db: Database, access: Person) -> Response:
    """The whole text that went to the language model for this question, without its fixed rules."""
    if store.turn(db.conn, _me(access), turn_id) is None:
        raise not_found("question")
    return _private({"text": store.sent(db.conn, _me(access), turn_id)})
