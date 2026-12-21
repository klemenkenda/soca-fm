"""How good the forecasts were: scores against what happened, skill against the reference.

    cells  = score.cells(forecasts, truth, step)                 # one row per forecast value that came true
    table  = score.aggregate(cells, reference="seasonal_naive")  # the rows of forecast_score
    skill  = score.skill(table)                                  # per model and lead: against the reference

The same three functions score a back-test and the stored live forecasts (plan 13 steps 13 to 15).

**Matched cases only.** A model is compared with the reference on exactly the cells (series, issue
time, step) for which both gave a forecast and the observation exists. ``n`` counts those cells and
every metric of a row is made from them; ``n_all`` counts all cells the model forecast and that
were observed, so the difference shows what the comparison left out. Without this a model that
declines the hard cases would look better than one that answers them.

**Skill** is 1 minus the model's error over the reference's error. Series differ in size by orders
of magnitude (a brook and the Sava), so the ratio is formed per series and the ratios are joined by
the geometric mean (PROPOSAL §6). Positive: better than seasonal naive; zero: as good; negative: worse.

Metrics: ``mae`` and ``rmse`` of the median; ``pinball_avg``, the mean pinball loss over the stored
quantiles; ``crps_approx``, twice the pinball loss integrated over the quantile levels by the
trapezium rule (an approximation of the CRPS from the quantiles we keep: the tails beyond the
outermost quantiles are not seen); ``coverage_80``, the share of observations between the 10 % and
the 90 % quantile.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import psycopg

from soca_fm.store import db

from . import calibrate, dataset
from .targets import LEAD_BUCKETS as LEAD_BUCKETS  # the scores name the buckets too
from .targets import Group, Targets, lead_bucket, resolve

# First hour of each bucket. The last two are reached only by the daily groups on the archives.
LEAD_LABEL = {1: "1-6 h", 7: "7-24 h", 25: "25-48 h", 49: "49-72 h", 73: "4-7 d", 169: "8-30 d", 721: "31 d +"}
KEYS = ["model", "series_id", "issue_date", "lead_bucket"]
METRICS = ["n", "n_all", "mae", "rmse", "pinball_avg", "crps_approx", "coverage_80", "mae_ref", "pinball_ref"]
METRICS += ["y_mean", "y_var"]  # of the measured values in the ``n`` cells: for R2 and errors in percent


def crps_weights(levels: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    """Trapezium weights of the quantile levels on (0, 1), the loss taken as zero at both ends."""
    edges = np.concatenate([[0.0], levels, [1.0]])
    return np.asarray((edges[2:] - edges[:-2]) / 2)


def cells(forecasts: pd.DataFrame, truth: pd.DataFrame, step: pd.Timedelta) -> pd.DataFrame:
    """One row per (model, series, issue time, step) that has an observation.

    ``forecasts``: model, series_id, issue_time, e, q (x 1000), value. ``truth``: series_id, e, y.
    Gives abs_err and sq_err of the median, pinball, crps, in_80, stretch, the lead in hours and its bucket.
    """
    wide = forecasts.pivot_table(index=["model", "series_id", "issue_time", "e"], columns="q", values="value")
    wide = wide.dropna()  # a forecast is all its quantiles
    levels = wide.columns.to_numpy(dtype="float64") / 1000
    out = wide.reset_index()[["model", "series_id", "issue_time", "e"]].merge(truth, on=["series_id", "e"], how="inner")
    out = out[np.isfinite(out["y"])]
    q = wide.loc[pd.MultiIndex.from_frame(out[["model", "series_id", "issue_time", "e"]])].to_numpy()
    y = out["y"].to_numpy()[:, None]
    loss = np.maximum(levels * (y - q), (levels - 1) * (y - q))
    median = q[:, list(wide.columns).index(500)]
    out = out.assign(
        abs_err=np.abs(y[:, 0] - median),
        sq_err=(y[:, 0] - median) ** 2,
        pinball=loss.mean(axis=1),
        crps=2 * (loss * crps_weights(levels)).sum(axis=1),
        in_80=(
            (y[:, 0] >= q[:, list(wide.columns).index(100)]) & (y[:, 0] <= q[:, list(wide.columns).index(900)])
        ).astype(float),
        # how many half-widths of the 10-90 % band the value lay from the median (calibrate.py)
        stretch=calibrate.stretch(
            y[:, 0], q[:, list(wide.columns).index(100)], median, q[:, list(wide.columns).index(900)]
        ),
    )
    lead_h = (out["e"] - out["issue_time"].dt.floor(step)) / pd.Timedelta("1h")
    out["lead_h"] = lead_h
    out["lead_bucket"] = lead_bucket(np.ceil(lead_h.to_numpy() - 1e-9))
    out["issue_date"] = out["issue_time"].dt.tz_convert("UTC").dt.date
    return out.reset_index(drop=True)


def aggregate(cell: pd.DataFrame, reference: str) -> pd.DataFrame:
    """Cells to the rows of ``forecast_score``: per model, series, issue date and lead bucket."""
    on = ["series_id", "issue_time", "e"]
    ref = cell.loc[cell["model"] == reference, [*on, "abs_err", "pinball"]]
    ref = ref.rename(columns={"abs_err": "abs_ref", "pinball": "pinball_ref"})
    both = cell.merge(ref, on=on, how="left")
    both["matched"] = both["abs_ref"].notna()
    all_cells = both.groupby(KEYS, sort=True).size().rename("n_all")
    m = both[both["matched"]]
    g = m.groupby(KEYS, sort=True)
    out = pd.DataFrame(
        {
            "n": g.size(),
            "mae": g["abs_err"].mean(),
            "rmse": np.sqrt(g["sq_err"].mean()),
            "pinball_avg": g["pinball"].mean(),
            "crps_approx": g["crps"].mean(),
            "coverage_80": g["in_80"].mean(),
            "mae_ref": g["abs_ref"].mean(),
            "pinball_ref": g["pinball_ref"].mean(),
            "y_mean": g["y"].mean(),
            "y_var": g["y"].var(ddof=0),
        }
    )
    out = out.join(all_cells, how="outer")
    out["n"] = out["n"].fillna(0).astype("int64")
    return out.reset_index()[[*KEYS, *METRICS]]


def _geomean_ratio(num: pd.Series, den: pd.Series) -> tuple[float, int]:
    """Geometric mean of num/den over the series where both are above zero, and how many those are."""
    ok = (num > 0) & (den > 0)
    if not ok.any():
        return float("nan"), 0
    return float(np.exp(np.log(num[ok] / den[ok]).mean())), int(ok.sum())


def skill(table: pd.DataFrame, by: tuple[str, ...] = ("model", "lead_bucket")) -> pd.DataFrame:
    """Skill against the reference per model and lead bucket, over all issue dates of the table.

    Per series the errors are summed over the dates (weighted by their cells) for the model and
    for the reference; ``skill_mae`` and ``skill_pinball`` are 1 minus the geometric mean of the
    per-series ratios. ``coverage_80`` is over all matched cells.
    """
    t = table[table["n"] > 0].copy()
    for c in ("mae", "mae_ref", "pinball_avg", "pinball_ref", "crps_approx", "coverage_80"):
        t[c + "_sum"] = t[c] * t["n"]
    rows = []
    for key, part in t.groupby(list(by), sort=True):
        s = part.groupby("series_id")[["n", "mae_sum", "mae_ref_sum", "pinball_avg_sum", "pinball_ref_sum"]].sum()
        mae_ratio, used = _geomean_ratio(s["mae_sum"], s["mae_ref_sum"])
        pin_ratio, _ = _geomean_ratio(s["pinball_avg_sum"], s["pinball_ref_sum"])
        n = int(part["n"].sum())
        rows.append(
            {
                **dict(zip(by, key if isinstance(key, tuple) else (key,), strict=True)),
                "series": len(s),
                "series_in_skill": used,
                "n": n,
                "n_all": int(table.loc[part.index, "n_all"].sum()),
                "skill_mae": 1 - mae_ratio,
                "skill_pinball": 1 - pin_ratio,
                "coverage_80": float(part["coverage_80_sum"].sum() / n),
            }
        )
    return pd.DataFrame(rows)


def truth(
    reader: dataset.Reader, series: list[Any], step: pd.Timedelta, first: pd.Timestamp, last: pd.Timestamp
) -> pd.DataFrame:
    """What happened, on the grid, with everything the store knows today: series_id, e, y."""
    ends = pd.date_range(first, last, freq=step)
    rows = reader(dataset.all_ids(series), ends[0] - dataset.read_margin(series, step), ends[-1])
    y, _ = dataset.stitched(rows, series, step, ends)
    frame = pd.DataFrame(y.T, index=ends, columns=[s.series_id for s in series]).rename_axis("e")
    long = frame.reset_index().melt(id_vars="e", var_name="series_id", value_name="y").dropna(subset=["y"])
    long["series_id"] = long["series_id"].astype("int64")
    return long[["series_id", "e", "y"]].reset_index(drop=True)


# ------------------------------------------------------------------ the stored forecasts
_STORED = """
SELECT m.name AS model, v.series_id, r.issue_time, v.valid_ts, v.q, v.value
  FROM forecast_run r JOIN model m USING (model_id) JOIN forecast_value v USING (run_id)
 WHERE r.scenario_run_id IS NULL AND r.status = 'done' AND r.inputs->'groups' ? %(group)s
   AND NOT r.inputs ? 'thinned'  -- a thinned run (retain.py) has lost its quantiles: the scores it has stay as they are
   AND r.issue_time >= %(lo)s AND r.issue_time < %(hi)s AND v.series_id = ANY(%(ids)s) AND v.q > 0
