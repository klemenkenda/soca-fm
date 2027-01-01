"""Alerts (plan 11, part E): what the rules opened, the thresholds of a series, CAP.

Who sees what (D-063): hazard alerts are for everybody who may see the series they are about;
system and data alerts are for callers with the scope ``ops``. A caller who may not see an alert is
told that it does not exist. Answers for operators are not cached; the others are, for a few seconds.
"""

from __future__ import annotations

import base64
import binascii
import datetime as dt
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from starlette.responses import Response

from soca_fm import auth
from soca_fm.jobs import common as settings
from soca_fm.registry import series_names
from soca_fm.registry.road_names import slovenian
from soca_fm.rules import cap, engine, gusts, notify
from soca_fm.store.queries import alerts as queries

from .. import cache, models
from ..access import Access
from ..deps import Caller, Database, Lang, Towns, credits, require_scope, utc
from ..errors import Problem, not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(tags=["alerts"], responses=ERRORS)

MAX = 500
MAX_GROUPED = 5000  # every open hazard alert there can be: a group's count must not stop at a page
_HIDDEN = ("source_id", "label_en", "label_sl", "quantity_en", "quantity_sl", "ack_at", "escalated_from_at")


def _operator_changing(request: Request, access: Annotated[Access, Depends(require_scope("ops"))]) -> Access:
    """An operator who is logged in, with the proof that our own page sent the request."""
    if access.via != "session":
        raise Problem(403, "An alert is acknowledged in the application, not with a token.")
    if not auth.csrf_ok(request.method, request.headers, access):
        raise Problem(403, f"Send the header {auth.CSRF_HEADER}: {auth.CSRF_VALUE} with this request.")
    return access


OperatorChanging = Annotated[Access, Depends(_operator_changing)]


def _cursor(row: dict[str, Any]) -> str:
    text = f"{row['opened_at'].isoformat()}|{row['alert_id']}"
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _before(cursor: str | None) -> tuple[dt.datetime, int] | None:
    if cursor is None:
        return None
    try:
        when, _, last = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode().partition("|")
        return dt.datetime.fromisoformat(when), int(last)
    except (ValueError, binascii.Error, UnicodeDecodeError):
        raise Problem(400, "The cursor is not one this API gave out.") from None


def _item(row: dict[str, Any], lang: str) -> dict[str, Any]:
    out = {k: v for k, v in row.items() if k not in _HIDDEN}
    first, second = ("label_sl", "label_en") if lang == "sl" else ("label_en", "label_sl")
    out["label"] = row[first] or row[second] or row["rule"]  # a rule written without labels: its code
    # in the language asked for, as in the messages: the stored title and text are English
    out["title"] = notify.title(row, lang)
    out["series_name"] = series_names.in_language(row["series_name"], lang)
    if lang != "en":
        out["text"] = None
    out["acknowledged_at"] = row["ack_at"]
    evidence = row["evidence"] or {}
    out["threshold"] = evidence.get("threshold")
    if coming := notify.coming(row):
        out["expected"] = {
            k: coming.get(k) for k in ("from", "peak", "peak_ts", "probability", "issued", "model", "group")
        }
        out["label"] = coming.get("label_sl" if lang == "sl" else "label_en") or out["label"]
    return out


def _answer(request: Request, access: Access, build: Any, lang: str, media_type: str = cache.JSON) -> Response:
    """Cached for a few seconds, except for operators: what they see is not for anybody else's cache."""
    if access.has_scope("ops"):
        payload, _ = build()
        body = payload if isinstance(payload, bytes) else cache.dumps(payload)
        return Response(body, media_type=media_type, headers={"Cache-Control": "no-store"})
    return cache.respond(
        request,
        access,
        ttl=cache.TTL_ALERTS,
        live=True,
        build=build,
        extra=(lang,),
        media_type=media_type,
        keep=False,  # acknowledged or closed counts at once
    )


