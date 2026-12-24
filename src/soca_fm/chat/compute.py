"""The fixed analyses of the helper (D-205). Plain functions on frames: no database, no model, no text.

A frame has ``ts`` (UTC) and ``value``, sorted by time, as ``store.read`` gives it; hourly or daily means also have ``min``,
``max`` and ``n``. Every function returns named numbers; what cannot be computed is left out, never guessed. Months, days
and hours are those of Ljubljana.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from typing import Any

import numpy as np
import pandas as pd

ZONE = "Europe/Ljubljana"
PERIODS = ("hour", "weekday", "month", "year")
LEAST_SHARE = 0.5  # of the usual number of values that a month needs to be compared with others
LEAST_PAIRS = 30
Numbers = dict[str, Any]


def clean(frame: pd.DataFrame) -> pd.DataFrame:
    return frame[np.isfinite(frame["value"].astype(float))].reset_index(drop=True)


def _n(frame: pd.DataFrame) -> pd.Series:
    """How many values each row stands for."""
    return frame["n"].astype(float) if "n" in frame else pd.Series(1.0, index=frame.index)


def _mean(frame: pd.DataFrame) -> float:
    w = _n(frame)
    return float((frame["value"] * w).sum() / w.sum())


def summary(frame: pd.DataFrame) -> Numbers:
    f = clean(frame)
    if f.empty:
        return {"n": 0}
    low, high = (f["min"], f["max"]) if "min" in f else (f["value"], f["value"])
    return {
        "n": int(_n(f).sum()),
        "mean": _mean(f),
        "median": float(f["value"].median()),
        "min": float(low.min()),
        "min_at": f["ts"][low.idxmin()],
        "max": float(high.max()),
        "max_at": f["ts"][high.idxmax()],
        "first": float(f["value"].iloc[0]),
        "first_at": f["ts"].iloc[0],
        "last": float(f["value"].iloc[-1]),
        "last_at": f["ts"].iloc[-1],
    }


def by_period(frame: pd.DataFrame, period: str) -> list[Numbers]:
    """The mean, lowest and highest for each hour of the day, day of the week, month of the calendar or year.
    ``thin``: a part with less than half of the usual number of values, so not to be ranked."""
    if period not in PERIODS:
        raise ValueError(f"not a period: {period!r}")
    f = clean(frame)
    if f.empty:
        return []
    at = f["ts"].dt.tz_convert(ZONE).dt
    f = f.assign(key=at.day_of_week + 1 if period == "weekday" else getattr(at, period), w=_n(f))
    out = []
    for key, g in f.groupby("key"):
        out.append(
            {
                "key": int(key),
                "n": int(g["w"].sum()),
                "mean": float((g["value"] * g["w"]).sum() / g["w"].sum()),
                "min": float((g["min"] if "min" in g else g["value"]).min()),
                "max": float((g["max"] if "max" in g else g["value"]).max()),
            }
        )
    usual = float(np.median([r["n"] for r in out]))
    return [{**r, "thin": r["n"] < LEAST_SHARE * usual} for r in out]


def by_month_of_year(frame: pd.DataFrame) -> list[Numbers]:
    """Each single month (2026-07) with its mean; ``thin`` when less than half of its days have values."""
    f = clean(frame)
    if f.empty:
        return []
    local = f["ts"].dt.tz_convert(ZONE)
    f = f.assign(key=local.dt.strftime("%Y-%m"), day=local.dt.date, w=_n(f))
    out = []
    for key, g in f.groupby("key"):
        days = pd.Period(key).days_in_month
        out.append(
            {
                "key": str(key),
                "n": int(g["w"].sum()),
                "mean": float((g["value"] * g["w"]).sum() / g["w"].sum()),
                "days": int(g["day"].nunique()),
                "thin": bool(g["day"].nunique() < LEAST_SHARE * days),
            }
        )
    return out


def ranked(rows: Sequence[Numbers]) -> Numbers:
    """The highest and the lowest of ``by_period`` or ``by_month_of_year``, without the thin ones."""
    good = [r for r in rows if not r["thin"]]
    if len(good) < 2:
        return {}
    top, low = max(good, key=lambda r: r["mean"]), min(good, key=lambda r: r["mean"])
    return {"highest": top["key"], "highest_mean": top["mean"], "lowest": low["key"], "lowest_mean": low["mean"],
            "left_out": len(rows) - len(good)}  # fmt: skip


def against_years(frame: pd.DataFrame, first: dt.date, last: dt.date, total: bool) -> list[Numbers]:
    """The days from ``first`` to ``last``, and the same days of every other year: the mean, or the sum. ``key``: the year in
    which the time begins; ``thin``: values on less than 80 % of the days (90 % for a sum), so not to be compared."""
    f = clean(frame)
    if f.empty or last < first or (last - first).days > 365:
        return []
    f = f.assign(day=f["ts"].dt.tz_convert(ZONE).dt.date, w=_n(f)).assign(x=lambda t: t["value"] * t["w"])
    days = f.groupby("day")[["x", "w"]].sum()
    value = days["x"] if total else days["x"] / days["w"]
    out = []
    for year in range(days.index[0].year - 1, days.index[-1].year + 1):
        ends = [_in_year(d, year + d.year - first.year) for d in (first, last)]
        part = value[(value.index >= ends[0]) & (value.index <= ends[1])]
        if part.empty:
            continue
        share = len(part) / ((ends[1] - ends[0]).days + 1)
        mean = float(part.sum() if total else part.mean())
        out.append({"key": year, "n": len(part), "mean": mean, "thin": share < (0.9 if total else 0.8)})
    return out


def histogram(values: Sequence[float], most: int = 14) -> list[tuple[float, float, int]]:
    """(from, to, how many) in steps of 1, 2 or 5 times a power of ten; the last one holds its upper end too."""
    x = np.asarray([v for v in values if math.isfinite(v)], dtype=float)
    if not len(x):
        return []
    low, high = float(x.min()), float(x.max())
    if high == low:
        return [(low, high, len(x))]
    power = 10.0 ** math.floor(math.log10((high - low) / most))
    step = next(k * power for k in (1, 2, 5, 10, 20) if (high - low) / (k * power) <= most - 2)
    first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
    at = np.clip(np.floor(x / step + 1e-9).astype(int), first, last - 1) - first
    n = np.bincount(at, minlength=last - first)
    return [
        (float(f"{(first + i) * step:.12g}"), float(f"{(first + i + 1) * step:.12g}"), int(c)) for i, c in enumerate(n)
    ]


def bars(values: Sequence[float]) -> tuple[list[tuple[float, float, int]], int, int]:
    """``histogram``, where the few values far from all others share one bar at the end, in place of a row of empty ones:
    (the bars, whether the first is such a bar, whether the last is)."""
    x = sorted(v for v in values if math.isfinite(v))
    few = max(1, len(x) // 20)
    ends = [0, 0]
    for side in (0, 1):
        plain = histogram(x)
        n = [b[2] for b in (plain if side == 0 else plain[::-1])]
        far = 0
        for i in range(len(n) - 2):
            far += n[i]
            if far > few or len(x) < 10:
                break
            if n[i + 1 : i + 3] == [0, 0]:
                ends[side] = far
                x = x[far:] if side == 0 else x[:-far]
                break
    out = histogram(x)
    low, high = min(values), max(values)
    if ends[0]:
        out.insert(0, (low, out[0][0], ends[0]))
    if ends[1]:
        out.append((out[-1][1], high, ends[1]))
    return out, int(ends[0] > 0), int(ends[1] > 0)


def distribution(values: Sequence[float]) -> Numbers:
    """How the values of many places lie: the ends, the quarters, the middle, the mean, and the bars."""
    x = np.asarray([v for v in values if math.isfinite(v)], dtype=float)
    if not len(x):
        return {}
    q1, median, q3 = (float(q) for q in np.percentile(x, [25, 50, 75]))
    return {"n": len(x), "min": float(x.min()), "q1": q1, "median": median, "q3": q3, "max": float(x.max()),
            "mean": float(x.mean()), "bars": bars(values)}  # fmt: skip


def _in_year(day: dt.date, year: int) -> dt.date:
    return day.replace(year=year, day=28) if (day.month, day.day) == (2, 29) else day.replace(year=year)


def trend(frame: pd.DataFrame) -> Numbers:
    """The straight line by the method of Theil and Sen on the means of whole years, which a warm end cannot bend; on the
    means of days when there are fewer than five such years. ``clear``: Kendall's test at 5 %."""
    f = clean(frame)
    if f.empty:
        return {}
    local = f["ts"].dt.tz_convert(ZONE)
    days = f.assign(day=local.dt.date).groupby("day")["value"].mean()
    index = pd.to_datetime(days.index)
    year = pd.Series(days.to_numpy(), index=index).groupby(index.year).agg(["mean", "count"])
    whole = year[year["count"] >= 300]
    if len(whole) >= 5:
        x, y, step = whole.index.to_numpy(float), whole["mean"].to_numpy(), "year"
    elif len(days) >= LEAST_PAIRS:
        x, y, step = (index - index[0]).days.to_numpy(float) / 365.25, days.to_numpy(float), "day"
        if len(x) > 1500:  # pairs grow with the square
            keep = np.linspace(0, len(x) - 1, 1500).astype(int)
            x, y = x[keep], y[keep]
    else:
        return {}
    i, j = np.triu_indices(len(x), 1)
    slopes = (y[j] - y[i]) / (x[j] - x[i])
    out: Numbers = {"per_year": float(np.median(slopes)), "steps": len(x), "step": step}
    if step == "year":  # days follow each other, so the test would call nearly everything clear
        n, s = len(x), float(np.sign(y[j] - y[i]).sum())
        z = (abs(s) - 1) / math.sqrt(n * (n - 1) * (2 * n + 5) / 18) if s else 0.0
        out["clear"] = bool(z > 1.96)
    return out


