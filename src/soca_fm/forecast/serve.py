"""What the API shows of the forecasts: for one series, the newest run of one model and how that
model has done on the series so far (plan 13 part G).

One model is shown for a series: the one its group names as ``shown`` in targets.yaml, unless the
caller asks for another. The evaluation is read from ``forecast_score`` and kept apart by origin:
``backtest`` (the model tried on history, scores kept by ``forecast backtest --keep-scores``) and
``live`` (the stored runs, scored every day).
"""

from __future__ import annotations

import datetime as dt
import threading
import time
from typing import Any

import pandas as pd
import psycopg

from soca_fm.store.existing import existing
from soca_fm.store.queries import forecasts as queries
from soca_fm.store.queries.access import Access

from . import score
from .targets import Group, Targets, load, resolve

BAND = (100, 500, 900)  # the quantiles a chart draws: the 10-90 % band and the median
_TTL_S = 900.0
_lock = threading.Lock()
_groups: tuple[float, dict[int, str]] = (0.0, {})


def membership(conn: psycopg.Connection[Any], targets: Targets | None = None) -> dict[int, str]:
    """{series: the enabled group that forecasts it}, read from the registry at most every quarter of an hour."""
    global _groups
    t = targets or load()
    with _lock:
        at, found = _groups
        if targets is not None or time.monotonic() - at > _TTL_S or not found:
            found = {}
            for g in t.groups.values():
                if g.enabled:
                    for s in resolve(g, conn):
                        found.setdefault(s.series_id, g.name)
            if targets is None:
                _groups = (time.monotonic(), found)
    return found


def group_of(conn: psycopg.Connection[Any], series_id: int, targets: Targets | None = None) -> str | None:
    """The enabled group that forecasts the series."""
    return membership(conn, targets).get(series_id)


def shown_model(group: Group, targets: Targets) -> str:
    return group.shown or targets.reference


JUDGED = dt.timedelta(days=30)  # the window over which the live forecasts are held against the reference
LEAST_DAYS = 7  # with scores of fewer days nothing is said: one odd day must not silence a group


def worse_than_reference(conn: psycopg.Connection[Any], targets: Targets, now: dt.datetime) -> dict[str, float]:
    """{group: its skill, below zero} of the groups whose shown model did worse on the live forecasts of the last
    30 days than the reference (plan 13 step 14). Such a group is flagged and opens no warnings (rules/engine.py)."""
    shown = {g.name: shown_model(g, targets) for g in targets.groups.values() if g.enabled}
    found = queries.live_skill(conn, shown, (now - JUDGED).date(), LEAST_DAYS)
    return {name: skill for name, skill in found.items() if skill < 0}


def groups(conn: psycopg.Connection[Any], access: Access, now: dt.datetime) -> list[dict[str, Any]]:
    """The groups that are forecast on a schedule, as far as the caller sees their series, each with its
    state: a run is late when it is an hour behind its schedule, broken after two more were missed; a group
    that runs on time and does worse than the reference needs attention."""
    t = load()
    members: dict[str, list[int]] = {}
    for series_id, name in membership(conn).items():
        members.setdefault(name, []).append(series_id)
    seen = {
        r["name"]: r for r in queries.groups(conn, access, members, {g: shown_model(t.groups[g], t) for g in members})
    }
    worse = worse_than_reference(conn, t, now)
    out = []
    for g in t.groups.values():
        if g.name not in seen:
            continue
        newest = seen[g.name]["newest"]
        due = g.slot(pd.Timestamp(now)).to_pydatetime()
        state = "ok"
        if newest is None or newest < due - 2 * g.every:
            state = "critical"
        elif newest < due and now - due > dt.timedelta(hours=1):
            state = "warning"
        reason = None if state == "ok" else "late"
        if state == "ok" and g.name in worse:
            state, reason = "warning", "worse"
        out.append(
            {
                "id": g.name,
                "state": state,
                "reason": reason,
                "last": newest,
                "every_s": g.every.total_seconds(),
                "title": g.title,
                "n_series": seen[g.name]["n_series"],
                "model": shown_model(g, t),
                "models": list(g.models),
                "reference": t.reference,
                "step_s": g.step.total_seconds(),
                "horizon_s": (g.step * g.horizon).total_seconds(),
                "series": members[g.name],
            }
        )
    return out


_RUNS = """
SELECT r.issue_time, r.created_at, r.inputs->'groups'->%(group)s AS i
  FROM forecast_run r JOIN model m USING (model_id)
 WHERE r.scenario_run_id IS NULL AND r.status = 'done' AND r.inputs->'groups' ? %(group)s AND m.name = %(model)s
 ORDER BY r.issue_time DESC LIMIT %(n)s
"""
RUNS_SHOWN = 8


