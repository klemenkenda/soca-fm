"""Warning and alarm thresholds: the part of the semantic layer that says when a value matters.

One flat table (thresholds.csv), one row per threshold:
  sources, variables   series it belongs to ("|" separates alternatives; names as in semantics.csv)
  alert_sources        subset of sources that may raise a warning; the rest only show the lines
                       (models and low-cost citizen sensors are not official measurements)
  period               averaging period the threshold is defined for: 1h, 8h, 1d, or "reading"
  level                limit (drawn only), warning, alarm
  value, unit          a number, or "meta:N" = element N of the series' ``high_water`` metadata
                       (ARSO publishes three high-water thresholds per river station)
  persist              consecutive periods that must all be above the value
  max_age_h            a reading older than this says nothing about now
  basis, url, note     where the number comes from

A value is compared only with thresholds of its own averaging period. Hourly PM is therefore
judged by the mean of its last 24 hours, never by a single hour.
"""
from __future__ import annotations

import csv
import functools
from pathlib import Path

TABLE = Path(__file__).with_name("thresholds.csv")
RANK = {"": 0, "limit": 0, "warning": 1, "alarm": 2}
HOURS = {"1h": 1, "8h": 8, "1d": 24}
DAILY_AGE_H = 56      # a daily statistic carries the start of its day and is replaced about 54 h later
COVER = 0.75          # share of hours a running mean needs


@functools.lru_cache(maxsize=2)
def _table(mtime: float):
    out: dict[tuple[str, str], list[dict]] = {}
    with TABLE.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            srcs, alert = r.pop("sources").split("|"), r.pop("alert_sources").split("|")
            variables = r.pop("variables").split("|")
            r["persist"], r["max_age_h"] = int(r["persist"]), float(r["max_age_h"])
            for s in srcs:
                for v in variables:
                    out.setdefault((s, v), []).append({**r, "alerts": s in alert})
    return out


def rows() -> dict:
    return _table(TABLE.stat().st_mtime)


def _how(period: str, meta: dict) -> str | None:
    """How a series relates to a threshold's period: direct, mean (average it first), max (a daily
    maximum of that period), or None (not comparable)."""
    stat, freq = str(meta.get("statistic") or ""), str(meta.get("freq") or "").lower()
    if stat in ("max1h", "max8h"):
        return "max" if period == stat[3:] else None
    if period == "reading":
        return "direct"
    if freq in ("1d", "d"):
        return "direct" if period == "1d" else None
    return "direct" if period == "1h" else "mean"


def lookup(source: str, variable: str, meta: dict) -> list[dict]:
    """Thresholds of one series, lowest first; each with ``how`` and whether it can raise an alert."""
    out = []
    for r in rows().get((source, variable), ()):
        how = _how(r["period"], meta)
        if how is None:
            continue
        v = r["value"]
        if v.startswith("meta:"):
            try:
                v = meta["high_water"][int(v[5:])]
            except (KeyError, IndexError, TypeError):
                continue
        out.append({**r, "value": float(v), "how": how, "official": r["alerts"],
                    "alerts": r["alerts"] and r["level"] != "limit"})
    return sorted(out, key=lambda r: (r["value"], RANK[r["level"]]))


def _runs(df, th):
    """Newest-first (time, value) at the threshold's own averaging period; stops at a gap."""
    import pandas as pd
    t, v = df["timestamp"], df["value"]
    last = t.iloc[-1]
    if th["how"] == "mean":
        h = HOURS[th["period"]]
        for i in range(th["persist"]):
            hi = last - pd.Timedelta(hours=h * i)
            win = df[(t > hi - pd.Timedelta(hours=h)) & (t <= hi)]
            if win["timestamp"].dt.floor("h").nunique() < COVER * h:
                return
            yield hi, float(win["value"].mean())
        return
    daily = th["how"] == "max" or th["period"] == "1d"
    step = pd.Timedelta(hours=24 if daily else HOURS.get(th["period"], 0))
    prev = None
    for ts, x in zip(t.iloc[::-1], v.iloc[::-1]):
        if prev is not None and step and prev - ts > 1.5 * step:
            return
        prev = ts
        yield ts, float(x)


def evaluate(df, ths: list[dict], now) -> dict | None:
    """The most severe threshold a series exceeds now. df: timestamp (UTC) and value;
    of two values for one time the later row counts."""
    import pandas as pd
    df = df.dropna(subset=["value"])
    df = df[df["timestamp"] <= now + pd.Timedelta(hours=1)].drop_duplicates("timestamp", keep="last").sort_values("timestamp")
    if df.empty:
        return None
    age = (now - df["timestamp"].iloc[-1]).total_seconds() / 3600
    best = None
    for th in ths:
        if not th["alerts"]:
            continue
        daily = th["how"] == "max" or (th["how"] == "direct" and th["period"] == "1d")
        if age > (DAILY_AGE_H if daily else th["max_age_h"]):
            continue
        if th["how"] == "max" and th["persist"] > 1:
            continue        # a daily maximum cannot show consecutive hours
        got = []
        for pair in _runs(df, th):
            got.append(pair)
            if len(got) == th["persist"]:
                break
        if len(got) < th["persist"] or not all(x > th["value"] for _, x in got):
            continue
        key = (RANK[th["level"]], th["value"])
        if best is None or key > best[0]:
            best = (key, {**{k: th[k] for k in ("level", "label", "period", "how", "persist", "basis", "url", "note")},
                          "threshold": th["value"], "value": got[0][1], "time": got[0][0].isoformat()})
    return best and best[1]
