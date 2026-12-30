"""The portal of an organisation: a municipality with its neighbours, for its members (D-233).

Whoever may not open it gets the answer of a slug that nobody has. No answer here is kept in the shared cache: it goes
by what the caller may see, and membership is not a part of that."""

from __future__ import annotations

import datetime as dt
import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query
from starlette.requests import Request
from starlette.responses import Response

from soca_fm.completeness import ZONE
from soca_fm.rules import notify
from soca_fm.store.queries import alerts as alert_queries
from soca_fm.store.queries import orgs as queries

from .. import PREFIX, cache, models, sensors
from ..access import Access
from ..deps import Caller, Database, Db, Lang, credits
from ..errors import not_found
from ..models.common import ERRORS, NOT_FOUND

router = APIRouter(prefix="/org", tags=["org"], responses={**ERRORS, **NOT_FOUND})

Named = Annotated[models.Slug, Path(description="The portal's name in addresses.", examples=["example"])]
PRIVATE = {"Cache-Control": "private, no-store"}
# an SVG opened by its own address is a page: nothing in it may run, load or send
STILL = {
    **PRIVATE,
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "X-Content-Type-Options": "nosniff",
}


def titled(row: dict[str, Any], lang: str, key: str = "title") -> str:
    return str(row[f"{key}_sl" if lang == "sl" else f"{key}_en"])


def _found(db: Db, access: Access, slug: str) -> dict[str, Any]:
    row = queries.org(db.conn, access, slug)
    if row is None:
        raise not_found("page")
    return row


def _send(payload: Any) -> Response:
    return Response(cache.dumps(payload), media_type=cache.JSON, headers=PRIVATE)


@router.get("/{slug}", response_model=models.Org, summary="What a portal is about")
def org(slug: Named, db: Database, access: Caller, lang: Lang) -> Response:
    """The municipality, its neighbours and the pages chosen for it. For admins and the members of its group; for
    everybody else there is none. The ids are for the argument `municipality` of the other endpoints."""
    row = _found(db, access, slug)
    towns = queries.towns(db.conn, access, [row["municipality_id"], *row["neighbour_ids"]])
    if not towns or towns[0]["entity_id"] != row["municipality_id"]:
        raise not_found("page")
    own = towns[0]
    names = [{"entity_id": t["entity_id"], "name": t["name"]} for t in towns]
    emblem = None
    if row["emblem_alt_en"]:
        emblem = {"url": f"{PREFIX}/org/{slug}/emblem", "alt": titled(row, lang, "emblem_alt")}
    return _send(
        {
            "slug": slug,
            "title": titled(row, lang),
            "municipality": names[0],
            "neighbours": names[1:],
            "bbox": [own["w"], own["s"], own["e"], own["n"]],
            "bbox_around": [f(t[k] for t in towns) for f, k in ((min, "w"), (min, "s"), (max, "e"), (max, "n"))],
            "border": json.loads(own["border"]),
            "dashboards": row["dashboards"],
            "modules": row["modules"],
            "emblem": emblem,
        }
    )


@router.get(
    "/{slug}/emblem",
    summary="The emblem of a portal",
    response_class=Response,
    responses={200: {"content": {"image/svg+xml": {}, "image/png": {}}, "description": "The picture."}},
)
def emblem(slug: Named, db: Database, access: Caller) -> Response:
    """A picture, to be shown as an image only. No such portal, one the caller may not open, and one without an emblem
    give the same answer."""
    found = queries.emblem(db.conn, access, slug)
    if found is None:
        raise not_found("page")
    return Response(found[0], media_type=found[1], headers=STILL)


@router.get("/{slug}/sensors", response_model=models.OrgSensors, summary="Whether the sensors of a municipality work")
def org_sensors(
    slug: Named,
    request: Request,
    db: Database,
    access: Caller,
    lang: Lang,
    area: Annotated[Literal["own", "around"], Query(description="`around`: also in the neighbours.")] = "own",
) -> Response:
    """Every station there with its measurements, of the sources the caller may see: the last value, how often values
    usually come, since when there are none, and how much of the last 30 days came. Left out is what sent
    nothing for more than a year."""
    row = _found(db, access, slug)
    towns = [row["municipality_id"], *(row["neighbour_ids"] if area == "around" else [])]
    now = dt.datetime.now(dt.UTC)
    today = now.astimezone(ZONE).date()
    rows = queries.sensors(db.conn, access, towns, today - dt.timedelta(days=sensors.DAYS))
    sources = sorted({r["source_id"] for r in rows})
    alerts: dict[int, list[dict[str, Any]]] = {}
    # members see the alerts on data of their own municipality; those of others are the operators', as in /alerts
    operator = access.has_scope("ops")
    for a in alert_queries.alerts(
        db.conn,
        access,
        classes=["data", "values"],
        municipalities=towns if operator else towns[:1],
        on_data=True,
        limit=alert_queries.MOST,
    ):
        alerts.setdefault(a["series_id"], []).append(
            {**{k: a[k] for k in ("alert_id", "rule", "level", "opened_at")}, "title": notify.title(a, lang)}
        )
    found = sensors.stations(rows, queries.delays(db.conn, sources, now), alerts, now, today, lang)
    states = [s["state"] for s in found]
    return _send(
        {
            "at": now,
            "area": area,
            "totals": {
                "stations": len(found),
                **{s: states.count(s) for s in ("works", "partly", "late", "silent", "off")},
            },
            "alerts_shown": operator or area == "own",
            "stations": found,
            "attribution": credits(request, db, sources),
        }
    )