"""
_UPSERT = """
INSERT INTO forecast_score AS s (model_id, series_id, issue_date, lead_bucket, origin, target_group, {metrics})
SELECT m.model_id, t.series_id, t.issue_date, t.lead_bucket, %(origin)s, %(group)s, {values}
  FROM _score t JOIN LATERAL (SELECT model_id FROM model WHERE name = t.model ORDER BY model_id DESC LIMIT 1) m ON true
ON CONFLICT (model_id, series_id, issue_date, lead_bucket, origin) DO UPDATE SET
  target_group = EXCLUDED.target_group, {sets}, scored_at = now()
"""


def stored(group: Group, targets: Targets, since: Any, until: Any, conn: psycopg.Connection[Any]) -> pd.DataFrame:
    """Score the stored forecasts of a group issued on the days ``since`` to ``until`` (whole UTC
    days, both included) and write the rows to ``forecast_score``. Days are scored again whenever
    asked: observations that arrive late are then counted."""
    lo, hi = dataset.utc(since).floor("D"), dataset.utc(until).floor("D") + pd.Timedelta("1D")
    series = resolve(group, conn)
    by_id = {s.series_id: s for s in series}
    fc = db.fetch_df(
        _STORED,
        {"group": group.name, "lo": lo.to_pydatetime(), "hi": hi.to_pydatetime(), "ids": list(by_id)},
        conn=conn,
    )
    if not len(fc):
        return pd.DataFrame(columns=[*KEYS, *METRICS])
    fc["issue_time"] = pd.to_datetime(fc["issue_time"], utc=True)
    offset = {i: dataset.label_offset(s, group.step) for i, s in by_id.items()}
    fc["e"] = pd.to_datetime(fc["valid_ts"], utc=True) + pd.to_timedelta(fc["series_id"].map(offset).to_numpy())
    fc["q"] = fc["q"].astype("int16")
    seen = truth(dataset.store_reader(conn), series, group.step, fc["e"].min(), fc["e"].max())
    table = aggregate(cells(fc, seen, group.step), targets.reference)
    write(conn, group.name, table)
    return table


def write(conn: psycopg.Connection[Any], group: str, table: pd.DataFrame, origin: str = "live") -> int:
    """Rows of ``forecast_score``. ``origin``: 'live' for stored runs, 'backtest' for a back-test's scores
    (migration 0016); the two are kept apart and never added together."""
    if not len(table):
        return 0
    columns = [*KEYS, *METRICS]
    with conn.transaction():
        conn.execute(
            "CREATE TEMP TABLE IF NOT EXISTS _score (model text, series_id integer, issue_date date, lead_bucket smallint, "
            "n integer, n_all integer, mae float8, rmse float8, pinball_avg float8, crps_approx float8, coverage_80 float8, "
            "mae_ref float8, pinball_ref float8, y_mean float8, y_var float8) ON COMMIT DELETE ROWS"
        )
        conn.execute("TRUNCATE _score")
        clean = table[columns].astype(object).where(table[columns].notna(), None)
        db.copy_rows(conn, "_score", columns, clean.itertuples(index=False, name=None))
        sql = _UPSERT.format(
            metrics=", ".join(METRICS),
            values=", ".join("t." + c for c in METRICS),
            sets=", ".join(f"{c} = EXCLUDED.{c}" for c in METRICS),
        )
        return int(conn.execute(sql, {"group": group, "origin": origin}).rowcount)


# ------------------------------------------------------------------ scores kept before y_mean and y_var
LAST_LEAD_H = {1: 6, 7: 24, 25: 48, 49: 72, 73: 168, 169: 720, 721: 2160}  # the last hour of each bucket
_BARE = """
SELECT DISTINCT series_id, issue_date, lead_bucket FROM forecast_score
 WHERE target_group = %(group)s AND series_id = ANY(%(ids)s) AND n > 0 AND y_var IS NULL
