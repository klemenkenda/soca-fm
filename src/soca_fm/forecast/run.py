"""A forecast run: context, every model of the group, the store (plan 13 part D).

    run.predict(group, series, issue_time, reader=..., lags=..., targets=...)   # nothing is written
    run.issue(group, issue_time)                                                # ... and stored as issued

**As issued.** A row of ``forecast_run`` is one model at one issue time; the groups it has covered
are named in ``inputs.groups``. A group is written once for a model and an issue time, in one
transaction, and never again: running it twice changes nothing, and no value is ever overwritten
or deleted (D-005).

**Where the values stand.** ``forecast_value.valid_ts`` carries the time stamp the target series
itself would carry for that step: the start of the step where the series labels its periods by
their start, the end otherwise. A forecast therefore lies on its observations without a shift.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import time
from collections.abc import Sequence
from typing import Any

import numpy as np
import pandas as pd
import psycopg
from psycopg.types.json import Jsonb

from soca_fm import models
from soca_fm.models.base import QuantileForecast, SeriesInfo
from soca_fm.store import db

from . import beside, calibrate, dataset
from . import runoff as runoff_inputs
from . import weather as weather_inputs
from . import wells as wells_inputs
from .targets import Group, Targets, resolve

log = logging.getLogger(__name__)

COLUMNS = ["model", "series_id", "issue_time", "e", "q", "value"]


@dataclasses.dataclass
class Prediction:
    model: models.Forecaster
    forecast: QuantileForecast
    inputs: dict[str, Any]
    seconds: float


def tidy(fc: QuantileForecast, series: Sequence[SeriesInfo]) -> QuantileForecast:
    """What every model's answer goes through: inside the valid range, quantiles in order, all or nothing."""
    v = fc.values.copy()
    lo = np.array([-np.inf if s.valid_min is None else s.valid_min for s in series])[:, None, None]
    hi = np.array([np.inf if s.valid_max is None else s.valid_max for s in series])[:, None, None]
    v = np.sort(np.clip(v, lo, hi), axis=2)  # NaN sorts last: a cell with any NaN is caught below
    v[np.isnan(v).any(axis=2)] = np.nan
    return dataclasses.replace(fc, values=v)


