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
) -> Result:
    """``keep_forecasts=False``: every issue time is scored as soon as it is forecast and its values are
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
    seen = score.truth(reader, series, group.step, issues[0].floor(group.step) + group.step, hi)
    frames: list[pd.DataFrame] = []
    scored: list[pd.DataFrame] = []
    forecast_series: list[int] = []
    seconds: dict[str, float] = {}
    for at in issues:
        predictions = run.predict(group, series, at, reader=reader, lags=targets, targets=targets, only=models)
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
        "rows_read": len(rows),
        "model_seconds": {k: round(v, 2) for k, v in seconds.items()},
        # by what each model's band would have had to be multiplied to hold 80 % (calibrate.py)
        "band_factor": calibrate.factors(pd.concat(scored, ignore_index=True)) if scored else {},
        "seconds": round(time.perf_counter() - began, 1),
        "code": run.code(),
    }
    return Result(group.name, summary, forecasts, table, score.skill(table) if len(table) else pd.DataFrame())


def markdown(result: Result) -> str:
    """The skill table as text, for a pull request or a decision."""
    s = result.summary
    lines = [
        f"Back-test of group `{s['group']}`: {s['issue_times']} issue times from {s['start']} to {s['end']}, "
        f"every {s['every']}; {s['series_forecast_min']} to {s['series_forecast_max']} of {s['series_selected']} series "
        f"forecast; horizon {s['horizon']} steps of {s['step']}. Skill is against `{s['reference']}`.",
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

    with conn.transaction():
        for name in sorted(set(result.scores["model"])):
            m = models.load(name)
            conn.execute(_MODEL, [m.name, m.version, m.kind])
        return score.write(conn, result.group, result.scores, origin="backtest")


def save(result: Result, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    if len(result.forecasts):
        result.forecasts.to_parquet(directory / "forecasts.parquet", index=False)
    result.scores.to_parquet(directory / "scores.parquet", index=False)
    result.skill.to_csv(directory / "skill.csv", index=False)
    (directory / "summary.json").write_text(json.dumps(result.summary, indent=1), encoding="utf-8")
    (directory / "skill.md").write_text(markdown(result) + "\n", encoding="utf-8")
    return directory
