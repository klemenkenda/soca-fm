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
        WHERE {access.clause("s.access_class", "s.source_id", "s.entity_id")}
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
                AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
              GROUP BY 1, 2) x
        WHERE x.mae > 0 AND x.mae_ref > 0
        GROUP BY 1 ORDER BY 1
    """
    return _rows(conn, query, {"group": group, "model": model})


def live_skill(conn: Conn, shown: dict[str, str], since: dt.date, days: int) -> dict[str, float]:
    """{group: skill of the live forecasts of its shown model against the reference} over the days of issue from
    ``since`` on, all lead times together: 1 minus the geometric mean of the errors' ratio over the series.
    Groups with scores of fewer than ``days`` days are left out. For the system itself: no access check."""
    query = """
        WITH g AS (SELECT * FROM unnest(%(groups)s::text[], %(models)s::text[]) AS x(name, model)),
        f AS (SELECT g.name, f.series_id, f.issue_date, f.n, f.mae, f.mae_ref
              FROM g JOIN model m ON m.name = g.model
              JOIN forecast_score f ON f.model_id = m.model_id AND f.target_group = g.name
              WHERE f.origin = 'live' AND f.n > 0 AND f.issue_date >= %(since)s),
        s AS (SELECT name, series_id, sum(mae * n) AS err, sum(mae_ref * n) AS ref FROM f GROUP BY 1, 2)
        SELECT name, 1 - exp(avg(ln(err / ref))) AS skill FROM s
        WHERE err > 0 AND ref > 0
          AND name IN (SELECT name FROM f GROUP BY name HAVING count(DISTINCT issue_date) >= %(days)s)
        GROUP BY name
    """
    values = {"groups": list(shown), "models": list(shown.values()), "since": since, "days": days}
    return {r["name"]: float(r["skill"]) for r in _rows(conn, query, values)}


def typical_error(conn: Conn, access: Access, group: str, model: str) -> list[Row]:
    """Per quantity and lead time how far off the median forecast was in the back-tests, in the quantity's unit:
    the RMSE of every series, and of these the median, so that half of the places are better."""
    query = f"""
        SELECT q.code AS quantity, x.unit, x.lead_bucket, count(*) AS n_series,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY x.rmse) AS rmse
        FROM (SELECT f.series_id, s.quantity_id, s.unit, f.lead_bucket,
                     sqrt(sum(f.rmse * f.rmse * f.n) / sum(f.n)) AS rmse
              FROM forecast_score f JOIN model m USING (model_id) JOIN series s ON s.series_id = f.series_id
              WHERE f.target_group = %(group)s AND m.name = %(model)s AND f.origin = 'backtest' AND f.n > 0
                AND f.rmse IS NOT NULL AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
              GROUP BY 1, 2, 3, 4) x
        LEFT JOIN quantity q ON q.quantity_id = x.quantity_id
        GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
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
LATER_DAYS = (73,)  # that of the days 4 to 7, for a group that says a value a day