def of_model(conn: psycopg.Connection[Any], access: Access, name: str, now: dt.datetime) -> dict[str, Any] | None:
    """What is known of a model: for every group that runs it and that the caller sees, how it is run, how
    good it was beside the other models of the group, and its newest runs. None: no such group."""
    t = load()
    kind = conn.execute(
        "SELECT version, kind FROM model WHERE name = %s ORDER BY model_id DESC LIMIT 1", [name]
    ).fetchone()
    mine = [g for g in groups(conn, access, now) if name in g["models"]]
    if kind is None or not mine:
        return None
    out = []
    for g in mine:
        c = t.groups[g["id"]]
        whole, quantities = queries.evaluation(conn, access, c.name, name, list(c.models))
        runs = []
        for issued, made, i in conn.execute(_RUNS, {"group": c.name, "model": name, "n": RUNS_SHOWN}):
            i = i if isinstance(i, dict) else {}
            cost = i.get("model") or {}
            runs.append(
                {
                    "issue_time": issued,
                    "made_at": i.get("started") or made,
                    "seconds": i.get("seconds"),
                    "device": cost.get("device"),
                    "values": i.get("rows"),
                }
            )
        out.append(
            {
                "id": c.name,
                "title": c.title,
                "shown": g["model"] == name,
                "state": g["state"],
                "n_series": g["n_series"],
                "step_s": c.step.total_seconds(),
                "horizon_s": g["horizon_s"],
                "context_s": (c.step * c.context).total_seconds(),
                "season_s": (c.step * c.season).total_seconds(),
                "every_s": g["every_s"],
                "weather": [f.name for f in c.covariates.fields] if c.covariates and _reads_weather(name) else [],
                "band_widened": bool(c.calibration.get(name)),
                "models": whole,
                "quantities": quantities,
                "runs": runs,
            }
        )
    return {"name": name, "version": kind[0], "kind": kind[1], "reference": t.reference, "groups": out}


def _reads_weather(name: str) -> bool:
    from .run import reads_weather

    return reads_weather([name])


_BESIDE = """
SELECT o.series_id FROM series s JOIN series o USING (entity_id, quantity_id)
 WHERE s.series_id = %(id)s AND o.series_id <> s.series_id AND o.series_id = ANY(%(members)s)
 ORDER BY o.series_id LIMIT 1
"""


def beside(conn: psycopg.Connection[Any], series_id: int) -> int | None:
    """For a series that no group forecasts: one of the same quantity at the same place that is forecast (the live
    feed of a well beside its hourly page). The caller asks whether the reader may see it."""
    row = conn.execute(_BESIDE, {"id": series_id, "members": list(membership(conn))}).fetchone()
    return int(row[0]) if row else None


_MODELS = """
SELECT DISTINCT m.name FROM forecast_score s JOIN model m USING (model_id) WHERE s.series_id = %(id)s
UNION
SELECT m.name FROM model m WHERE m.name = ANY(%(of_group)s)
ORDER BY 1
"""
_RUN = """
SELECT r.run_id, r.issue_time, m.name, m.version, m.kind, r.inputs->'groups'->%(group)s->'context'->>1 AS last_step,
       (r.inputs->'groups'->%(group)s->'stale_steps'->>%(key)s)::int AS stale,
       (r.inputs->'groups'->%(group)s->'part_of_step'->>%(key)s)::int AS readings,
       r.inputs->'groups'->%(group)s->'beside'->%(key)s AS beside
  FROM forecast_run r JOIN model m USING (model_id)
 WHERE r.scenario_run_id IS NULL AND r.status = 'done' AND r.inputs->'groups' ? %(group)s AND m.name = %(model)s
   AND NOT r.inputs ? 'thinned'
   AND EXISTS (SELECT 1 FROM forecast_value v WHERE v.run_id = r.run_id AND v.series_id = %(id)s)
 ORDER BY r.issue_time DESC LIMIT 1
"""
# The newest run of the model, whether or not it holds the series
_LEFT_OUT = """
SELECT r.issue_time, (r.inputs->'groups'->%(group)s->'left_out_known'->>%(key)s)::int AS known,
       (SELECT s.last_ts FROM series s WHERE s.series_id = %(id)s) AS last_ts
  FROM (SELECT r.issue_time, r.inputs FROM forecast_run r JOIN model m USING (model_id)
         WHERE r.scenario_run_id IS NULL AND r.status = 'done' AND r.inputs->'groups' ? %(group)s AND m.name = %(model)s
         ORDER BY r.issue_time DESC LIMIT 1) r
 WHERE r.inputs->'groups'->%(group)s->'left_out' @> to_jsonb(%(id)s::int)
"""
_VALUES = """
SELECT valid_ts, q, value FROM forecast_value
 WHERE run_id = %(run)s AND series_id = %(id)s AND q = ANY(%(q)s) ORDER BY valid_ts, q
"""
_SCORES = f"""
SELECT f.origin, f.lead_bucket, sum(f.n)::bigint AS n, sum(f.mae * f.n) / sum(f.n) AS mae,
       sqrt(sum(f.rmse ^ 2 * f.n) / sum(f.n)) AS rmse,
       {queries.R2} AS r2,
       sum(f.mae_ref * f.n) / sum(f.n) AS mae_reference, sum(f.coverage_80 * f.n) / sum(f.n) AS coverage_80,
       min(f.issue_date) AS first, max(f.issue_date) AS last, count(DISTINCT f.issue_date) AS days
  FROM forecast_score f JOIN model m USING (model_id)
 WHERE f.series_id = %(id)s AND m.name = %(model)s AND f.n > 0
 GROUP BY 1, 2 ORDER BY 1, 2
"""


