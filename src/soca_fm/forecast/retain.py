"""What is kept of a stored run once it is old (plan 13 step 12; the owner's rule in D-057).

A run of ours stays whole for ``retention.full`` (targets.yaml). After that only the named
quantiles at the named lead times stay; the rest of its rows are deleted, and the run says so in
``forecast_run.inputs.thinned``. This is the one place where an issued forecast loses rows: what
stays is exactly what was issued, never a changed value. Scores are not touched.

Only runs made by ``forecast run`` are thinned (they name their groups in ``inputs.groups``):
providers' forecasts and scenario runs are left alone. A group that is no longer in targets.yaml
keeps its rows, and the run is looked at again the next day.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from . import dataset
from .targets import Targets, resolve

log = logging.getLogger("soca_fm.forecast.retain")

_OLD = """
SELECT r.run_id, r.issue_time, r.inputs->'groups' AS groups FROM forecast_run r
 WHERE r.scenario_run_id IS NULL AND r.inputs ? 'groups' AND NOT r.inputs ? 'thinned' AND r.issue_time < %s
 ORDER BY r.issue_time LIMIT %s
"""
_SERIES = "CREATE TEMP TABLE IF NOT EXISTS _thin (series_id integer PRIMARY KEY, back interval) ON COMMIT DELETE ROWS"
# the lead of a row: the end of its step (its own label plus `back`) after the step in which the run was issued
_DELETE = """
DELETE FROM forecast_value v USING _thin t
 WHERE v.run_id = %(run)s AND v.series_id = t.series_id
   AND NOT (v.q = ANY(%(q)s) AND (v.valid_ts + t.back) - %(base)s = ANY(%(leads)s))
"""
_COUNT = _DELETE.replace("DELETE FROM forecast_value v USING _thin t", "SELECT count(*) FROM forecast_value v, _thin t")
_MARK = "UPDATE forecast_run SET inputs = inputs || jsonb_build_object('thinned', %s::jsonb) WHERE run_id = %s"


def thin(
    conn: psycopg.Connection[Any], targets: Targets, now: Any = None, *, dry: bool = False, limit: int = 500
) -> dict[str, Any]:
    """Thin the runs that are older than ``retention.full``; at most ``limit`` runs in a call.

    Returns the runs looked at, the rows deleted (``dry``: that would be) and the groups nobody knows.
    """
    report: dict[str, Any] = {"runs": 0, "rows": 0, "unknown_groups": [], "dry": dry}
    keep = targets.retention
    if keep is None:
        return report
    clock = dataset.utc(now if now is not None else dt.datetime.now(dt.UTC))
    q = [round(x * 1000) for x in keep.quantiles]
    leads = [x.to_pytimedelta() for x in keep.leads]
    rule = {"quantiles": list(keep.quantiles), "leads": [str(x) for x in keep.leads], "at": clock.isoformat()}
    series: dict[str, list[tuple[int, dt.timedelta]]] = {}
    with conn.transaction():
        old = conn.execute(_OLD, [(clock - keep.full).to_pydatetime(), limit]).fetchall()
        conn.execute(_SERIES)
        for run_id, issue_time, groups in old:
            whole = True
            for name in groups:
                if name not in targets.groups:
                    whole = False
                    if name not in report["unknown_groups"]:
                        report["unknown_groups"].append(name)
                    continue
                g = targets.groups[name]
                if name not in series:
                    series[name] = [
                        (s.series_id, dataset.label_offset(s, g.step).to_pytimedelta()) for s in resolve(g, conn)
                    ]
                conn.execute("TRUNCATE _thin")
                with conn.cursor() as cur:
                    cur.executemany("INSERT INTO _thin VALUES (%s, %s)", series[name])
                args = {
                    "run": run_id,
                    "q": q,
                    "leads": leads,
                    "base": dataset.utc(issue_time).floor(g.step).to_pydatetime(),
                }
                if dry:
                    report["rows"] += conn.execute(_COUNT, args).fetchone()[0]  # type: ignore[index]
                else:
                    report["rows"] += conn.execute(_DELETE, args).rowcount
            if whole and not dry:
                conn.execute(_MARK, [Jsonb(rule), run_id])
            report["runs"] += 1
    if report["unknown_groups"]:
        log.warning("runs of groups that targets.yaml no longer has are kept whole: %s", report["unknown_groups"])
    return report