def accuracy(conn: Conn, access: Access, group: str, model: str, leads: tuple[int, ...] = FIRST_DAY) -> dict[int, Row]:
    """Per series how good the model was in the back-tests over these lead times: the first 24 hours of a forecast."""
    query = f"""
        SELECT x.*, 1 - x.mae / nullif(x.mae_ref, 0) AS skill,
               CASE WHEN q.code = ANY(%(no_percent)s) OR NOT x.y_mean > 0 THEN NULL ELSE x.mae / x.y_mean END AS share
        FROM (SELECT f.series_id, min(f.issue_date) AS first, max(f.issue_date) AS last, {_ERRORS}
              FROM forecast_score f JOIN model m USING (model_id)
              WHERE f.target_group = %(group)s AND m.name = %(model)s AND f.origin = 'backtest' AND f.n > 0
                AND f.lead_bucket = ANY(%(leads)s)
              GROUP BY f.series_id) x
        JOIN series s ON s.series_id = x.series_id LEFT JOIN quantity q ON q.quantity_id = s.quantity_id
        WHERE {access.clause("s.access_class", "s.source_id", "s.entity_id")}
    """
    values = {"group": group, "model": model, "leads": list(leads), "no_percent": list(NO_PERCENT)}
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
            AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}),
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
               coalesce((SELECT r.inputs->'groups'->%(group)s->'beside' ? s.series_id::text FROM forecast_run r WHERE r.run_id = %(run)s), false) AS local,
               l.ts AS measured_at,
               l.value AS measured, f.in_6h, f.in_24h, f.highest, f.highest_at, f.last, f.last_at,
               ST_X(ST_PointOnSurface(e.geom)) AS lon, ST_Y(ST_PointOnSurface(e.geom)) AS lat
        FROM series s
        JOIN (SELECT v.series_id,
                     (array_agg(v.value ORDER BY v.valid_ts) FILTER (WHERE v.valid_ts >= %(at)s + interval '6 hours'))[1]
                       AS in_6h,
                     (array_agg(v.value ORDER BY v.valid_ts) FILTER (WHERE v.valid_ts >= %(at)s + interval '24 hours'))[1]
                       AS in_24h,
                     max(v.value) FILTER (WHERE v.valid_ts > %(past)s) AS highest,
                     (array_agg(v.valid_ts ORDER BY v.value DESC NULLS LAST, v.valid_ts)
                       FILTER (WHERE v.valid_ts > %(past)s))[1] AS highest_at,
                     (array_agg(v.value ORDER BY v.valid_ts DESC) FILTER (WHERE v.valid_ts > %(past)s))[1] AS last,
                     max(v.valid_ts) FILTER (WHERE v.valid_ts > %(past)s) AS last_at
              FROM forecast_value v
              WHERE v.run_id = %(run)s AND v.q = 500 AND v.series_id = ANY(%(ids)s) AND v.valid_ts >= %(at)s - interval '1 day'
              GROUP BY v.series_id) f ON f.series_id = s.series_id
        LEFT JOIN entity e ON e.entity_id = s.entity_id AND {access.clause("e.access_class", place="e.entity_id")}
        LEFT JOIN quantity q ON q.quantity_id = s.quantity_id
        LEFT JOIN series_latest l ON l.series_id = s.series_id
        WHERE {access.clause("s.access_class", "s.source_id", "s.entity_id")}
        ORDER BY e.name, q.code, s.series_id
    """
    past = now - dt.timedelta(hours=1)
    params = {"run": run["run_id"], "at": run["issue_time"], "ids": ids, "past": past, "group": group}
    return run["issue_time"], _rows(conn, query, params)


CURVE_STEP_S = 3 * 3600
CURVE_BACK = dt.timedelta(days=7)
CURVE_N = 2 * int(CURVE_BACK.total_seconds()) // CURVE_STEP_S


def curves(
    conn: Conn, access: Access, group: str, model: str, ids: list[int], step: dt.timedelta = dt.timedelta(hours=1)
) -> tuple[dt.datetime | None, list[Row]]:
    """Two weeks per series around the newest run, in means of three hours: ``past`` is measured, from a
    week before the run up to now; ``p10``, ``p50`` and ``p90`` are its forecast, at most a week ahead.
    Each list starts at the same moment, which is returned; None where there is nothing. The mean of a whole
    day, which is labelled by the end of the day, is put in the middle of it, where it lies on the hours."""
    run = _newest(conn, group, model)
    if run is None:
        return None, []
    start = run["issue_time"].replace(minute=0, second=0, microsecond=0) - CURVE_BACK
    query = f"""
        WITH mine AS MATERIALIZED (
          SELECT s.series_id FROM series s
          WHERE s.series_id = ANY(%(ids)s) AND {access.clause("s.access_class", "s.source_id", "s.entity_id")}
        ), v AS (
          SELECT o.series_id, 0 AS q, o.ts, o.mean AS value FROM obs_1h o
          WHERE o.series_id = ANY(ARRAY(SELECT series_id FROM mine)) AND o.ts >= %(start)s AND o.ts < %(end)s
          UNION ALL
          SELECT f.series_id, f.q, f.valid_ts - %(half)s, f.value FROM forecast_value f JOIN mine USING (series_id)
          WHERE f.run_id = %(run)s AND f.q IN (100, 500, 900) AND f.valid_ts >= %(at)s AND f.valid_ts - %(half)s < %(end)s
        )
        SELECT series_id, q, floor(extract(epoch FROM ts - %(start)s) / %(step)s)::int AS k, avg(value) AS value
        FROM v WHERE value IS NOT NULL GROUP BY 1, 2, 3
    """
    args = {"ids": ids, "start": start, "end": start + 2 * CURVE_BACK, "run": run["run_id"], "at": run["issue_time"],
            "step": CURVE_STEP_S, "half": step / 2 if step >= dt.timedelta(days=1) else dt.timedelta(0)}  # fmt: skip
    names = {0: "past", 100: "p10", 500: "p50", 900: "p90"}
    out: dict[int, Row] = {}
    for r in _rows(conn, query, args):
        row = out.setdefault(
            r["series_id"], {"series_id": r["series_id"], **{n: [None] * CURVE_N for n in names.values()}}
        )
        row[names[r["q"]]][r["k"]] = float(f"{r['value']:.4g}")
    return start, [row for _, row in sorted(out.items()) if any(v is not None for v in row["p50"])]


__all__ = ["CURVE_STEP_S", "accuracy", "curves", "evaluation", "groups", "series", "skill", "typical_error"]


# quantity of a station -> the fields of ECMWF that say it, and how they become its value and unit
_WEATHER = {
    ("air_temperature", "Cel"): (["2t"], "max(v.value) - 273.15"),
    ("wind_speed", "m/s"): (["10u", "10v"], "sqrt(sum(v.value ^ 2))"),
}
WEATHER_KM = 25.0  # the grid has a point every 0.25 degrees; a station further from all of them lies outside it


def weather_ahead(conn: Conn, access: Access, series_id: int, ahead: dt.timedelta) -> Row | None:
    """For a measured temperature or wind that we do not forecast: ECMWF's newest run at the grid point
    nearest to the station, with the distance. As issued: not corrected for the station's height. It says what
    is at a moment, so extremes and values of a whole day do not get it."""
    seen = access.clause("s.access_class", "s.source_id", "s.entity_id")
    about = _rows(
        conn,
        f"""SELECT q.code, s.unit, ST_X(ST_PointOnSurface(e.geom)) AS lon, ST_Y(ST_PointOnSurface(e.geom)) AS lat
            FROM series s JOIN entity e USING (entity_id) JOIN quantity q ON q.quantity_id = s.quantity_id
            WHERE s.series_id = %(id)s AND s.kind = 'measured' AND e.geom IS NOT NULL
              AND s.statistic IN ('instant', 'mean') AND coalesce(s.period, '0') < interval '1 day'
              AND {seen} AND {access.clause("e.access_class", place="e.entity_id")}""",
        {"id": series_id},
    )
    if not about or (about[0]["code"], about[0]["unit"]) not in _WEATHER:
        return None
    fields, value = _WEATHER[about[0]["code"], about[0]["unit"]]
    found = _rows(
        conn,
        f"""
        WITH run AS (
          SELECT r.run_id, r.issue_time, m.version, m.kind FROM forecast_run r JOIN model m USING (model_id)
          WHERE m.name = 'ecmwf_opendata:ifs/0p25' AND r.scenario_run_id IS NULL AND r.status = 'done'
          ORDER BY r.issue_time DESC LIMIT 1),
        point AS (  -- where a grid point lies is in its key: ecmwf:<lat>_<lon>:<field>
          SELECT s.series_id, s.source_id, split_part(s.key, ':', 2) AS name
          FROM series s JOIN source so USING (source_id)
          WHERE so.name = 'ecmwf_opendata' AND s.variable = ANY(%(fields)s) AND {seen}
            AND s.key ~ '^ecmwf:-?[0-9.]+_-?[0-9.]+:'
            AND EXISTS (SELECT FROM forecast_value v, run WHERE v.series_id = s.series_id AND v.run_id = run.run_id
                        AND v.valid_ts >= run.issue_time)),
        nearest AS (
          SELECT name, source_id, ST_Distance(
                   ST_SetSRID(ST_MakePoint(split_part(name, '_', 2)::float, split_part(name, '_', 1)::float), 4326)::geography,
                   ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography) / 1000 AS km
          FROM point GROUP BY name, source_id HAVING count(*) = cardinality(%(fields)s) ORDER BY km LIMIT 1)
        SELECT run.issue_time, run.version, run.kind, n.km, n.source_id, v.valid_ts AS ts, {value} AS value
        FROM nearest n JOIN point p USING (name) CROSS JOIN run
        JOIN forecast_value v ON v.series_id = p.series_id AND v.run_id = run.run_id
             AND v.valid_ts BETWEEN run.issue_time AND run.issue_time + %(ahead)s
        WHERE n.km <= %(km)s
        GROUP BY run.issue_time, run.version, run.kind, n.km, n.source_id, v.valid_ts
        HAVING count(v.value) = cardinality(%(fields)s)
        ORDER BY v.valid_ts
        """,
        {"fields": fields, "lon": about[0]["lon"], "lat": about[0]["lat"], "ahead": ahead, "km": WEATHER_KM},
    )
    if len(found) < 2:
        return None
    first = found[0]
    return {
        "km": first["km"],
        "source_id": first["source_id"],
        "forecast": {
            "issue_time": first["issue_time"],
            "version": first["version"],
            "kind": first["kind"],
            "step": str(found[1]["ts"] - first["ts"]),
            "values": [{"ts": r["ts"], "p50": r["value"]} for r in found],
        },
    }
