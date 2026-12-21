"""Forecasts by group: how fresh, how good, and what they say, of the series the caller may see.

Which series belong to a group is decided by ``forecast/targets.yaml``; it comes in as an argument.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .access import Access

Conn = psycopg.Connection[Any]
Row = dict[str, Any]


def _rows(conn: Conn, query: str, params: Row) -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def groups(conn: Conn, access: Access, members: dict[str, list[int]], shown: dict[str, str]) -> list[Row]:
    """Per group the caller sees a series of: how many the newest run of the model shown for it holds,
    and when that run was issued."""
    pairs = [(g, shown[g], i) for g, ids in members.items() for i in ids]
    query = f"""
        WITH g AS (SELECT * FROM unnest(%(names)s::text[], %(models)s::text[], %(ids)s::int[]) AS x(name, model, series_id)),
        newest AS (
          SELECT n.name, r.run_id, r.issue_time
          FROM (SELECT DISTINCT name, model FROM g) n
          LEFT JOIN LATERAL (
            SELECT r.run_id, r.issue_time FROM forecast_run r JOIN model m USING (model_id)
            WHERE r.scenario_run_id IS NULL AND r.status = 'done' AND m.name = n.model AND r.inputs->'groups' ? n.name
            ORDER BY r.issue_time DESC LIMIT 1) r ON true)
        SELECT g.name, newest.issue_time AS newest,
               count(*) FILTER (WHERE EXISTS (
                 SELECT FROM forecast_value v WHERE v.run_id = newest.run_id AND v.series_id = g.series_id
                   AND v.valid_ts >= newest.issue_time)) AS n_series
        FROM g JOIN newest USING (name)
        JOIN series s ON s.series_id = g.series_id
        WHERE {access.clause("s.access_class", "s.source_id")}
        GROUP BY g.name, newest.issue_time
    """
    values = {"names": [p[0] for p in pairs], "models": [p[1] for p in pairs], "ids": [p[2] for p in pairs]}
    return _rows(conn, query, values)


def skill(conn: Conn, access: Access, group: str, model: str) -> list[Row]:
    """By lead time, how much smaller the model's error was than the reference's in the back-tests:
    1 minus the geometric mean over the series, so that a big river does not outweigh a small one."""
    query = f"""
        SELECT x.lead_bucket, 1 - exp(avg(ln(x.mae / x.mae_ref))) AS skill, count(*) AS n_series
        FROM (SELECT f.lead_bucket, f.series_id, sum(f.mae * f.n) / sum(f.n) AS mae,
                     sum(f.mae_ref * f.n) / sum(f.n) AS mae_ref
              FROM forecast_score f JOIN model m USING (model_id) JOIN series s ON s.series_id = f.series_id
              WHERE f.target_group = %(group)s AND m.name = %(model)s AND f.origin = 'backtest' AND f.n > 0
                AND {access.clause("s.access_class", "s.source_id")}
              GROUP BY 1, 2) x
        WHERE x.mae > 0 AND x.mae_ref > 0
        GROUP BY 1 ORDER BY 1
    """
    return _rows(conn, query, {"group": group, "model": model})


# the pieces of an accuracy, from rows of forecast_score `f`: the error of the median, R2 against the mean of
# what was measured, and the error in percent of that mean. Rows without y_var have no R2, and neither has a
# series that hardly moves (spread below a thousandth of its size): there is nothing to explain, and what is
# left of the subtraction would give any number.
R2 = """
CASE WHEN sum((f.y_var + f.y_mean ^ 2) * f.n) - sum(f.y_mean * f.n) ^ 2
          / nullif(sum(f.n) FILTER (WHERE f.y_var IS NOT NULL), 0) > 1e-6 * sum((f.y_var + f.y_mean ^ 2) * f.n)
     THEN 1 - sum(f.rmse ^ 2 * f.n) FILTER (WHERE f.y_var IS NOT NULL)
          / (sum((f.y_var + f.y_mean ^ 2) * f.n) - sum(f.y_mean * f.n) ^ 2
             / nullif(sum(f.n) FILTER (WHERE f.y_var IS NOT NULL), 0)) END"""
_ERRORS = f"""
sum(f.n) AS n, sum(f.mae * f.n) / sum(f.n) AS mae, sqrt(sum(f.rmse ^ 2 * f.n) / sum(f.n)) AS rmse,
{R2} AS r2,
sum(f.y_mean * f.n) / nullif(sum(f.n) FILTER (WHERE f.y_var IS NOT NULL), 0) AS y_mean,
sum(f.mae_ref * f.n) / sum(f.n) AS mae_ref, sum(f.coverage_80 * f.n) / sum(f.n) AS coverage_80
"""
# quantities whose zero is a convention (the gauge's, that of Celsius): an error in percent of them says nothing
NO_PERCENT = ("water_level", "sea_level", "sea_temperature", "water_temperature", "air_temperature",
              "groundwater_level", "groundwater_level_rel_surface")  # fmt: skip
FIRST_DAY = (1, 7)  # the lead buckets of the first 24 hours


def accuracy(conn: Conn, access: Access, group: str, model: str) -> dict[int, Row]:
    """Per series how good the model was in the back-tests over the first 24 hours of a forecast."""
    query = f"""
        SELECT x.*, 1 - x.mae / nullif(x.mae_ref, 0) AS skill,
               CASE WHEN q.code = ANY(%(no_percent)s) OR NOT x.y_mean > 0 THEN NULL ELSE x.mae / x.y_mean END AS share
        FROM (SELECT f.series_id, min(f.issue_date) AS first, max(f.issue_date) AS last, {_ERRORS}
              FROM forecast_score f JOIN model m USING (model_id)
              WHERE f.target_group = %(group)s AND m.name = %(model)s AND f.origin = 'backtest' AND f.n > 0
                AND f.lead_bucket = ANY(%(leads)s)
              GROUP BY f.series_id) x
        JOIN series s ON s.series_id = x.series_id LEFT JOIN quantity q ON q.quantity_id = s.quantity_id
        WHERE {access.clause("s.access_class", "s.source_id")}
    """
    values = {"group": group, "model": model, "leads": list(FIRST_DAY), "no_percent": list(NO_PERCENT)}
    keep = ("n", "first", "last", "mae", "rmse", "r2", "share", "skill")
    return {r["series_id"]: {k: r[k] for k in keep} for r in _rows(conn, query, values)}


def evaluation(conn: Conn, access: Access, group: str, model: str, models: list[str]) -> tuple[list[Row], list[Row]]:
    """The back-tests of a group's models beside each other, per lead time over all series, and those of
    ``model`` per quantity with the errors in its unit. Beside each other only on the forecasts that every
    model tried in the group made (the same series, day and lead time): one tried in a calm month alone and one
    tried in a flood too cannot be compared otherwise. By quantity on all that the model made. Every number is the median over the series, but the skill,
    which is 1 minus the geometric mean of the ratios (so that a big river does not decide it)."""
    query = f"""
        WITH f AS MATERIALIZED (
          SELECT m.name AS model, f.series_id, f.issue_date, f.lead_bucket, f.n, f.mae, f.rmse, f.y_mean, f.y_var,
                 f.mae_ref, f.coverage_80
          FROM forecast_score f JOIN model m USING (model_id) JOIN series s ON s.series_id = f.series_id
          WHERE f.target_group = %(group)s AND m.name = ANY(%(models)s) AND f.origin = 'backtest' AND f.n > 0
            AND {access.clause("s.access_class", "s.source_id")}),
        shared AS (
          SELECT series_id, issue_date, lead_bucket FROM f GROUP BY 1, 2, 3
          HAVING count(DISTINCT model) = (SELECT count(DISTINCT model) FROM f)),
        x AS (
          SELECT true AS whole, f.model, f.series_id, f.lead_bucket, min(f.issue_date) AS first, max(f.issue_date) AS last,
                 {_ERRORS}
          FROM f JOIN shared USING (series_id, issue_date, lead_bucket) GROUP BY f.model, f.series_id, f.lead_bucket
          UNION ALL
          SELECT false, f.model, f.series_id, f.lead_bucket, min(f.issue_date), max(f.issue_date), {_ERRORS}
          FROM f WHERE f.model = %(model)s GROUP BY f.model, f.series_id, f.lead_bucket)
        SELECT x.whole, x.model, CASE WHEN NOT x.whole THEN q.code END AS quantity, min(s.unit) AS unit, x.lead_bucket,
               count(*) AS n_series, sum(x.n)::bigint AS n, min(x.first) AS first, max(x.last) AS last,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY x.mae) AS mae,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY x.rmse) AS rmse,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY x.r2) AS r2,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY x.mae / x.y_mean)
                 FILTER (WHERE x.y_mean > 0 AND q.code <> ALL(%(no_percent)s)) AS share,
               1 - exp(avg(ln(x.mae / x.mae_ref)) FILTER (WHERE x.mae > 0 AND x.mae_ref > 0)) AS skill,
               sum(x.coverage_80 * x.n) / sum(x.n) AS coverage_80
        FROM x JOIN series s USING (series_id) LEFT JOIN quantity q ON q.quantity_id = s.quantity_id
        GROUP BY 1, 2, 3, x.lead_bucket
        ORDER BY 2, 3, x.lead_bucket
    """
    values = {"group": group, "model": model, "models": models, "no_percent": list(NO_PERCENT)}
    rows = _rows(conn, query, values)
    whole = [r for r in rows if r["whole"]]
    for r in rows:
        del r["whole"]
    for r in whole:  # errors of several quantities have no common unit
        for k in ("quantity", "unit", "mae", "rmse", "share"):
            del r[k]
    return whole, [r for r in rows if "quantity" in r]


def _newest(conn: Conn, group: str, model: str) -> Row | None:
    found = _rows(
        conn,
        """
        SELECT r.run_id, r.issue_time FROM forecast_run r JOIN model m USING (model_id)
        WHERE r.scenario_run_id IS NULL AND r.status = 'done' AND m.name = %(model)s AND r.inputs->'groups' ? %(group)s
        ORDER BY r.issue_time DESC LIMIT 1
        """,
        {"model": model, "group": group},
    )
    return found[0] if found else None


def series(
    conn: Conn, access: Access, group: str, model: str, ids: list[int], now: dt.datetime
) -> tuple[dt.datetime | None, list[Row]]:
    """When the newest run was issued and, per series in it, the newest measurement, the median in 6 and
    in 24 hours, and the highest value still ahead (the hour under way counts) with the time of it."""
    run = _newest(conn, group, model)
    if run is None:
        return None, []
    query = f"""
        SELECT s.series_id, s.source_id, e.name AS place, q.code AS quantity, NULLIF(NULLIF(s.meta ->> 'name', s.variable), s.statistic) AS name, s.unit,
               l.ts AS measured_at,
               l.value AS measured, f.in_6h, f.in_24h, f.highest, f.highest_at
        FROM series s
        JOIN (SELECT v.series_id,
                     (array_agg(v.value ORDER BY v.valid_ts) FILTER (WHERE v.valid_ts >= %(at)s + interval '6 hours'))[1]
                       AS in_6h,
                     (array_agg(v.value ORDER BY v.valid_ts) FILTER (WHERE v.valid_ts >= %(at)s + interval '24 hours'))[1]
                       AS in_24h,
                     max(v.value) FILTER (WHERE v.valid_ts > %(past)s) AS highest,
                     (array_agg(v.valid_ts ORDER BY v.value DESC NULLS LAST, v.valid_ts)
                       FILTER (WHERE v.valid_ts > %(past)s))[1] AS highest_at
              FROM forecast_value v
              WHERE v.run_id = %(run)s AND v.q = 500 AND v.series_id = ANY(%(ids)s) AND v.valid_ts >= %(at)s - interval '1 day'
              GROUP BY v.series_id) f ON f.series_id = s.series_id
        LEFT JOIN entity e ON e.entity_id = s.entity_id AND {access.clause("e.access_class")}
        LEFT JOIN quantity q ON q.quantity_id = s.quantity_id
        LEFT JOIN series_latest l ON l.series_id = s.series_id
        WHERE {access.clause("s.access_class", "s.source_id")}
        ORDER BY e.name, q.code, s.series_id
    """
    past = now - dt.timedelta(hours=1)
    params = {"run": run["run_id"], "at": run["issue_time"], "ids": ids, "past": past}
    return run["issue_time"], _rows(conn, query, params)


CURVE_STEP_S = 3 * 3600
CURVE_BACK = dt.timedelta(days=7)
CURVE_N = 2 * int(CURVE_BACK.total_seconds()) // CURVE_STEP_S


def curves(conn: Conn, access: Access, group: str, model: str, ids: list[int]) -> tuple[dt.datetime | None, list[Row]]:
    """Two weeks per series around the newest run, in means of three hours: ``past`` is measured, from a
    week before the run up to now; ``p10``, ``p50`` and ``p90`` are its forecast, at most a week ahead.
    Each list starts at the same moment, which is returned; None where there is nothing."""
    run = _newest(conn, group, model)
    if run is None:
        return None, []
    start = run["issue_time"].replace(minute=0, second=0, microsecond=0) - CURVE_BACK
    query = f"""
        WITH mine AS MATERIALIZED (
          SELECT s.series_id FROM series s
          WHERE s.series_id = ANY(%(ids)s) AND {access.clause("s.access_class", "s.source_id")}
        ), v AS (
          SELECT o.series_id, 0 AS q, o.ts, o.mean AS value FROM obs_1h o
          WHERE o.series_id = ANY(ARRAY(SELECT series_id FROM mine)) AND o.ts >= %(start)s AND o.ts < %(end)s
          UNION ALL
          SELECT f.series_id, f.q, f.valid_ts, f.value FROM forecast_value f JOIN mine USING (series_id)
          WHERE f.run_id = %(run)s AND f.q IN (100, 500, 900) AND f.valid_ts >= %(at)s AND f.valid_ts < %(end)s
        )
        SELECT series_id, q, floor(extract(epoch FROM ts - %(start)s) / %(step)s)::int AS k, avg(value) AS value
        FROM v WHERE value IS NOT NULL GROUP BY 1, 2, 3
    """
    args = {"ids": ids, "start": start, "end": start + 2 * CURVE_BACK, "run": run["run_id"], "at": run["issue_time"],
            "step": CURVE_STEP_S}  # fmt: skip
    names = {0: "past", 100: "p10", 500: "p50", 900: "p90"}
    out: dict[int, Row] = {}
    for r in _rows(conn, query, args):
        row = out.setdefault(
            r["series_id"], {"series_id": r["series_id"], **{n: [None] * CURVE_N for n in names.values()}}
        )
        row[names[r["q"]]][r["k"]] = float(f"{r['value']:.4g}")
    return start, [row for _, row in sorted(out.items()) if any(v is not None for v in row["p50"])]


__all__ = ["CURVE_STEP_S", "accuracy", "curves", "evaluation", "groups", "series", "skill"]