@router.get("/alerts", response_model=models.AlertPage, summary="Alerts, the newest first")
def alerts(
    request: Request,
    db: Database,
    access: Caller,
    lang: Lang,
    state: Annotated[Literal["open", "closed", "all"], Query(description="`open`: open or acknowledged.")] = "open",
    cls: Annotated[
        list[Literal["system", "data", "values", "hazard"]] | None,
        Query(alias="class", description="Classes; may be repeated. All but hazard need the scope ops."),
    ] = None,
    min_level: Annotated[Literal["info", "warning", "alarm"] | None, Query(description="At least this level.")] = None,
    rule: Annotated[
        str | None, Query(max_length=100, description="Code of a rule.", examples=["pm10_1d_warning"])
    ] = None,
    series: Annotated[int | None, Query(description="Id of the series the alerts are about.")] = None,
    entity: Annotated[int | None, Query(description="Id of the entity the alerts are about.")] = None,
    municipalities: Towns = None,
    start: Annotated[dt.datetime | None, Query(description="Alerts that opened at or after this time.")] = None,
    end: Annotated[dt.datetime | None, Query(description="Alerts that opened before this time.")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX, description="Items per page.")] = 100,
    cursor: Annotated[str | None, Query(description="`next` of the page before; leave out for the first.")] = None,
) -> Response:
    """Alerts in the order they opened, the newest first. `opened_at` and `closed_at` are times of
    the data, not of the machine that noticed. What the caller may not see is left out. Warnings from
    forecasts are not here but at `/forecasts/warnings`: they have not happened."""
    before = _before(cursor)

    def build() -> tuple[Any, set[int]]:
        rows = queries.alerts(
            db.conn,
            access,
            state=state,
            classes=list(cls) if cls else None,
            min_level=min_level,
            rule=rule,
            series=series,
            entity=entity,
            municipalities=municipalities,
            start=utc(start),
            end=utc(end),
            before=before,
            limit=limit + 1,
        )
        following = _cursor(rows[limit - 1]) if len(rows) > limit else None
        rows = rows[:limit]
        sources = {r["source_id"] for r in rows if r["source_id"] is not None}
        items = [_item(r, lang) for r in rows]
        return {"items": items, "next": following, "attribution": credits(request, db, sources)}, sources

    return _answer(request, access, build, lang)


@router.get("/alerts/areas", response_model=models.AlertAreas, summary="Open hazard alerts, grouped by area")
def areas(
    request: Request,
    db: Database,
    access: Caller,
    lang: Lang,
    by: Annotated[
        Literal["region", "municipality"], Query(description="Statistical regions, or municipalities.")
    ] = "region",
    min_level: Annotated[Literal["info", "warning", "alarm"] | None, Query(description="At least this level.")] = None,
    municipalities: Towns = None,
) -> Response:
    """One item for each quantity and area, so that forty stations in a storm are a few lines: the
    highest level first, then the most places. The area is the one the station lies in. Only alerts
    the caller may see are counted. Warnings from forecasts and official warnings are not here."""

    def build() -> tuple[Any, set[int]]:
        rows = queries.alerts(
            db.conn, access, classes=["hazard"], min_level=min_level, municipalities=municipalities, limit=MAX_GROUPED
        )
        located = queries.areas_of(db.conn, access, sorted({r["entity_id"] for r in rows if r["entity_id"]}), by)
        groups: dict[tuple[str | None, int | None], list[dict[str, Any]]] = {}
        for r in rows:
            groups.setdefault((r["quantity"], located.get(r["entity_id"], (None, None))[0]), []).append(r)
        items = [
            {
                "quantity": quantity,
                "quantity_name": (named["quantity_sl"] if lang == "sl" else None) or named["quantity_en"],
                "area_id": area_id,
                "area": located[group[0]["entity_id"]][1] if area_id is not None else None,
                "level": max((r["level"] for r in group), key=queries.LEVELS.index),
                "places": len({r["entity_id"] or r["subject"] for r in group}),
                "opened_at": min(r["opened_at"] for r in group),
                "alerts": [_item(r, lang) for r in group],
            }
            for (quantity, area_id), group in groups.items()
            for named in [gusts.in_words(group[0])]
        ]
        items.sort(
            key=lambda i: (-queries.LEVELS.index(i["level"]), -i["places"], i["quantity"] or "", i["area"] or "")
        )
        sources = {r["source_id"] for r in rows if r["source_id"] is not None}
        return {"by": by, "items": items, "attribution": credits(request, db, sources)}, sources

    return _answer(request, access, build, lang)