def predict(
    group: Group,
    series: Sequence[SeriesInfo],
    issue_time: Any,
    *,
    reader: dataset.Reader,
    lags: dataset.Lags | None,
    targets: Targets,
    only: Sequence[str] | None = None,
    spare: Sequence[str] = (),
    weather: weather_inputs.Weather | None = None,
    oracle: bool = False,
    runoff: runoff_inputs.Runoff | None = None,
    wells: wells_inputs.Wells | None = None,
    base: Any = None,
) -> list[Prediction]:
    """The forecasts of every model of the group for one issue time. Series without enough
    context are left out for all models alike, so that the models are compared on the same cases.

    ``spare``: models that may fail (a GPU that is busy, a library that is not installed) without
    taking the others with them: the failure is logged and the model has no forecast for this issue
    time. A back-test names none, so that nothing is hidden there.

    ``weather``, ``runoff``, ``oracle``: the covariates of the group, see ``dataset.build_context``.
    ``wells``: what the groundwater models read (wells.py), cut at the same time as the other weather.
    ``base``: in place of the model that the named ones build on, its stored forecast (trial.py)."""
    if lags is None:
        reader = dataset.finished(reader, series, targets.unfinished)
    ctx = dataset.build_context(group, series, issue_time, reader=reader, lags=lags, weather=weather, oracle=oracle,
                                runoff=runoff)  # fmt: skip
    if wells is not None:
        cutoff = ctx.issue_time - lags.lag(wells_inputs.SOURCE) if lags is not None else ctx.issue_time
        ctx.wells = wells.at(ctx.issue_time, cutoff)
        ctx.inputs["wells"] = ctx.wells[1].info
    check(ctx.inputs, ctx.issue_time)
    ok = dataset.usable(ctx, group)
    kept = [s for s, k in zip(ctx.series, ok, strict=True) if k]
    inputs = {
        **ctx.inputs,
        "n_series": len(kept),
        "left_out": [s.series_id for s, k in zip(ctx.series, ok, strict=True) if not k],
        "left_out_known": {
            str(s.series_id): int(np.isfinite(y).sum()) - (str(s.series_id) in ctx.inputs.get("part_of_step", {}))
            for s, y, k in zip(ctx.series, ctx.y, ok, strict=True)
            if not k
        },
    }
    kept_ids = {str(s.series_id) for s in kept}
    for name in ("missing_share", "from_history", "stale_steps", "part_of_step", "beside"):
        if name in inputs:
            inputs[name] = {k: v for k, v in inputs[name].items() if k in kept_ids}
    ctx = dataclasses.replace(
        ctx,
        series=kept,
        y=ctx.y[ok],
        inputs=inputs,
        past_covariates={k: v[ok] for k, v in ctx.past_covariates.items()},
        future_covariates={k: v[ok] for k, v in ctx.future_covariates.items()},
    )
    out = []
    # `only` may name a model the group does not run yet: that is how one is back-tested before it goes live
    for name in only or group.models:
        model = models.load(name)
        if base is not None:
            model.base = base  # type: ignore[attr-defined]
        t = time.perf_counter()
        quantiles = list(targets.quantiles)
        if kept:
            try:
                fc = model.predict(ctx, group.horizon, quantiles)
            except Exception:
                if name not in spare:
                    raise
                log.exception("group %s, model %s: no forecast for %s", group.name, name, ctx.issue_time)
                continue
            fc = calibrate.widen(fc, group.calibration.get(name, {}), group.step)
            part = {int(i) for i in inputs.get("part_of_step", {})}
            fc = calibrate.widen(fc, group.calibration_part.get(name, {}), group.step, only=part)
            fc = tidy(beside.widen(fc, inputs.get("beside", {})), kept)
        else:
            fc = QuantileForecast([], ctx.future_index, quantiles, np.empty((0, group.horizon, len(quantiles))))
        cost = getattr(model, "stats", None)  # what the model says the forecast cost (time, GPU memory)
        own = {"model": cost} if cost else {}
        if group.calibration.get(name):
            own["calibration"] = {str(b): k for b, k in group.calibration[name].items()}
        if group.calibration_part.get(name) and inputs.get("part_of_step"):
            own["calibration_part"] = {str(b): k for b, k in group.calibration_part[name].items()}
        out.append(Prediction(model, fc, {**inputs, **own}, time.perf_counter() - t))
    return out


def reads_weather(names: Sequence[str]) -> bool:
    """Whether any of the models reads covariates: the weather is fetched only for those that do."""
    return any(getattr(models.load(name), "covariates", False) for name in names)


def reads_runoff(names: Sequence[str]) -> bool:
    """Whether any of the models reads the simulated flow: the catchments are run only for those that do."""
    return any(getattr(models.load(name), "runoff", False) for name in names)


def reads_stations(names: Sequence[str]) -> bool:
    """Whether any of the models reads the rain of the stations."""
    return any(getattr(models.load(name), "stations", False) for name in names)


def reads_wells(names: Sequence[str]) -> bool:
    """Whether any of the models reads the weather at the wells."""
    return any(getattr(models.load(name), "wells", False) for name in names)


def check(inputs: dict[str, Any], issue_time: pd.Timestamp) -> None:
    """Refuse a context whose covariates are from after its issue time unless it is labelled an oracle.

    The context builder guards itself; this reads what the context says it used, so that a context
    built in some other way is held to the same rule."""
    for what in ("covariates", "runoff", "wells"):
        cov = inputs.get(what)
        if not cov or cov.get("label") == "oracle":
            continue
        named = [cov["newest_run"]] if cov.get("newest_run") else []
        if what == "covariates":
            named = [*inputs.get("covariate_runs", []), *named]
        limit = min(issue_time, dataset.utc(cov["cutoff"])) if cov.get("cutoff") else None
        if cov.get("label") != "as_issued" or limit is None or any(dataset.utc(t) > limit for t in named):
            raise weather_inputs.Leak(f"{what} of {issue_time}: runs {named[-3:]} against a cutoff of {limit}")


