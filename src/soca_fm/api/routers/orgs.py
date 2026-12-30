"""The portal of an organisation: a municipality with its neighbours, for its members (D-233).

Whoever may not open it gets the answer of a slug that nobody has. No answer here is kept in the shared cache: it goes
by what the caller may see, and membership is not a part of that."""

from __future__ import annotations

import base64
import datetime as dt
import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query
from starlette.requests import Request
from starlette.responses import Response

from soca_fm.completeness import ZONE
from soca_fm.infra import distributors
from soca_fm.registry.plain import words
from soca_fm.rules import notify
from soca_fm.store.queries import alerts as alert_queries
from soca_fm.store.queries import arrivals, exposure, registry
from soca_fm.store.queries import events as event_queries
from soca_fm.store.queries import orgs as queries

from .. import PREFIX, cache, models, sensors, uses
from ..access import Access
from ..deps import Caller, Database, Db, Lang, credits
from ..errors import Problem, not_found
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
            "neighbours": [{**n, "border": json.loads(t["border"])} for n, t in zip(names[1:], towns[1:], strict=True)],
            "bbox": [own["w"], own["s"], own["e"], own["n"]],
            "bbox_around": [f(t[k] for t in towns) for f, k in ((min, "w"), (min, "s"), (max, "e"), (max, "n"))],
            "border": json.loads(own["border"]),
            "dashboards": row["dashboards"],
            "boards": row["boards"],
            "modules": row["modules"],
            "emblem": emblem,
            "distributors": _distributors(db, access, [t["entity_id"] for t in towns]),
        }
    )


def _distributors(db: Db, access: Access, ids: list[int]) -> list[dict[str, Any]] | None:
    """The companies in these municipalities, and whether the caller has their power cuts here."""
    seen = queries.seen(db.conn, access, sorted(set(distributors.CUTS.values())))
    if "power_cuts" not in seen:
        return None
    codes = queries.codes(db.conn, access, ids)
    of = {i: distributors.companies().get(codes[i], ()) for i in ids if i in codes}
    return [
        {
            "company": company,
            "municipalities": (its := [i for i in ids if company in of.get(i, ())]),
            "part": [i for i in its if len(of[i]) > 1],
            "covered": distributors.CUTS.get(company) in seen,
        }
        for company in sorted({c for found in of.values() for c in found})
    ]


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


def _cursor(place: tuple[int, str, int]) -> str:
    return base64.urlsafe_b64encode(json.dumps(place).encode()).decode().rstrip("=")


def _place(cursor: str | None) -> tuple[int, str, int] | None:
    if cursor is None:
        return None
    try:
        rank, name, entity = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if type(rank) is int and type(name) is str and type(entity) is int:
            return rank, name, entity
    except (ValueError, TypeError):  # no base64, no text, no list of three
        pass
    raise Problem(400, "The cursor is not one this API gave out.")


@router.get("/{slug}/sensors", response_model=models.OrgSensors, summary="Whether the sensors of a municipality work")
def org_sensors(
    slug: Named,
    request: Request,
    db: Database,
    access: Caller,
    lang: Lang,
    area: Annotated[Literal["own", "around"], Query(description="`around`: also in the neighbours.")] = "own",
    state: Annotated[
        list[Literal["silent", "late", "partly", "works", "off"]] | None,
        Query(description="Only stations in this state; may be repeated. `totals` count all of them all the same."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=1000, description="Stations per page.")] = 1000,
    cursor: Annotated[str | None, Query(description="`next` of the page before; leave out for the first.")] = None,
) -> Response:
    """The stations there with their measurements, of the sources the caller may see: the last value, how often values
    usually come, since when there are none, and how much of the last 30 days came. Left out is what sent nothing for
    more than two years. Silent ones come first, then late, partly working, working and those that are off."""
    row = _found(db, access, slug)
    after = _place(cursor)
    towns = [row["municipality_id"], *(row["neighbour_ids"] if area == "around" else [])]
    now = dt.datetime.now(dt.UTC)
    today = now.astimezone(ZONE).date()
    rows = queries.sensors(db.conn, access, towns, today - dt.timedelta(days=sensors.DAYS))
    sources = {r["source_id"]: r["source"] for r in rows}
    alerts: dict[int, list[dict[str, Any]]] = {}
    # members see the alerts on data here; elsewhere they are the operators', as in /alerts
    for a in alert_queries.alerts(
        db.conn,
        access,
        classes=["data", "values"],
        municipalities=towns,
        on_data=True,
        limit=alert_queries.MOST,
    ):
        alerts.setdefault(a["series_id"], []).append(
            {**{k: a[k] for k in ("alert_id", "rule", "level", "opened_at")}, "title": notify.title(a, lang)}
        )
    found = sensors.stations(rows, queries.delays(db.conn, sources, now), alerts, now, today, lang)
    states = [s["state"] for s in found]
    shown, last = sensors.page(found, list(state or []), limit, after)
    return _send(
        {
            "at": now,
            "area": area,
            "totals": {
                "stations": len(found),
                **{s: states.count(s) for s in ("works", "partly", "late", "silent", "off")},
            },
            "alerts_shown": True,
            "stations": shown,
            "next": _cursor(last) if last else None,
            "attribution": credits(request, db, set(sources)),
        }
    )


