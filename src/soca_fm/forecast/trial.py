"""Models on trial: they forecast on real days beside the shown one, and no page says so (plan 21; D-173).

    python -m soca_fm.forecast trial

A group names them under ``trial`` in ``targets.yaml``, not among its ``models``: every list that a page or the
API gives is made of ``models``. They are scored with the others (``score.py`` scores whatever was issued).

A job of its own (``forecast_trial``) and never the worker: it makes only what the scheduled run has already
made, so it cannot hold that up. The model it builds on (``on``) is not run again: its stored forecast of the same
issue time is taken, and the weather runs the scheduled run could not have known are left out. So the two
differ in what is on trial and in nothing else, but for the readings of the gauges that arrived in between.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from typing import Any

import numpy as np
import pandas as pd
import psycopg

from soca_fm import models
from soca_fm.models.base import Context, QuantileForecast
from soca_fm.store import db

from . import dataset, run
from . import runoff as runoff_inputs
from .targets import Group, Targets, resolve

log = logging.getLogger("soca_fm.forecast.trial")
BACK = pd.Timedelta("1D")  # issue times older than this are not made up for

_BASE = """
SELECT r.run_id, r.inputs->'groups'->%(group)s->'runoff'->>'newest_run' AS newest
  FROM forecast_run r JOIN model m USING (model_id)
 WHERE m.name = %(model)s AND r.issue_time = %(at)s AND r.scenario_run_id IS NULL AND r.status = 'done'
   AND r.inputs->'groups' ? %(group)s
"""
_VALUES = "SELECT series_id, valid_ts, q, value FROM forecast_value WHERE run_id = %(run)s AND q > 0"


class Kept:
    """A forecast that was stored, in place of the model that made it."""

    def __init__(self, name: str, rows: pd.DataFrame):
        self.name, self.version, self.kind, self.rows = name, "kept", "kept", rows
        self.stats: dict[str, Any] = {"base": "stored"}

    def predict(self, ctx: Context, horizon: int, quantiles: list[float]) -> QuantileForecast:
        ids = [s.series_id for s in ctx.series]
        q = [round(x * 1000) for x in quantiles]
        wide = self.rows.assign(e=self.rows["e"].dt.tz_convert("UTC")).pivot(
            index=["series_id", "e"], columns="q", values="value"
        )
        index = pd.MultiIndex.from_product([ids, ctx.future_index[:horizon]])
        values = wide.reindex(index=index, columns=q).to_numpy(dtype="float64")
        return QuantileForecast(ids, ctx.future_index[:horizon], quantiles,
                                values.reshape(len(ids), horizon, len(q)))  # fmt: skip


def _one(group: Group, targets: Targets, name: str, at: pd.Timestamp, conn: psycopg.Connection[Any]) -> str:
    on = str(getattr(models.load(name), "on", group.shown))
    found = conn.execute(_BASE, {"group": group.name, "model": on, "at": at.to_pydatetime()}).fetchone()
    if found is None:
        return "waits"  # the scheduled run comes first
    series = resolve(group, conn)
    rows = db.fetch_df(_VALUES, {"run": found[0]}, conn=conn)
    offset = {s.series_id: dataset.label_offset(s, group.step) for s in series}
    rows = rows[rows["series_id"].isin(list(offset))]
    rows["e"] = pd.to_datetime(rows["valid_ts"], utc=True) + pd.to_timedelta(rows["series_id"].map(offset).to_numpy())
    runoff = runoff_inputs.from_store(group.step * group.horizon, conn, at, stations=run.reads_stations([name]))
    if found[1]:
        runoff.runs = [r for r in runoff.runs if r[0] <= dataset.utc(found[1])]
    p = run.predict(group, series, at, reader=dataset.store_reader(conn), lags=None, targets=targets, only=[name],
                    runoff=runoff, base=Kept(on, rows))[0]  # fmt: skip
    p.inputs = {**p.inputs, "code": run.code(), "started": dt.datetime.now(dt.UTC).isoformat(), "trial": True, "on": on}
    done = run.store(conn, group, series, at, p)
    return f"{done[1]} values" if done else "issued before"


def issue(targets: Targets, now: Any = None, conn: psycopg.Connection[Any] | None = None) -> dict[str, Any]:
    """Every model on trial, for the issue times of the last day it has not been run for. A failure stops only its own."""
    clock = dataset.utc(now if now is not None else dt.datetime.now(dt.UTC))
    report: dict[str, Any] = {"done": {}, "failed": 0}
    with db.use(conn) as c:
        for g in targets.groups.values():
            if not g.enabled or not g.trial:
                continue
            newest = g.slot(clock)
            for at in (newest - k * g.every for k in reversed(range(int(np.ceil(BACK / g.every))))):
                for name in g.trial:
                    if run.issued(c, name, g.name, at):
                        continue
                    t = time.perf_counter()
                    try:
                        with c.transaction():
                            said = _one(g, targets, name, at, c)
                    except Exception:
                        log.exception("group %s, %s on trial: no forecast for %s", g.name, name, at)
                        report["failed"] += 1
                        said = "failed"
                    report["done"][f"{name} {at:%Y-%m-%dT%H:%MZ}"] = f"{said}, {time.perf_counter() - t:.1f} s"
    return report