def long_frame(model: str, issue_time: pd.Timestamp, fc: QuantileForecast) -> pd.DataFrame:
    """A forecast as rows: model, series_id, issue_time, e (the end of the step), q (x 1000), value."""
    n, h, nq = fc.values.shape
    frame = pd.DataFrame(
        {
            "series_id": np.repeat(np.asarray(fc.series_ids, dtype="int64"), h * nq),
            "e": np.tile(np.repeat(fc.index.to_numpy(), nq), n),
            "q": np.tile(np.round(np.asarray(fc.quantiles) * 1000).astype("int16"), n * h),
            "value": fc.values.reshape(-1),
        }
    )
    frame = frame[np.isfinite(frame["value"])]
    frame["e"] = pd.to_datetime(frame["e"], utc=True)
    frame.insert(0, "model", model)
    frame.insert(2, "issue_time", issue_time)
    return frame[COLUMNS].reset_index(drop=True)


# ------------------------------------------------------------------ the store
# the model as it is, or made: an upsert alone would use up a number of the smallint `model_id` at every forecast
_MODEL = """
WITH n (name, version, kind) AS (VALUES (%s::text, %s::text, %s::text)),
had AS (UPDATE model m SET kind = n.kind FROM n WHERE m.name = n.name AND m.version = n.version RETURNING m.model_id),
made AS (INSERT INTO model (name, version, kind) SELECT name, version, kind FROM n WHERE NOT EXISTS (SELECT FROM had)
         ON CONFLICT (name, version) DO UPDATE SET kind = EXCLUDED.kind RETURNING model_id)
SELECT model_id FROM had UNION ALL SELECT model_id FROM made
"""
_RUN = """
INSERT INTO forecast_run (model_id, issue_time, inputs) VALUES (%s, %s, '{}')
ON CONFLICT (model_id, issue_time, scenario_run_id) DO NOTHING
"""
_LOCK = """
SELECT run_id, inputs FROM forecast_run
 WHERE model_id = %s AND issue_time = %s AND scenario_run_id IS NULL FOR UPDATE
"""
_STAGE = """
CREATE TEMP TABLE IF NOT EXISTS _forecast (series_id integer, valid_ts timestamptz, q smallint, value double precision)
ON COMMIT DELETE ROWS
"""
_VALUES = """
INSERT INTO forecast_value (run_id, series_id, valid_ts, q, value)
SELECT %s, series_id, valid_ts, q, value FROM _forecast ORDER BY series_id, valid_ts, q
ON CONFLICT (series_id, valid_ts, run_id, q) DO NOTHING
"""
_GROUP = """
UPDATE forecast_run
   SET inputs = inputs || jsonb_build_object('groups', coalesce(inputs->'groups', '{}'::jsonb) || %s)
 WHERE run_id = %s
"""


def store(
    conn: psycopg.Connection[Any],
    group: Group,
    series: Sequence[SeriesInfo],
    issue_time: pd.Timestamp,
    p: Prediction,
) -> tuple[int, int] | None:
    """Write one model's forecast of a group as issued: (run_id, rows). None: it was issued before."""
    if any((p.inputs.get(w) or {}).get("label") == "oracle" for w in ("covariates", "runoff")):
        raise weather_inputs.Leak("a forecast made with the weather that came was never issued: it is not stored")
    check(p.inputs, issue_time)
    with conn.transaction():
        model_id = conn.execute(_MODEL, [p.model.name, p.model.version, p.model.kind]).fetchone()[0]  # type: ignore[index]
        when = issue_time.to_pydatetime()
        conn.execute(_RUN, [model_id, when])
        run_id, inputs = conn.execute(_LOCK, [model_id, when]).fetchone()  # type: ignore[misc]
        if group.name in (inputs or {}).get("groups", {}):
            return None
        frame = long_frame(p.model.name, issue_time, p.forecast)
        offset = {s.series_id: dataset.label_offset(s, group.step) for s in series}
        valid = frame["e"] - pd.to_timedelta(frame["series_id"].map(offset).to_numpy())
        conn.execute(_STAGE)
        conn.execute("TRUNCATE _forecast")  # the caller's transaction may still hold the rows of an earlier call
        rows = zip(
            frame["series_id"].tolist(),
            valid.dt.to_pydatetime(),
            frame["q"].tolist(),
            frame["value"].tolist(),
            strict=True,
        )
        db.copy_rows(conn, "_forecast", ["series_id", "valid_ts", "q", "value"], rows)
        n = conn.execute(_VALUES, [run_id]).rowcount
        conn.execute(_GROUP, [Jsonb({group.name: {**p.inputs, "rows": n, "seconds": round(p.seconds, 3)}}), run_id])
    return int(run_id), int(n)