OURS = "soca_rules"  # the events of our own rules: there is nobody to credit
# borders and settlements, roads, watercourses and flood zones, and what stands in the zones
MAPS = ("gurs_rpe", "gurs_kgi", *exposure.SOURCES["flood"])
TWO_YEARS = dt.timedelta(days=730)


@router.get("/{slug}/sources", response_model=models.OrgSources, summary="Whose the data of a portal are")
def org_sources(slug: Named, db: Database, access: Caller, lang: Lang) -> Response:
    """The sources that the caller may see and that measure something in the municipality or its neighbours, report
    events there or keep a register of what stands there; and those that the portal's pages draw from: official
    warnings, forecasts for places there, and the map. What stopped more than two years ago is left out. Those that
    measure in the municipality come first, then in the neighbours, then the others."""
    row = _found(db, access, slug)
    own = [row["municipality_id"]]
    towns = [*own, *row["neighbour_ids"]]
    now = dt.datetime.now(dt.UTC)
    conn = db.conn
    of: dict[int, dict[str, Any]] = {}

    def at(source: int) -> dict[str, Any]:
        new = {"measures": [], "reports": [], "own": set(), "all": set(), "n_events": 0, "n_objects": 0, "last": []}
        return of.setdefault(source, {**new, "used_for": []})

    for r in queries.measured(conn, access, towns):
        one = at(r["source_id"])
        one["measures"] += [titled(r, lang, "name")] if r["name_en"] else []
        one["all"] |= set(r["places"])
        one["last"].append(r["last_ts"])
    for r in queries.measured(conn, access, own):
        at(r["source_id"])["own"] |= set(r["places"])
    for r in event_queries.by_source(conn, access, towns, now - TWO_YEARS, now):
        one = at(r["source_id"])
        one["reports"].append(titled(r, lang, "name"))
        one["n_events"] += r["n"]
        one["last"].append(r["last_ts"])

    things = queries.registered(conn, access, towns)
    for name, source in registry.source_ids(conn, access, sorted(things)).items():
        at(source)["n_objects"] = things[name]
    official = {n for kind, ids in arrivals.of_events(conn, access).items() if kind.startswith("warning_") for n in ids}
    drawn = {"warnings": official, "map": set(registry.source_ids(conn, access, MAPS).values())}
    if "forecasts" in row["modules"]:
        drawn["forecasts"] = uses.of_forecasts(conn, access, registry.names(conn, access), towns)
    for use, sources in drawn.items():
        for source in sources:
            at(source)["used_for"].append(use)

    items = []
    for r in queries.terms(conn, access, sorted(of)):
        if r["name"] == OURS:
            continue
        one, said = of[r["source_id"]], words().get(r["name"], {})
        items.append(
            {
                **{k: v for k, v in r.items() if k != "source_id"},
                "title": said.get(f"name_{lang}") or r["title"],
                **{k: one[k] for k in ("measures", "reports", "n_events", "n_objects")},
                "n_places": len(one["own"]),
                "n_places_around": len(one["all"] - one["own"]),
                "last_ts": max((t for t in one["last"] if t), default=None),
                "used_for": sorted(one["used_for"]),
            }
        )
    items.sort(key=lambda i: (not i["n_places"], not i["n_places_around"], i["title"].casefold()))
    return _send({"items": items})