def _regular(frame: pd.DataFrame, step: str) -> pd.Series:
    f = clean(frame)
    return pd.Series(f["value"].to_numpy(float), index=pd.DatetimeIndex(f["ts"]).tz_convert(ZONE)).resample(step).mean()


def correlation(a: pd.DataFrame, b: pd.DataFrame, step: str, most: int) -> Numbers:
    """How alike two series go, and by how many steps ``b`` follows ``a`` when they are most alike (0 to ``most``).
    Of ranks (Spearman): one flood does not decide it. ``step``: "1h" or "1D"."""
    x, y = _regular(a, step), _regular(b, step)
    both = pd.concat([x, y], axis=1, keys=["a", "b"]).asfreq(step)
    found: list[tuple[float, int, int]] = []
    for lag in range(most + 1):
        pair = pd.concat([both["a"].shift(lag), both["b"]], axis=1).dropna()
        if len(pair) < LEAST_PAIRS:
            continue
        r = pair.iloc[:, 0].rank().corr(pair.iloc[:, 1].rank())
        if math.isfinite(r):
            found.append((float(r), lag, len(pair)))
    if not found:
        return {}
    best = max(found, key=lambda t: abs(t[0]))
    out: Numbers = {"r": best[0], "lag": best[1], "pairs": best[2]}
    if found[0][1] == 0:
        out["r_at_once"] = found[0][0]
    return out | {"at_the_edge": best[1] == most and most > 0}


