"""What-if scenarios (plan 14): saved assumptions, their runs, the results with their limits.

Everything here needs a login. Results are computed by the service ``python -m soca_fm.scenarios
worker``, never in a request; the API only puts a run into the queue.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from starlette.responses import Response

from soca_fm import auth
from soca_fm.scenarios import INDICATORS, TYPES, BadSpec, closure, worker
from soca_fm.store.queries import scenarios as queries

from .. import cache, models
from ..access import Access
from ..deps import Database, Lang, Paging, credits, require_role, require_scope
from ..errors import Problem, not_found
from ..models.common import ERRORS, NOT_FOUND

LOGIN: dict[int | str, dict[str, Any]] = {
    401: {"model": models.Problem, "description": "Not logged in."},
    403: {"model": models.Problem, "description": "The caller may not do this."},
}
router = APIRouter(tags=["scenarios"], responses={**ERRORS, **LOGIN})

Reader = Annotated[Access, Depends(require_role("viewer"))]


def _writer(request: Request, access: Annotated[Access, Depends(require_scope("write:scenarios"))]) -> Access:
    """An analyst or above, with the proof that our own page sent the request; or a token with the scope."""
    if not auth.csrf_ok(request.method, request.headers, access):
        raise Problem(403, f"Send the header {auth.CSRF_HEADER}: {auth.CSRF_VALUE} with this request.")
    if not access.may_see(queries.ACCESS_CLASS):
        raise Problem(403, "You would not see the result yourself: scenarios are for people with internal data.")
    return access


Writer = Annotated[Access, Depends(_writer)]
ScenarioId = Annotated[int, Path(ge=1, le=2**53 - 1)]
RunId = Annotated[int, Path(ge=1, le=2**53 - 1)]


def _may_write(access: Access) -> bool:
    return access.has_scope("write:scenarios") and access.may_see(queries.ACCESS_CLASS)


def _send(payload: Any) -> Response:
    # never cached: it changes while a run is under way, and it says what the caller may do
    return Response(cache.dumps(payload), media_type=cache.JSON, headers={"Cache-Control": "no-store"})


def _run(row: dict[str, Any]) -> dict[str, Any]:
    return {**row, "summary": row["summary"] or None}


def _found_run(db: Database, access: Access, run_id: int) -> dict[str, Any]:
    row = queries.run(db.conn, access, run_id)
    if row is None:
        raise not_found("run")
    return _run(row)


def _finished_run(db: Database, access: Access, run_id: int) -> dict[str, Any]:
    row = _found_run(db, access, run_id)
    if row["status"] != "done":
        raise Problem(409, f"The run {run_id} has no results: it is {row['status']}.")
    return row


@router.get("/scenario-types", response_model=models.ScenarioKinds, summary="What can be computed")
def types(access: Reader, lang: Lang) -> Response:
    """The types of scenario, the schema of their assumptions and the indicators they give."""
    name = "name_sl" if lang == "sl" else "name_en"
    items = [
        {
            "code": t.code,
            "version": t.version,
            "name": getattr(t, name),
            "claim": t.claim,
            "experimental": t.experimental,
            "indicators": [
                {"code": i.code, "name": getattr(i, name), "unit": i.unit, "claim": i.claim, "additive": i.additive}
                for i in INDICATORS.values()
                if t.code in i.types
            ],
            "spec_schema": models.inlined(t.spec_model),
        }
        for t in TYPES.values()
    ]
    return _send({"items": items})


@router.get("/scenario-roads", response_model=models.ScenarioRoads, summary="Roads, bridges and tunnels by name")
def roads(
    request: Request,
    db: Database,
    access: Reader,
    q: Annotated[str, Query(min_length=2, max_length=80, description="Part of the name, or the number of a section.")],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Response:
    """What can be closed in a scenario of the type `road_closure`, the important roads first."""
    items = closure.find(db.conn, q, limit)
    for x in items:
        x.pop("class")
    return _send(
        {"items": items, "attribution": credits(request, db, queries.source_ids(db.conn, access, ["gurs_kgi"]))}
    )


@router.get(
    "/scenario-breaks", response_model=models.RoadBreaks, summary="State roads on which one break does the most"
)
def road_breaks(
    request: Request,
    db: Database,
    access: Reader,
    reading: Annotated[
        Literal["summer", "winter"], Query(description="`winter`: with the winter closures.")
    ] = "summer",
    facility: Literal["hospital", "fire_station"] = "hospital",
) -> Response:
    """A result of our model, not a warning: it does not say how likely a break is. Computed when the roads,
    the places or the winter closures change. For people with internal data."""
    found = queries.road_breaks(db.conn, reading, facility) if access.may_see(queries.ACCESS_CLASS) else None
    # the winter closures come from road events that not everybody may see
    if found is None or not queries.sees_all(db.conn, access, found[0]["inputs"]["sources"]):
        raise not_found("list of roads")
    run, rows = found
    about = run["inputs"]
    items: dict[str, list[dict[str, Any]]] = {"none": [], "longer": []}
    for r in rows:
        which, attrs = r.pop("list"), r.pop("attrs")
        items[which].append({**r, **attrs})
    return _send(
        {
            "computed_at": run["computed_at"],
            "reading": reading,
            "facility": facility,
            **items,
            **{k: about[k] for k in models.RoadBreaks.ABOUT},
            "no_way_before": about["no_way_before"].get(reading, {}).get(facility),
            "attribution": credits(request, db, queries.source_ids(db.conn, access, about["sources"])),
        }
    )


@router.get("/scenarios", response_model=models.ScenarioPage, summary="Saved scenarios, the newest first")
def scenarios(db: Database, access: Reader, page: Paging) -> Response:
    """Each with the state of its newest run."""
    rows, following = page.cut(
        queries.scenarios(db.conn, access, limit=page.limit + 1, after=page.after), "scenario_id"
    )  # fmt: skip
    return _send({"items": rows, "next": following, "may_create": _may_write(access)})


@router.post("/scenarios", response_model=models.Scenario, summary="Save a scenario")
def create(body: models.ScenarioNew, db: Database, access: Writer) -> Response:
    """Its assumptions are checked and kept; nothing is computed yet. A saved scenario is not changed any more:
    other assumptions are another scenario. It is seen by people with internal data."""
    try:
        TYPES[body.type].check(db.conn, body.spec)
    except BadSpec as e:
        raise Problem(422, str(e)) from None
    scenario_id = queries.create(
        db.conn,
        type_=body.type,
        title=body.title,
        description=body.description,
        spec=body.spec.model_dump(mode="json"),
        owner=access.login or f"user {access.user_id}",
    )
    auth.audit.write(db.conn, access, "scenario.create", f"scenario:{scenario_id}", {"type": body.type})
    made = queries.scenario(db.conn, access, scenario_id)
    assert made is not None
    return _send({**made, "may_run": True})


@router.get(
    "/scenarios/{scenario_id}",
    response_model=models.Scenario,
    summary="One scenario with its runs",
    responses=NOT_FOUND,
)
def scenario(scenario_id: ScenarioId, db: Database, access: Reader) -> Response:
    """The assumptions and the newest runs."""
    found = queries.scenario(db.conn, access, scenario_id)
    if found is None:
        raise not_found("scenario")
    return _send({**found, "may_run": _may_write(access)})


@router.post(
    "/scenarios/{scenario_id}/runs",
    response_model=models.ScenarioRun,
    summary="Run a scenario",
    responses={**NOT_FOUND, 409: {"model": models.Problem, "description": "It has a run under way."}},
)
def start(scenario_id: ScenarioId, db: Database, access: Writer, body: models.ScenarioRunNew | None = None) -> Response:
    """Puts a run into the queue and answers at once; ask for the run until its `status` is `done` or `failed`.
    Older runs stay."""
    if queries.scenario(db.conn, access, scenario_id) is None:
        raise not_found("scenario")
    now = dt.datetime.now(dt.UTC)
    base_time = body.base_time if body and body.base_time else now
    if base_time > now:
        raise Problem(422, "base_time is in the future.")
    try:
        run_id = worker.ask(db.conn, scenario_id, base_time)
    except worker.Busy:
        raise Problem(409, "This scenario has a run under way.") from None
    auth.audit.write(db.conn, access, "scenario.run", f"scenario_run:{run_id}", {"scenario_id": scenario_id})
    return _send(_found_run(db, access, run_id))


@router.get(
    "/scenario-runs/compare",
    response_model=models.ScenarioComparison,
    summary="Two runs beside each other",
    responses={**NOT_FOUND, 409: {"model": models.Problem, "description": "One of them has no results."}},
)
def compare(
    db: Database,
    access: Reader,
    a: Annotated[int, Query(ge=1, le=2**53 - 1, description="Id of a run.")],
    b: Annotated[int, Query(ge=1, le=2**53 - 1, description="Id of the run to hold against it.")],
) -> Response:
    """The totals of both and their differences, for two runs of one type."""
    runs = [_finished_run(db, access, i) for i in (a, b)]
    if runs[0]["type"] != runs[1]["type"]:
        raise Problem(422, "Only runs of the same type can be compared.")
    first, second = ({t["indicator"]: t for t in r["summary"]["headline"]} for r in runs)
    items = []
    for code, x in first.items():
        if (y := second.get(code)) is not None:
            told = x["value"] is not None and y["value"] is not None
            items.append(
                {
                    "indicator": code,
                    "unit": x["unit"],
                    "claim": x["claim"],
                    "a": x,
                    "b": y,
                    "difference": round(y["value"] - x["value"], 4) if told else None,
                }
            )
    return _send({"a": runs[0], "b": runs[1], "items": items})


@router.get(
    "/scenario-runs/{run_id}",
    response_model=models.ScenarioRun,
    summary="The state of a run, and its summary once it is done",
    responses=NOT_FOUND,
)
def run(run_id: RunId, db: Database, access: Reader) -> Response:
    """The summary holds the assumptions, the limits and the totals. Show the limits wherever a number is shown."""
    return _send(_found_run(db, access, run_id))


def _rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        attrs = dict(r["attrs"])
        ind = INDICATORS.get(r["indicator"])  # an indicator of an older version may be gone from the list
        out.append(
            {
                **{k: v for k, v in r.items() if k != "attrs"},
                "unit": ind.unit if ind else "",
                "claim": attrs.pop("claim"),
                "below": attrs.pop("below", None),
                "attrs": attrs,
            }
        )
    return out


def _line(text: Any) -> str:
    return " ".join(str(text).split())


def _csv(found: dict[str, Any], rows: list[dict[str, Any]], sources: list[dict[str, Any]], lang: str) -> bytes:
    """What the result may not be shown without comes first, in lines that begin with #."""
    s = found["summary"]
    out = io.StringIO()
    head = [
        f"scenario: {found['title']}",
        f"assumptions: {cache.dumps(s['assumptions']).decode()}",
        f"base_time: {s['base_time']}",
        f"method: {s['method']['type']} {s['method']['version']}{' (experimental)' if s['experimental'] else ''}",
        f"inputs: {cache.dumps(s['inputs']).decode()}",
        *(f"limit {x['code']}: {x[lang]}" for x in s["limits"]),
        *(f"excluded: {x['n']} {x['code']} {x.get('type', '')}" for x in s["excluded"]),
        *(f"source: {c['title']}, {c['attribution'] or ''}, {c['licence'] or ''}" for c in sources),
    ]
    out.writelines(f"# {_line(h)}\n" for h in head)
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["indicator", "unit", "claim", "entity_id", "entity", "value", "below", "attrs"])
    for r in rows:
        w.writerow(
            [
                *(r[k] for k in ("indicator", "unit", "claim", "entity_id", "entity", "value", "below")),
                cache.dumps(r["attrs"]).decode(),
            ]
        )
    return out.getvalue().encode("utf-8")


