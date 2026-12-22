"""Fits the forecast of the level of Lake Cerknica and tests it with ECMWF's own past forecasts (D-146).

    python scripts/fit_cerknica_level.py read > cerknica.csv        # where the store is; only reads
    uv run --no-project --with scikit-learn --with pandas --with psycopg[binary] --with pyarrow \
        python scripts/fit_cerknica_level.py fit cerknica.csv       # writes src/soca_fm/forecast/lake_level.npz

Test: fitted on 1990 to 2022, asked on every day of 2023 and 2024 that has a level and ECMWF's run of 00 UTC, with what
was known that morning. The band comes from these errors, widened until that of one year holds 9 of 10 values of the
other, whichever the year. Then the trees are fitted again on all years.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

RAIN = ("cds:era5land_ts:SI038:tp", "cds:era5land_ts:postojna:tp")  # the two points of ERA5-Land by the lake
# ECMWF's grid became finer in March 2024; the point nearest to the gauge on each
OLD, NEW = "ecmwf:45.60_14.40:tp", "ecmwf:45.75_14.25:tp"
LEVEL = "arso:hydro:surface:5680:water_level_cm:daily"
TESTED = 2023
MUCH = 20.0  # mm
LEVELS = np.array([0.01, 0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99])


def read() -> None:
    from soca_fm.auth import Access
    from soca_fm.store import db
    from soca_fm.store import read as store

    print("what,run,day,value")
    with db.connect() as conn:
        conn.execute("SET default_transaction_read_only = on")
        keys = [LEVEL, *RAIN, OLD, NEW]
        ids = dict(conn.execute("SELECT key, series_id FROM series WHERE key = ANY(%s)", [keys]).fetchall())
        for ts, v in conn.execute("SELECT ts, value FROM obs WHERE series_id = %s ORDER BY ts", [ids[LEVEL]]):
            print(f"level,,{ts:%Y-%m-%d},{v}")
        hours = [
            store.read_series([ids[k]], pd.Timestamp("1990-01-01", tz="UTC"), None, access=Access.system())
            for k in RAIN
        ]
        mm = sum(h.set_index("ts")["value"] for h in hours) / len(hours) * 1000
        for day, v in mm.groupby((mm.index - pd.Timedelta("1s")).floor("D")).sum().items():
            print(f"rain,,{day:%Y-%m-%d},{v:.3f}")
        for key in (OLD, NEW):
            rows = conn.execute(
                """SELECT r.issue_time AT TIME ZONE 'UTC', v.valid_ts AT TIME ZONE 'UTC', v.value
                     FROM forecast_value v JOIN forecast_run r USING (run_id) WHERE v.series_id = %s ORDER BY 1, 2""",
                [ids[key]],
            )
            for run, at, v in rows:
                if run.hour == 0 and at.hour == 0:
                    print(f"{key},{run:%Y-%m-%d},{at:%Y-%m-%d},{v * 1000:.3f}")


def fit(file: str) -> None:
    from sklearn.ensemble import HistGradientBoostingRegressor as Boosting

    from soca_fm.forecast import lake_level as lake

    d = pd.read_csv(file, parse_dates=["run", "day"])
    days = pd.date_range("1990-01-01", d.loc[d["what"] != "level", "day"].max())
    level = d[d["what"] == "level"].set_index("day")["value"].reindex(days)
    rain = d[d["what"] == "rain"].set_index("day")["value"].reindex(days).clip(lower=0)
    at = np.arange(lake.AHEAD)

    def issued(key: str) -> tuple[pd.DataFrame, float]:
        """mm by run and day ahead, and what ERA5-Land has for each of its mm in the first three days."""
        total = d[d["what"] == key].pivot(index="run", columns="day", values="value")
        rows = [np.diff(total.loc[r].reindex(pd.date_range(r, periods=lake.AHEAD + 1))) for r in total.index]
        runs = pd.DataFrame(rows, index=total.index).clip(lower=0)
        came = np.array([rain.reindex(r + pd.to_timedelta(at[:3], "D")).to_numpy() for r in runs.index])
        both = np.isfinite(came) & np.isfinite(runs.to_numpy()[:, :3])
        return runs, float(came[both].sum() / runs.to_numpy()[:, :3][both].sum())

    new, factor = issued(NEW)
    old, factor_old = issued(OLD)
    old = old[old.index < new.index[0]]
    ahead = pd.concat([old * factor_old, new * factor]).reindex(days).to_numpy()
    behind = pd.Series(ahead[:, 0], days).fillna(pd.Series(np.r_[np.nan, ahead[:-1, 1]], days)).fillna(rain)

    def past(s: pd.Series, n: int) -> Any:
        """The ``n`` days before each day."""
        return np.stack([s.shift(i).to_numpy() for i in range(n, 0, -1)], axis=1)

    levels, true_rain, year = past(level, 8), np.stack([rain.shift(-k).to_numpy() for k in at], 1), days.year.to_numpy()
    first = days.day_of_year.to_numpy()
    moved = np.stack([level.shift(-k).to_numpy() for k in at], 1) - levels[:, -1:]
    rain_behind = past(rain, lake.BACK)

    def grow(use: Any, rain_known: bool = True) -> Any:
        x, y = [], []
        for k in range(1, lake.AHEAD + 1):
            f = lake.features(levels, rain_behind, true_rain * rain_known, first, k)
            ok = use & np.isfinite(moved[:, k - 1]) & np.isfinite(f).all(1)
            x.append(f[ok])
            y.append(moved[ok, k - 1] / np.sqrt(k))
        model = Boosting(max_iter=250, learning_rate=0.08, max_leaf_nodes=12, min_samples_leaf=150,
                         l2_regularization=1, random_state=0)  # fmt: skip
        return model.fit(np.vstack(x), np.concatenate(y))

    def packed(model: Any, band: Any, version: str) -> dict[str, Any]:
        nodes = [p[0].nodes for p in model._predictors]
        roots = np.cumsum([0, *(len(n) for n in nodes[:-1])])
        n = np.concatenate(nodes)
        shift = np.repeat(roots, [len(x) for x in nodes])
        return {
            "start": float(np.ravel(model._baseline_prediction)[0]), "roots": roots.astype("i4"),
            "feature": np.where(n["is_leaf"], -1, n["feature_idx"]).astype("i2"),
            "threshold": n["num_threshold"].astype("f8"), "left": (n["left"] + shift).astype("i4"),
            "right": (n["right"] + shift).astype("i4"), "missing_left": n["missing_go_to_left"].astype(bool),
            "value": np.where(n["is_leaf"], n["value"], 0).astype("f4"), "rain_factor": factor, "levels": LEVELS,
            "band": band, "much": MUCH, "version": version,
        }  # fmt: skip

    none = np.zeros((2, lake.AHEAD, len(LEVELS)))
    asked = (year >= TESTED) & np.isfinite(levels[:, -1]) & np.isfinite(ahead).all(1) & np.isfinite(moved).any(1)
    tested = lake.Trees(**packed(grow(year < TESTED), none, "test"))
    said = tested.change(levels[asked], past(behind, lake.BACK)[asked], ahead[asked], first[asked])
    error, much = moved[asked] - said, np.cumsum(ahead[asked], 1) > MUCH

    def spread(use: Any) -> Any:
        out = none.copy()
        for side in (0, 1):
            for k in at:
                near = [j for j in (k - 1, k, k + 1) if 0 <= j < lake.AHEAD]
                e = [(error[:, j] * np.sqrt((k + 1) / (j + 1)))[use & (much[:, j] == side)] for j in near]
                out[side, k] = np.nanquantile(np.concatenate(e), LEVELS)
        return out

    y, seen = year[asked], np.isfinite(error)
    blind = lake.Trees(**packed(grow(year < TESTED, False), none, "test"))
    no_rain = moved[asked] - blind.change(levels[asked], past(behind, lake.BACK)[asked], ahead[asked] * 0, first[asked])
    summer = np.isin(days.month.to_numpy()[asked], range(5, 10))
    print("days asked", len(error), "rain factor", round(factor, 3), "before March 2024", round(factor_old, 3))
    for name, use in {"all": y > 0, "2023": y == 2023, "2024": y == 2024, "May to Sep": summer, "Oct to Apr": ~summer}.items():
        print(f"mean error in cm by day ahead, {name}, {use.sum()} days")
        for what, e in {"as on the last day": moved[asked], "rain ahead unknown": no_rain, "with ECMWF's rain": error}.items():
            print(f"   {what:20}", *(f"{v:5.1f}" for v in np.nanmean(np.abs(e[use]), 0)))

    def holds(a: int, wider: float) -> Any:
        b = spread(y != a)[much.astype(int), at[None, :]] * wider
        inside = (error >= b[..., 1]) & (error <= b[..., 7])
        return np.array([inside[(y == a) & seen[:, k], k].mean() for k in at])

    wider = next(w for w in np.arange(1, 2, 0.05) if all(holds(a, w).min() >= 0.9 for a in np.unique(y)))
    for a in np.unique(y):
        print(f"5-95 % band of the other year, {wider:.2f} times as wide, holds in {a}", *holds(a, wider).round(2))
    model = grow(year <= level.last_valid_index().year)
    out = packed(model, spread(np.ones(len(y), bool)) * wider, f"1990-{level.last_valid_index():%Y}")
    check = lake.features(levels, rain_behind, true_rain, first, 5)[200:2200]
    assert np.allclose(lake.Trees(**out).of(check), model.predict(check), atol=1e-4)
    np.savez_compressed(lake.FILE, **out)
    print(lake.FILE.name, f"{lake.FILE.stat().st_size / 1000:.0f} kB")


if __name__ == "__main__":
    read() if sys.argv[1] == "read" else fit(sys.argv[2])
