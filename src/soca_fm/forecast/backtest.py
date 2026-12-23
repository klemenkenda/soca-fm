"""Back-test: the forecasts the system would have issued on past days, scored (plan 13 step 15).

    result = backtest.run(group, targets, "2026-11-01", "2026-12-01", every="24h", conn=conn)
    result.skill              # per model and lead bucket, against seasonal naive
    backtest.save(result, directory)

It is the live code with a past issue time: the same ``run.predict`` and the same scoring. Only
the context differs, as it must: a value counts as known from the end of its step plus the
publication lag of its source (``dataset.build_context``).

A back-test writes nothing to the database. Its forecasts were never issued, so they do not belong
in ``forecast_value``; they go to files, with the score table in the columns of ``forecast_score``.

Rolling origin: every issue time between ``start`` and ``end`` (both included), ``every`` apart,
at the group's offset past the hour. Nothing is fitted or tuned on the period, so there is nothing
to hold out; a model that learns from data must say in its file what it was trained on.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import time
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg

from . import calibrate, dataset, run, score
from . import runoff as runoff_inputs
from . import weather as weather_inputs
from . import wells as wells_inputs
from .targets import Group, Targets, resolve

log = logging.getLogger(__name__)


@dataclasses.dataclass
class Result:
    group: str
    summary: dict[str, Any]
    forecasts: pd.DataFrame  # model, series_id, issue_time, e, q, value
    scores: pd.DataFrame  # the columns of forecast_score
    skill: pd.DataFrame


def issue_times(group: Group, start: Any, end: Any, every: Any) -> list[pd.Timestamp]:
    first = dataset.utc(start).floor(group.step) + group.offset
    step = pd.Timedelta(every)
    if step <= pd.Timedelta(0):
        raise ValueError("every must be positive")
    out, t, last = [], first, dataset.utc(end)
    while t <= last:
        out.append(t)
        t += step
    return out


def run_backtest(
    group: Group,
    targets: Targets,
    start: Any,
    end: Any,
    *,
    every: Any = "24h",
    conn: psycopg.Connection[Any],
    models: list[str] | None = None,
    keep_forecasts: bool = True,
    oracle: bool = False,
) -> Result:
    """``oracle``: give the models the weather forecasts of later runs in place of those that were out
    at each issue time (weather.py). The result is labelled so and its scores cannot be kept.

    ``keep_forecasts=False``: every issue time is scored as soon as it is forecast and its values are
    let go, so that a year of a large group fits in memory; the result then has no forecasts."""
    began = time.perf_counter()
    issues = issue_times(group, start, end, every)
    if not issues:
        raise ValueError("no issue time between start and end")
    series = resolve(group, conn)
    span = group.step * group.context
    lo = issues[0].floor(group.step) - span - dataset.read_margin(series, group.step)
    hi = issues[-1].floor(group.step) + group.step * group.horizon
    rows = dataset.store_reader(conn)(dataset.all_ids(series), lo, hi)
    reader = dataset.frame_reader(rows)
    weather = None
    if group.covariates and (oracle or run.reads_weather(models or group.models)):
        weather = weather_inputs.loaded(group.covariates, group.step, conn, lo, hi)
    runoff = None
    if group.runoff and run.reads_runoff(models or group.models):
        runoff = runoff_inputs.loaded(group.step * group.horizon, conn, issues[0], issues[-1],
                                       stations=run.reads_stations(models or group.models))  # fmt: skip
    wells = None
    if group.wells and run.reads_wells(models or group.models):
        wells = wells_inputs.from_store(conn, issues[0], issues[-1])
    if oracle and weather is None and runoff is None:
        raise ValueError(f"group {group.name} names no covariates: there is nothing to be an oracle of")
    seen = score.truth(reader, series, group.step, issues[0].floor(group.step) + group.step, hi)
    frames: list[pd.DataFrame] = []
    scored: list[pd.DataFrame] = []
    forecast_series: list[int] = []
    seconds: dict[str, float] = {}
    for at in issues:
        predictions = run.predict(group, series, at, reader=reader, lags=targets, targets=targets, only=models,
                                  weather=weather, oracle=oracle, runoff=runoff, wells=wells)  # fmt: skip
        issued = [run.long_frame(p.model.name, at, p.forecast) for p in predictions]
        for p in predictions:
            seconds[p.model.name] = seconds.get(p.model.name, 0.0) + p.seconds
        now = pd.concat(issued, ignore_index=True) if issued else pd.DataFrame(columns=run.COLUMNS)
        if len(now):
            scored.append(score.cells(now, seen, group.step))
        if keep_forecasts:
            frames.append(now)
        forecast_series.append(predictions[0].inputs["n_series"] if predictions else 0)
    forecasts = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=run.COLUMNS)
    table = (
        score.aggregate(pd.concat(scored, ignore_index=True), targets.reference)
        if scored
        else pd.DataFrame(columns=[*score.KEYS, *score.METRICS])
    )
    summary = {
        "group": group.name,
        "start": issues[0].isoformat(),
        "end": issues[-1].isoformat(),
        "every": str(pd.Timedelta(every)),
        "issue_times": len(issues),
        "step": str(group.step),
        "horizon": group.horizon,
        "context": group.context,
        "series_selected": len(series),
        "series_forecast_min": min(forecast_series),
        "series_forecast_max": max(forecast_series),
        "with_history": sum(1 for s in series if s.history),
        "reference": targets.reference,
        "quantiles": list(targets.quantiles),
        "publication_lag": {
            src: str(targets.lag(src)) for src in sorted({x.source for s in series for x in (s, *s.history)})
        },
        "covariates": {
            "source": weather.covariates.source,
            "label": "oracle" if oracle else "as_issued",
            "fields": [f.name for f in weather.covariates.fields],
            "publication_lag": str(targets.lag(weather.covariates.source)),
        }
        if weather is not None
        else None,
        "runoff": {"label": "oracle" if oracle else "as_issued", "version": runoff.gauges.version}
        if runoff is not None
        else None,
        "rows_read": len(rows),
        "model_seconds": {k: round(v, 2) for k, v in seconds.items()},
        # by what each model's band would have had to be multiplied to hold 80 % (calibrate.py)
        "band_factor": calibrate.factors(pd.concat(scored, ignore_index=True)) if scored else {},
        "seconds": round(time.perf_counter() - began, 1),
        "code": run.code(),
    }
    return Result(group.name, summary, forecasts, table, score.skill(table) if len(table) else pd.DataFrame())


def _label(summary: dict[str, Any]) -> str | None:
    """``as_issued`` or ``oracle``; None where the models were given no forecast of the weather."""
    label = (summary.get("covariates") or summary.get("runoff") or {}).get("label")
    return str(label) if label else None


def markdown(result: Result) -> str:
    """The skill table as text, for a pull request or a decision."""
    s = result.summary
    lines = [
        f"Back-test of group `{s['group']}`: {s['issue_times']} issue times from {s['start']} to {s['end']}, "
        f"every {s['every']}; {s['series_forecast_min']} to {s['series_forecast_max']} of {s['series_selected']} series "
        f"forecast; horizon {s['horizon']} steps of {s['step']}. Skill is against `{s['reference']}`.",
        *(
            [
                "",
                "**Oracle:** the models were given the weather forecasts of later runs. Not a forecast anyone could have made.",
            ]
            if _label(s) == "oracle"
            else []
        ),
        "",
        "| model | lead | series | cells | skill (MAE) | skill (pinball) | coverage of 10-90 % |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in result.skill.itertuples():
        lines.append(
            f"| {r.model} | {score.LEAD_LABEL[int(r.lead_bucket)]} | {r.series} | {r.n} | "
            f"{r.skill_mae:+.3f} | {r.skill_pinball:+.3f} | {r.coverage_80:.1%} |"
        )
    return "\n".join(lines)


def keep_scores(conn: psycopg.Connection[Any], result: Result) -> int:
    """The scores of a back-test into ``forecast_score`` with origin 'backtest'; never its forecasts.

    A model that was never run live gets its row in ``model`` here. Scores of the same model, series,
    issue day and lead bucket from an earlier back-test are replaced.
    """
    from soca_fm import models

    from .run import _MODEL

    if _label(result.summary) == "oracle":
        raise weather_inputs.Leak("the scores of an oracle are not those of a forecast: they are not kept")
    with conn.transaction():
        for name in sorted(set(result.scores["model"])):
            m = models.load(name)
            conn.execute(_MODEL, [m.name, m.version, m.kind])
        return score.write(conn, result.group, result.scores, origin="backtest")


def against_oracle(honest: Result, oracle: Result, models: list[str], margin: float = 0.02) -> pd.DataFrame:
    """Per model and lead bucket: the error of a back-test over that of its oracle, and what looks wrong.

    A model that reads weather forecasts must do worse with those that were out at the time than
    with the weather of later runs, and the more so the longer the lead. ``suspect`` marks a
    bucket beyond the first six hours where it does not, by ``margin``: either the weather does not
    matter to the model there, or the back-test saw what it should not have. Both results must be
    of the same issue times; ``models`` are those that read covariates."""
    if _label(oracle.summary) != "oracle":
        raise ValueError("the second result must be the oracle")
    if _label(honest.summary) != "as_issued":
        raise ValueError("the first result must be a back-test with covariates as issued")

    def errors(result: Result) -> pd.Series:
        t = result.scores[result.scores["model"].isin(models) & (result.scores["n"] > 0)]
        total = (t["mae"] * t["n"]).groupby([t["model"], t["lead_bucket"]]).sum()
        return total / t.groupby(["model", "lead_bucket"])["n"].sum()

    out = pd.DataFrame({"mae": errors(honest), "mae_oracle": errors(oracle)}).dropna().reset_index()
    out["ratio"] = out["mae"] / out["mae_oracle"]
    out["suspect"] = (out["lead_bucket"] > 1) & (out["ratio"] < 1 + margin)
    return out


def save(result: Result, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    if len(result.forecasts):
        result.forecasts.to_parquet(directory / "forecasts.parquet", index=False)
    result.scores.to_parquet(directory / "scores.parquet", index=False)
    result.skill.to_csv(directory / "skill.csv", index=False)
    (directory / "summary.json").write_text(json.dumps(result.summary, indent=1), encoding="utf-8")
    (directory / "skill.md").write_text(markdown(result) + "\n", encoding="utf-8")
    return directory