def evaluation(conn: psycopg.Connection[Any], series_id: int, model: str) -> list[dict[str, Any]]:
    """Per origin: the period and, by lead time, the error of the median, the reference's error on
    the same forecasts, the skill (1 - error / reference's error) and how often the 10-90 % band held."""
    out: dict[str, dict[str, Any]] = {}
    for origin, bucket, n, mae, rmse, r2, ref, cover, first, last, days in conn.execute(
        _SCORES, {"id": series_id, "model": model}
    ):
        part = out.setdefault(origin, {"origin": origin, "first": first, "last": last, "days": 0, "leads": []})
        part["first"], part["last"] = min(part["first"], first), max(part["last"], last)
        part["days"] = max(part["days"], days)
        part["leads"].append(
            {
                "lead_bucket": bucket,
                "lead": score.LEAD_LABEL.get(bucket, str(bucket)),
                "n": n,
                "mae": mae,
                "rmse": rmse,
                "r2": r2,
                "mae_reference": ref,
                "skill": None if not ref else 1 - mae / ref,
                "coverage_80": cover,
            }
        )
    return [out[k] for k in sorted(out)]  # backtest, then live


# the name of the gauge only where everybody may see it
_GAUGE = f"""
SELECT e.name FROM series s JOIN source o USING (source_id) JOIN entity e ON e.entity_id = s.entity_id AND {existing("e")}
 WHERE s.series_id = %s AND 'public' = ALL (ARRAY[s.access_class, o.access_class, e.access_class])
"""


def _beside(conn: psycopg.Connection[Any], made: dict[str, Any] | None) -> dict[str, Any] | None:
    """How many hours of the start the gauge beside a sensor had to fill."""
    if made is None:
        return None
    name = conn.execute(_GAUGE, [made["gauge"]]).fetchone()
    return {"gauge": name[0] if name else None, "filled_hours": made["filled_hours"], "hours": made["hours"]}


def _start(last: str | None, stale: int | None, readings: int | None, group: Group) -> dict[str, Any] | None:
    """The step a forecast starts from: the newest one known when it was issued."""
    if last is None or stale is None:
        return None
    ts = dt.datetime.fromisoformat(last) - (stale + 1) * group.step.to_pytimedelta()
    return {"ts": ts, "behind": stale, "readings": readings}


def of_series(
    conn: psycopg.Connection[Any],
    series_id: int,
    model: str | None = None,
    targets: Targets | None = None,
    *,
    evaluated: bool = True,
) -> dict[str, Any]:
    """The forecast of a series as the API gives it. ``forecast`` is None when no group forecasts the
    series, or no run of the model holds it yet. Without ``evaluated`` the evaluation is left empty."""
    t = targets or load()
    group = group_of(conn, series_id, targets)
    body: dict[str, Any] = {
        "series_id": series_id,
        "group": group,
        "model": None,
        "models": [],
        "reference": t.reference,
        "forecast": None,
        "left_out": None,
        "evaluation": [],
    }
    if group is None:
        return body
    g = t.groups[group]
    name = model or g.shown or t.reference
    body["model"] = name
    body["models"] = [r[0] for r in conn.execute(_MODELS, {"id": series_id, "of_group": list(g.models)})]
    if name in g.trial:
        return body  # nothing is said of a model on trial
    ask = {"group": group, "model": name, "id": series_id, "key": str(series_id)}
    out = conn.execute(_LEFT_OUT, ask).fetchone()
    if out is not None:
        short = out[1] is not None and out[1] < g.min_context
        body["left_out"] = {"issue_time": out[0], "last_ts": out[2], "step": str(g.step),
                            "known": out[1] if short else None, "needed": g.min_context if short else None}  # fmt: skip
    run = conn.execute(_RUN, ask).fetchone()
    if run is not None:
        steps: dict[Any, dict[str, Any]] = {}
        for ts, q, value in conn.execute(_VALUES, {"run": run[0], "id": series_id, "q": list(BAND)}):
            steps.setdefault(ts, {"ts": ts})[{100: "p10", 500: "p50", 900: "p90"}[q]] = value
        body["forecast"] = {
            "issue_time": run[1],
            "version": run[3],
            "kind": run[4],
            "step": str(g.step),
            "start": _start(run[5], run[6], run[7], g),
            "beside": _beside(conn, run[8]),
            "values": list(steps.values()),
        }
    if evaluated:
        body["evaluation"] = evaluation(conn, series_id, name)
    return body
