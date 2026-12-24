"""The analyses of the helper (D-205), on series whose answer is known."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from soca_fm.chat import compute


def frame(values, start="2025-12-31T23:00Z", step="1h"):
    ts = pd.date_range(start, periods=len(values), freq=step)
    return pd.DataFrame({"ts": ts, "value": np.asarray(values, dtype=float)})


def test_a_summary_ignores_what_is_missing_and_weighs_means():
    s = compute.summary(frame([1, np.nan, 5, 3]))
    assert (s["n"], s["mean"], s["min"], s["max"], s["last"]) == (3, 3.0, 1.0, 5.0, 3.0)
    assert s["max_at"] == pd.Timestamp("2026-01-01T01:00Z")
    hourly = frame([1, 4]).assign(min=[0, 2], max=[2, 9], n=[1, 3])
    s = compute.summary(hourly)
    assert (s["n"], s["mean"], s["min"], s["max"]) == (4, 3.25, 0.0, 9.0)  # the highest reading, not the highest mean
    assert compute.summary(frame([np.nan])) == {"n": 0}


def test_periods_are_those_of_ljubljana():
    day = frame([float(h) for h in range(24)] * 3)  # begins at midnight in Ljubljana
    rows = compute.by_period(day, "hour")
    assert [r["key"] for r in rows] == list(range(24)) and rows[7]["mean"] == 7.0 and rows[7]["n"] == 3
    assert compute.ranked(rows) == {"highest": 23, "highest_mean": 23.0, "lowest": 0, "lowest_mean": 0.0, "left_out": 0}
    assert [r["key"] for r in compute.by_period(day, "weekday")] == [4, 5, 6]  # 1 January 2026 is a Thursday
    with pytest.raises(ValueError, match="not a period"):
        compute.by_period(day, "eval")


def test_a_month_with_few_days_does_not_win():
    values = [10.0] * 31 + [12.0] * 28 + [40.0] * 5  # five hot days of March
    rows = compute.by_month_of_year(frame(values, step="1D"))
    assert [(r["key"], r["thin"]) for r in rows] == [("2026-01", False), ("2026-02", False), ("2026-03", True)]
    best = compute.ranked(rows)
    assert best["highest"] == "2026-02" and best["left_out"] == 1


def test_a_trend_of_years_and_noise_without_one():
    days = pd.date_range("2010-01-01", "2020-12-31", freq="1D", tz="Europe/Ljubljana").tz_convert("UTC")
    season = 10 * np.sin(np.arange(len(days)) * 2 * np.pi / 365.25)
    years = np.array([d.year for d in days.tz_convert("Europe/Ljubljana")])
    up = pd.DataFrame({"ts": days, "value": season + 0.5 * (years - 2010)})
    t = compute.trend(up)
    assert t["step"] == "year" and t["steps"] == 11 and t["clear"] and t["per_year"] == pytest.approx(0.5, abs=0.02)
    flat = pd.DataFrame({"ts": days, "value": season + (years % 2)})
    assert not compute.trend(flat)["clear"]
    short = compute.trend(frame(np.arange(60) / 365.25, step="1D"))
    assert short["step"] == "day" and short["per_year"] == pytest.approx(1.0) and "clear" not in short
    assert compute.trend(frame([1, 2, 3])) == {}


def test_the_lag_of_a_river_behind_the_rain():
    rng = np.random.default_rng(1)
    rain = rng.gamma(0.3, 5, 600)
    river = np.concatenate([np.zeros(6), rain[:-6]]) + rng.normal(0, 0.05, 600)
    c = compute.correlation(frame(rain), frame(river), "1h", 24)
    assert c["lag"] == 6 and c["r"] > 0.9 and abs(c["r_at_once"]) < 0.2 and not c["at_the_edge"] and c["pairs"] == 594
    assert compute.correlation(frame(rain[:10]), frame(river[:10]), "1h", 24) == {}  # too few to say anything
    assert compute.correlation(frame([1.0] * 100), frame(river[:100]), "1h", 3) == {}  # never moves


def test_one_flood_is_one_row():
    values = [1.0] * 72
    values[30:34] = [50, 90, 80, 60]
    values[60] = 20
    top = compute.extremes(frame(values), n=2)
    assert [t["value"] for t in top] == [90.0, 20.0]
    assert compute.extremes(frame([3, 2, 1]), n=1, lowest=True)[0]["value"] == 1.0


def test_gaps_also_at_the_ends():
    f = frame([1.0] * 100)
    ts = f["ts"].drop(index=range(40, 60))
    start, end = f["ts"].iloc[0], f["ts"].iloc[-1] + pd.Timedelta(hours=11)
    g = compute.gaps(ts, pd.Timedelta(hours=1), start, end)
    assert g["count"] == 2 and [h["hours"] for h in g["longest"]] == [21.0, 11.0]
    assert g["missing_share"] == pytest.approx(32 / 110)
    assert compute.gaps(f["ts"], pd.Timedelta(hours=1), start, f["ts"].iloc[-1])["count"] == 0
    assert compute.gaps(ts.iloc[:0], pd.Timedelta(hours=1), start, end)["missing_share"] == 1.0  # nothing at all


def test_a_time_against_the_same_days_of_other_years():
    ts = pd.date_range("2019-12-31T23:00Z", "2026-11-30T22:00Z", freq="1D")
    local = ts.tz_convert("Europe/Ljubljana")
    value = np.where(local.month == 11, local.year - 2019.0, 100.0)  # 1 mm a day in November 2020, 2 in 2021 ...
    f = pd.DataFrame({"ts": ts, "value": value})
    f = f[~((local.year == 2023) & (local.month == 11) & (local.day > 5))]
    rows = {r["key"]: r for r in compute.against_years(f, dt.date(2026, 11, 1), dt.date(2026, 11, 30), True)}
    assert sorted(rows) == [2020, 2021, 2022, 2023, 2024, 2025, 2026]
    assert (
        rows[2020]["mean"] == 30 and rows[2026]["mean"] == 210 and [k for k, r in rows.items() if r["thin"]] == [2023]
    )
    # over the new year: the year is that of the beginning; 29 February has its place in every year
    winter = {r["key"]: r for r in compute.against_years(f, dt.date(2024, 12, 1), dt.date(2025, 2, 28), False)}
    assert winter[2024]["mean"] == 100 and 2019 not in {k for k, r in winter.items() if not r["thin"]}
    leap = compute.against_years(f, dt.date(2024, 2, 29), dt.date(2024, 2, 29), False)
    assert [r["key"] for r in leap] == [2020, 2021, 2022, 2023, 2024, 2025, 2026]
    assert compute.against_years(f, dt.date(2020, 1, 1), dt.date(2025, 1, 1), False) == []