def extremes(frame: pd.DataFrame, n: int = 5, lowest: bool = False) -> list[Numbers]:
    """The ``n`` highest (or lowest) days: one flood is one row, not ten readings."""
    f = clean(frame)
    if f.empty:
        return []
    column = ("min" if lowest else "max") if "min" in f else "value"
    f = f.assign(day=f["ts"].dt.tz_convert(ZONE).dt.date, x=f[column].astype(float))
    at = f.groupby("day")["x"].idxmin() if lowest else f.groupby("day")["x"].idxmax()
    top = f.loc[at].sort_values(["x", "ts"], ascending=[lowest, True]).head(n)
    return [{"value": float(r.x), "at": r.ts} for r in top.itertuples()]


def gaps(ts: pd.Series, step: pd.Timedelta, start: pd.Timestamp, end: pd.Timestamp, n: int = 5) -> Numbers:
    """Where values are missing for more than twice the usual step between ``start`` and ``end``."""
    if end <= start or step <= pd.Timedelta(0):
        return {}
    marks = pd.DatetimeIndex([start, *ts[(ts >= start) & (ts <= end)], end])
    wide = np.diff(marks.asi8) * pd.Timedelta(1, marks.unit)
    holes = [
        (marks[i], marks[i + 1], pd.Timedelta(wide[i])) for i in range(len(wide)) if pd.Timedelta(wide[i]) > 2 * step
    ]
    lost = sum((w for *_, w in holes), pd.Timedelta(0))
    longest = sorted(holes, key=lambda h: h[2], reverse=True)[:n]
    return {
        "count": len(holes),
        "missing_share": lost / (end - start),
        "longest": [{"from": a, "to": b, "hours": w / pd.Timedelta(hours=1)} for a, b, w in longest],
    }
