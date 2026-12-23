"""Dashboards: stored documents that the web application draws (plan 15 part D)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request
from starlette.responses import Response

from soca_fm import auth
from soca_fm.store.queries import dashboards as queries

from .. import cache, models
from ..access import Access
from ..deps import Caller, Database, Lang, require_role
from ..errors import Problem, not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(tags=["dashboards"], responses=ERRORS)

Named = Annotated[models.Slug, Path(description="The dashboard's name in addresses.", examples=["rivers"])]


def _editor(request: Request, access: Annotated[Access, Depends(require_role("analyst"))]) -> Access:
    """An analyst or above, logged in at our own page: no token holds a scope for this."""
    if access.via != "session":
        raise Problem(403, "Dashboards are saved in the application, not with a token.")
    if not auth.csrf_ok(request.method, request.headers, access):
        raise Problem(403, f"Send the header {auth.CSRF_HEADER}: {auth.CSRF_VALUE} with this request.")
    return access


Editor = Annotated[Access, Depends(_editor)]


def _may_edit(access: Access, access_class: str) -> bool:
    """What everybody sees is an admin's to change; the rest an analyst's who sees it."""
    if access.via != "session" or not access.has_role("analyst"):
        return False
    return access.has_role("admin") if access_class == "public" else True


def _item(row: dict[str, Any], access: Access, lang: str) -> dict[str, Any]:
    first, second = ("title_sl", "title_en") if lang == "sl" else ("title_en", "title_sl")
    return {
        **row,
        "title": row[first] or row[second] or row["slug"],
        "may_edit": _may_edit(access, row["access_class"]),
    }


def _card(row: dict[str, Any], measured: dict[int, str], access: Access, lang: str) -> dict[str, Any]:
    """What the page of dashboards shows of one, so that it need not ask for each document."""
    spec = row.pop("spec")
    first, second = ("about_sl", "about_en") if lang == "sl" else ("about_en", "about_sl")
    places = sorted(spec["layout"], key=lambda p: (p["y"], p["x"]))
    return {
        **_item(row, access, lang),
        "about": spec.get(first) or spec.get(second),
        "draft": bool(spec.get("draft")),
        "quantities": _quantities(spec, [spec["widgets"][p["id"]] for p in places], measured),
    }


def _quantities(spec: dict[str, Any], widgets: list[dict[str, Any]], measured: dict[int, str]) -> list[str]:
    """What the widgets show, one entry for each that names a quantity or a series the reader may see."""
    chosen = (spec.get("filters") or {}).get("quantity")
    codes = [
        chosen if (code := w.get("quantity")) == "$quantity" else code or measured.get(w.get("series") or 0)
        for w in widgets
    ]
    return [c for c in codes if c]


def _send(payload: Any) -> Response:
    # not cached: it says what the caller may edit, and an editor wants to see what was just saved
    return Response(cache.dumps(payload), media_type=cache.JSON, headers={"Cache-Control": "no-store"})


@router.get("/dashboards", response_model=models.DashboardList, summary="The dashboards the caller may see")
def dashboards(db: Database, access: Caller, lang: Lang) -> Response:
    """Without their documents: names for a menu, and what a card says of each."""
    rows = queries.dashboards(db.conn, access)
    series = {w["series"] for r in rows for w in r["spec"]["widgets"].values() if w.get("series")}
    measured = queries.quantities(db.conn, access, sorted(series))
    items = [_card(r, measured, access, lang) for r in rows]
    # one that is not for everybody has to be a class the maker sees, else it could not be saved
    may_create = access.has_role("admin") or access.may_see("restricted")
    return _send({"items": items, "may_create": may_create and _may_edit(access, "restricted")})


@router.get(
    "/dashboards/{slug}",
    response_model=models.Dashboard,
    summary="One dashboard with its document",
    responses=NOT_FOUND,
)
def dashboard(slug: Named, db: Database, access: Caller, lang: Lang) -> Response:
    """Where its widgets stand, what each shows and the filters they start with. The values are
    fetched by whoever draws it, with that person's rights."""
    row = queries.dashboard(db.conn, access, slug)
    if row is None:
        raise not_found("dashboard")
    return _send(_item(row, access, lang))


@router.get(
    "/dashboards/{slug}/versions",
    response_model=models.DashboardVersions,
    summary="The last versions of a dashboard",
    responses=NOT_FOUND,
)
def versions(slug: Named, db: Database, access: Caller) -> Response:
    """For analysts and above: the last 20, the newest first, each with its document. Saving an old
    document again brings it back as a new version."""
    if queries.dashboard(db.conn, access, slug) is None:
        raise not_found("dashboard")  # before the role: who may not see it learns nothing
    if not access.has_role("analyst"):
        raise Problem(403, "The versions are for analysts.")
    return _send({"items": queries.versions(db.conn, access, slug)})


@router.put(
    "/dashboards/{slug}",
    response_model=models.Dashboard,
    summary="Save a dashboard, new or changed",
    responses={**NOT_FOUND, 409: {"description": "The name is taken, or somebody saved in the meantime."}},
)
def save(slug: Named, body: models.DashboardChange, db: Database, access: Editor, lang: Lang) -> Response:
    """For analysts and above, logged in. `version` is the version that was edited, 0 for a new one:
    when it is not the newest any more, nothing is saved. A dashboard for everybody (`public`) is made
    and changed by an admin. The last 20 versions are kept."""
    before = queries.dashboard(db.conn, access, slug)
    if before is None and body.version > 0:
        raise not_found("dashboard")
    if not _may_edit(access, body.access_class) or (before and not _may_edit(access, before["access_class"])):
        raise Problem(403, "A dashboard for everybody is made and changed by an admin.")
    if not access.may_see(body.access_class):
        raise Problem(403, "You would not see a dashboard of this class yourself.")
    if body.access_class == "public" and (closed := queries.hidden_from(db.conn, Access(), body.spec.series())):
        raise Problem(422, f"A dashboard for everybody shows public data only; not public: series {closed}.")
    try:
        version = queries.save(
            db.conn,
            access,
            slug,
            title_en=body.title_en,
            title_sl=body.title_sl,
            access_class=body.access_class,
            spec=body.spec.model_dump(mode="json", exclude_none=True),
            edited=body.version,
            who=access.login or f"user {access.user_id}",
        )
    except queries.Changed:
        raise Problem(
            409, "The name is taken." if body.version == 0 else "Somebody saved this dashboard in the meantime."
        ) from None
    auth.audit.write(db.conn, access, "dashboard_save", f"dashboard:{slug}", {"version": version})
    db.conn.commit()
    row = queries.dashboard(db.conn, access, slug)
    assert row is not None
    return _send(_item(row, access, lang))