"""


def measured(group: Group, conn: psycopg.Connection[Any]) -> int:
    """Fill ``y_mean`` and ``y_var`` of the scores that have none, and say how many rows got them.

    The cells of those scores are gone, so the values are those measured in the hours that the
    forecasts of that day could reach in the bucket (issued at any time of the day, UTC), not only
    those compared. Scores made since carry the exact ones."""
    series = resolve(group, conn)
    bare = db.fetch_df(_BARE, {"group": group.name, "ids": [s.series_id for s in series]}, conn=conn)
    if not len(bare):
        return 0
    bare["day"] = pd.to_datetime(bare["issue_date"], utc=True)
    days = bare["day"].drop_duplicates().sort_values()
    done = 0
    # stretches of days without a long gap, at most a month each: what is read at once stays small
    parts = ((days.diff() > pd.Timedelta("7D")) | (days.dt.month != days.dt.month.shift())).cumsum()
    for _, some in days.groupby(parts):
        rows = bare[bare["day"].isin(some)]
        reach = pd.Timedelta(hours=24 + max(LAST_LEAD_H[b] for b in rows["lead_bucket"].unique()))
        seen = truth(dataset.store_reader(conn), series, group.step, some.min(), some.max() + reach)
        wide = seen.pivot(index="e", columns="series_id", values="y")
        out = []
        for (day, bucket), part in rows.groupby(["day", "lead_bucket"]):
            window = wide.loc[
                day + pd.Timedelta(hours=int(bucket)) : day + pd.Timedelta(hours=24 + LAST_LEAD_H[bucket])
            ]
            mean, var = window.mean(), window.var(ddof=0)
            for s in part["series_id"]:
                if s in mean.index and np.isfinite(mean[s]):
                    out.append((int(s), day.date(), int(bucket), float(mean[s]), float(var[s])))
        with conn.transaction():
            conn.execute(
                "CREATE TEMP TABLE IF NOT EXISTS _measured (series_id int, issue_date date, lead_bucket smallint, y_mean float8, "
                "y_var float8) ON COMMIT DELETE ROWS"
            )
            conn.execute("TRUNCATE _measured")  # the caller may have a transaction of its own around all parts
            db.copy_rows(conn, "_measured", ["series_id", "issue_date", "lead_bucket", "y_mean", "y_var"], out)
            done += conn.execute(
                "UPDATE forecast_score s SET y_mean = t.y_mean, y_var = t.y_var FROM _measured t "
                "WHERE s.series_id = t.series_id AND s.issue_date = t.issue_date AND s.lead_bucket = t.lead_bucket "
                "AND s.target_group = %s AND s.n > 0 AND s.y_var IS NULL",
                [group.name],
            ).rowcount
    return done