def code() -> dict[str, Any]:
    from soca_fm.ingest.common import code_version

    v = code_version()
    return {k: v[k] for k in ("commit", "dirty") if k in v}


def issue(
    group: Group,
    targets: Targets,
    issue_time: Any = None,
    *,
    now: Any = None,
    conn: psycopg.Connection[Any] | None = None,
) -> dict[str, Any]:
    """Forecast a group and store it. Without ``issue_time``: for its newest scheduled issue time.

    An issue time older than one period of the schedule is no longer "now": the store has meanwhile
    received what was not known then, so the context is cut by the publication lags, and the run
    says so (``availability: lagged``).
    """
    clock = dataset.utc(now if now is not None else dt.datetime.now(dt.UTC))
    at = dataset.utc(issue_time) if issue_time is not None else group.slot(clock)
    if at > clock:
        raise ValueError(f"the issue time {at} is in the future")
    late = clock - at > group.every
    report: dict[str, Any] = {"group": group.name, "issue_time": at.isoformat(), "models": {}}
    with db.use(conn) as c:
        series = resolve(group, c)
        todo = [m for m in group.models if not issued(c, m, group.name, at)]
        if todo:
            t = time.perf_counter()
            weather = None
            if group.covariates and reads_weather(todo):
                try:
                    with c.transaction():  # fail here, not in the middle, and leave the connection usable
                        weather = weather_inputs.from_store(group.covariates, group.step, c)
                        weather.read(at.floor(group.step), at.floor(group.step))
                except Exception:  # the models that need no weather still run
                    log.exception("group %s: no weather inputs for %s", group.name, at)
                    weather = None
            runoff = None
            if group.runoff and reads_runoff(todo):
                try:
                    with c.transaction():
                        runoff = runoff_inputs.from_store(group.step * group.horizon, c, at)
                        runoff_inputs.flow(runoff, at - group.step * group.context, at, at)
                except Exception:
                    log.exception("group %s: no runoff inputs for %s", group.name, at)
                    runoff = None
            wells = None
            if group.wells and reads_wells(todo):
                try:
                    with c.transaction():
                        wells = wells_inputs.from_store(c, at)
                        wells.at(at)
                except Exception:
                    log.exception("group %s: no weather at the wells for %s", group.name, at)
                    wells = None
            predictions = predict(group, series, at, reader=dataset.store_reader(c), lags=targets if late else None,
                                  targets=targets, only=todo, weather=weather, runoff=runoff, wells=wells,
                                  spare=[m for m in todo if m != targets.reference])  # fmt: skip
            version = code()
            for p in predictions:
                p.inputs = {**p.inputs, "code": version, "started": clock.isoformat()}
                done = store(c, group, series, at, p)
                report["models"][p.model.name] = {"run_id": done[0], "rows": done[1]} if done else "issued before"
            for m in todo:
                report["models"].setdefault(m, "failed")
            report.update(series=len(series), forecast=predictions[0].inputs["n_series"] if predictions else 0,
                          seconds=round(time.perf_counter() - t, 2))  # fmt: skip
        for m in group.models:
            report["models"].setdefault(m, "issued before")
    return report


def issued(conn: psycopg.Connection[Any], model: str, group: str, issue_time: pd.Timestamp) -> bool:
    row = conn.execute(
        "SELECT 1 FROM forecast_run r JOIN model m USING (model_id) WHERE m.name = %s AND r.issue_time = %s "
        "AND r.scenario_run_id IS NULL AND r.inputs->'groups' ? %s",
        [model, issue_time.to_pydatetime(), group],
    ).fetchone()
    return row is not None
