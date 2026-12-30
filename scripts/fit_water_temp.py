"""Fit the equations for the temperature of the Sora rivers and write them as JSON (D-234). Reads the store only.

    python scripts/fit_water_temp.py [--out src/soca_fm/forecast/water_temp.json]

Each issue is as the live one: the daily mean of the day before, and ECMWF's run of 00 UTC of the day. The errors that make the band
and the table are those of two months at a time that the fit had not seen, with six days left out on either side.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from soca_fm.forecast import targets, water_temp, weather
from soca_fm.models.base import SeriesInfo
from soca_fm.store import db

GAUGES = (4230, 4298, 4200)  # Zminec, Vester, Suha I
FIRST, LAST = pd.Timestamp("2023-01-20", tz="UTC"), pd.Timestamp("2024-12-31", tz="UTC")
LEVELS = [0.01, 0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99]
DAY = pd.Timedelta("1D")
RIDGE = 3.0
APART = 6 * DAY


def solve(x, y):
    mean, scale = x.mean(0), x.std(0) + 1e-9
    z = (x - mean) / scale
    w = np.linalg.solve(z.T @ z + RIDGE * np.eye(z.shape[1]), z.T @ (y - y.mean())) / scale
    return y.mean() - mean @ w, w


def cases(conn):
    """Per day ahead: the features, the change that came, and the day of each case (all gauges together)."""
    keys = [f"arso:hydro:surface:{g}:water_temp_c:daily" for g in GAUGES]
    rows = db.fetch_df(
        "SELECT s.series_id, s.key, o.ts, o.value FROM obs o JOIN series s USING (series_id) "
        "WHERE s.key = ANY(%(keys)s) AND o.ts >= %(lo)s AND o.ts <= %(hi)s",
        {"keys": keys, "lo": (FIRST - 3 * DAY).to_pydatetime(), "hi": LAST.to_pydatetime()},
        conn=conn,
    )
    water = rows.assign(ts=pd.to_datetime(rows["ts"], utc=True)).pivot(index="ts", columns="key", values="value")
    group = targets.load().group("water_temperature")
    where = db.fetch_df(
        "SELECT r.key, ST_Y(e.geom) AS lat, ST_X(e.geom) AS lon FROM series r JOIN entity e USING (entity_id) "
        "WHERE r.key = ANY(%(keys)s)",
        {"keys": keys},
        conn=conn,
    ).set_index("key")
    info = [SeriesInfo(i, k, "arso_hydro", lat=where.lat[k], lon=where.lon[k]) for i, k in enumerate(keys)]
    w = weather.loaded(group.covariates, DAY, conn, FIRST, LAST + 5 * DAY)
    out = {k: ([], [], []) for k in range(1, water_temp.AHEAD + 1)}
    for day in pd.date_range(FIRST, LAST, freq=DAY):
        index = pd.date_range(end=day, periods=2, freq=DAY)
        future = pd.date_range(day + DAY, periods=water_temp.AHEAD, freq=DAY)
        try:
            past, ahead, _ = weather.on_grid(w, info, index, future, issue=day + pd.Timedelta("8h"), cutoff=day)
        except ValueError:
            continue
        known = water.reindex(pd.date_range(day - 2 * DAY, periods=2 + water_temp.AHEAD, freq=DAY))[keys].to_numpy()
        before, last = known[0], known[1]
        for k, (x, y, t) in out.items():
            f = water_temp.features(last, before, past["air"][:, -1] - 273.15, ahead["air"] - 273.15,
                                    np.full(len(keys), day.day_of_year), k)  # fmt: skip
            change = known[1 + k] - last
            ok = np.isfinite(f).all(1) & np.isfinite(change)
            x.extend(f[ok])
            y.extend(change[ok])
            t.extend([day] * int(ok.sum()))
    return {k: (np.array(x), np.array(y), pd.DatetimeIndex(t)) for k, (x, y, t) in out.items()}


def fit(found):
    start, weights, band, table = [], [], [[], []], []
    for k, (x, y, t) in found.items():
        block = (t.year * 12 + t.month) // 2
        guess = np.full(len(y), np.nan)
        for b in np.unique(block):
            test = block == b
            train = (t < t[test].min() - APART) | (t > t[test].max() + APART)
            a, w = solve(x[train], y[train])
            guess[test] = a + x[test] @ w
        a, w = solve(x, y)
        start.append(round(float(a), 5))
        weights.append([round(float(v), 5) for v in w])
        miss, cold = y - guess, np.isin(t.month, water_temp.COLD)
        for side, part in enumerate((cold, ~cold)):
            q = np.quantile(miss[part], LEVELS)
            band[side].append([round(float(v), 3) for v in q - np.median(miss[part])])
        table.append({"day": k, "cases": len(y), "mae": round(float(np.abs(miss).mean()), 3),
                      "mae_no_change": round(float(np.abs(y).mean()), 3),
                      "mae_cold": round(float(np.abs(miss[cold]).mean()), 3),
                      "mae_no_change_cold": round(float(np.abs(y[cold]).mean()), 3)})  # fmt: skip
    days = len(found[1][2].unique())
    return {"version": f"{FIRST:%Y-%m}_{LAST:%Y-%m}", "days": days, "start": start, "weights": weights, "levels": LEVELS,
            "band": band, "unseen_months": table}  # fmt: skip


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    with db.connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        text = json.dumps(fit(cases(conn)), indent=1) + "\n"
    if a.out:
        a.out.write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