@router.get(
    "/scenario-runs/{run_id}/results",
    response_model=models.ScenarioResults,
    summary="The results of a run",
    responses={
        **NOT_FOUND,
        200: {
            "content": {
                "text/csv": {"schema": {"type": "string"}},
                "application/geo+json": {"schema": {"type": "object"}},
            }
        },
        409: {"model": models.Problem, "description": "The run is not done."},
    },
)
def results(
    run_id: RunId,
    request: Request,
    db: Database,
    access: Reader,
    lang: Lang,
    indicator: Annotated[str | None, Query(max_length=64, description="Only the rows of this indicator.")] = None,
    format: Annotated[
        Literal["json", "csv", "geojson"],
        Query(description="`geojson`: only the rows with a place, the facilities and a drawn outline."),
    ] = "json",
) -> Response:
    """Per municipality, and one row per facility, always with the run's assumptions and limits. In CSV these are the
    first lines, each beginning with `#`; in GeoJSON the member `run`. Taking a file is written into the audit log."""
    found = _finished_run(db, access, run_id)
    if indicator is not None and indicator not in INDICATORS:
        raise Problem(422, "There is no such indicator.")
    rows = _rows(queries.results(db.conn, access, run_id, indicator=indicator, with_geometry=format == "geojson"))
    named = found["summary"]["inputs"].get("sources", [])
    sources = credits(request, db, queries.source_ids(db.conn, access, named))
    if format == "json":
        return _send({"run": found, "items": rows, "attribution": sources})
    auth.audit.write(db.conn, access, "scenario.export", f"scenario_run:{run_id}", {"format": format})
    headers = {
        "Cache-Control": "no-store",
        "Content-Disposition": f'attachment; filename="scenario-run-{run_id}.{format}"',
    }
    if format == "csv":
        return Response(_csv(found, rows, sources, lang), media_type="text/csv; charset=utf-8", headers=headers)
    features = [{"type": "Feature", "geometry": r.pop("geometry"), "properties": r} for r in rows]
    collection = {"type": "FeatureCollection", "run": found, "attribution": sources, "features": features}
    return Response(cache.dumps(collection), media_type="application/geo+json", headers=headers)