@router.get("/alerts/missing", response_model=models.AlertsMissing, summary="Missing data, one line per station")
def missing(request: Request, db: Database, access: Caller, lang: Lang) -> Response:
    """The open alerts of class `data`, put together: one item per station and cause with the
    measurements inside it, and one per source that lost many stations at once, with its stations
    inside. For callers with the scope `ops`; others get empty lists. The alerts themselves are those
    of `/alerts`."""

    def build() -> tuple[Any, set[int]]:
        sources, places = queries.missing(db.conn, access)

        def place(p: dict[str, Any]) -> dict[str, Any]:
            name = slovenian(p["place"]) if lang == "sl" and p["place"] else p["place"]
            return {**p, "place": name, "alerts": [_item(r, lang) for r in p["alerts"]]}

        rows = [r for p in (*places, *(q for s in sources for q in s["places"])) for r in p["alerts"]]
        ids = {r["source_id"] for r in rows if r["source_id"] is not None}
        return {
            "count": len(sources) + len(places),
            "sources": [
                {**s, "alerts": [_item(r, lang) for r in s["alerts"]], "places": [place(p) for p in s["places"]]}
                for s in sources
            ],
            "places": [place(p) for p in places],
            "attribution": credits(request, db, ids),
        }, ids

    return _answer(request, access, build, lang)


@router.post(
    "/alerts/ack",
    response_model=models.Acknowledged,
    summary="Say that somebody has seen several alerts",
    responses={**NOT_FOUND, 409: {"description": "None of the alerts is open."}},
)
def acknowledge_many(db: Database, access: OperatorChanging, body: models.AcknowledgeMany) -> Response:
    """For operators: all alerts of a group with one note. Those that were acknowledged before or have
    ended are left as they are; one that the caller may not see makes the whole request fail."""
    wanted = sorted(set(body.alert_ids))
    if queries.seen(db.conn, access, wanted) != set(wanted):
        raise not_found("alert")
    by = access.login or f"user {access.user_id}"
    done = [i for i in wanted if notify.acknowledge(db.conn, i, by, body.note)]
    if not done:
        raise Problem(409, "None of the alerts is open: they were acknowledged before, or have ended.")
    for i in done:
        auth.audit.write(db.conn, access, "alert_ack", f"alert:{i}", {"note": body.note} if body.note else None)
    db.conn.commit()
    return Response(cache.dumps({"acknowledged": done}), media_type=cache.JSON, headers={"Cache-Control": "no-store"})


@router.get(
    "/forecasts/warnings", response_model=models.AlertPage, summary="Thresholds that the forecasts expect to be passed"
)
def expected(request: Request, db: Database, access: Caller, lang: Lang, municipalities: Towns = None) -> Response:
    """The open warnings from forecasts, the soonest first: at most one per series, about the highest
    threshold that its newest forecast passes with a probability of at least a half. `expected` says
    when, how high and how probable. One ends when a later forecast no longer says so, or when the
    threshold is passed in the measurements (then it is among the alerts)."""

    def build() -> tuple[Any, set[int]]:
        rows = queries.alerts(db.conn, access, expected=True, municipalities=municipalities, limit=MAX)
        sources = {r["source_id"] for r in rows if r["source_id"] is not None}
        items = sorted((_item(r, lang) for r in rows), key=lambda a: (a.get("expected") or {}).get("from") or "")
        return {"items": items, "next": None, "attribution": credits(request, db, sources)}, sources

    return _answer(request, access, build, lang)


@router.get("/alerts/{alert_id}", response_model=models.AlertDetail, summary="One alert", responses=NOT_FOUND)
def alert(alert_id: int, request: Request, db: Database, access: Caller, lang: Lang) -> Response:
    """The alert with what it was judged by."""

    def build() -> tuple[Any, set[int]]:
        found = queries.alert(db.conn, access, alert_id)
        if found is None:
            raise not_found("alert")
        sources = {found["source_id"]} if found["source_id"] is not None else set()
        return {**_item(found, lang), "attribution": credits(request, db, sources)}, sources

    return _answer(request, access, build, lang)


@router.post(
    "/alerts/{alert_id}/ack",
    response_model=models.AlertDetail,
    summary="Say that somebody has seen an alert",
    responses={**NOT_FOUND, 409: {"description": "The alert is not open (acknowledged before, or ended)."}},
)
def acknowledge(
    alert_id: int, request: Request, db: Database, access: OperatorChanging, lang: Lang, body: models.Acknowledgement
) -> Response:
    """For operators. The daily reminders of the alert stop; the alert stays until its values end it."""
    found = queries.alert(db.conn, access, alert_id)
    if found is None:
        raise not_found("alert")
    if not notify.acknowledge(db.conn, alert_id, access.login or f"user {access.user_id}", body.note):
        raise Problem(409, "The alert is not open: it was acknowledged before, or it has ended.")
    auth.audit.write(db.conn, access, "alert_ack", f"alert:{alert_id}", {"note": body.note} if body.note else None)
    db.conn.commit()
    found = queries.alert(db.conn, access, alert_id)
    assert found is not None
    sources = {found["source_id"]} if found["source_id"] is not None else set()
    payload = {**_item(found, lang), "attribution": credits(request, db, sources)}
    return Response(cache.dumps(payload), media_type=cache.JSON, headers={"Cache-Control": "no-store"})


@router.get(
    "/series/{series_id}/rules",
    response_model=models.SeriesRules,
    summary="The thresholds of a series",
    responses=NOT_FOUND,
)
def series_rules(series_id: int, request: Request, db: Database, access: Caller, lang: Lang) -> Response:
    """Every threshold that holds for the series, with its number, what it is compared with and who
    sets it, in the caller's language: the lines a chart of the series draws. Limits of level `info`
    open no alert (`alerts` false) and are listed all the same."""

    def build() -> tuple[Any, set[int]]:
        if not queries.series_seen(db.conn, access, series_id):
            raise not_found("series")
        return {"series_id": series_id, "items": engine.series_rules(db.conn, series_id, lang)}, set()

    return cache.respond(request, access, ttl=cache.TTL_LIST, build=build, extra=(lang,))


@router.get(
    "/cap/{alert_id}",
    summary="A hazard alert as CAP 1.2",
    responses={**NOT_FOUND, 200: {"content": {cap.MEDIA_TYPE: {}}, "description": "A CAP 1.2 message."}},
)
def cap_message(alert_id: int, request: Request, db: Database, access: Caller) -> Response:
    """The alert as a Common Alerting Protocol 1.2 message, in Slovenian and English: hazard alerts
    of level warning and above. `status` is `Test` until the project's alerts are approved for people
    outside the team."""

    def build() -> tuple[Any, set[int]]:
        found = queries.alert(db.conn, access, alert_id)
        if found is None or not cap.eligible(found):
            raise not_found("alert")
        site = settings.setting("SOCA_FM_SITE_URL").rstrip("/")
        texts = {
            lang: (notify.title(found, lang), notify.render(found, "opened", lang, site)[1]) for lang in ("sl", "en")
        }
        sources = {found["source_id"]} if found["source_id"] is not None else set()
        outline = queries.outline(db.conn, access, found["entity_id"]) if found["entity_id"] is not None else None
        return cap.message(found, texts, site, actual=notify.outbound(), outline=outline), sources

    return _answer(request, access, build, "", media_type=cap.MEDIA_TYPE)
