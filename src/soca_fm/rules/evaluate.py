"""What the values of one series say about one rule, and what that does to its alert. No database here.

Two steps:

1. A kind of rule turns the values of a series into ``Samples``: moments in time (of the data, never
   of this machine) with the number that was judged, whether the rule ``fire``s there and whether the
   value is far enough ``below`` for an alert to end. Between the two lies the band of the hysteresis.
2. ``step`` walks an alert through the samples: it opens at the first that fires, ends when the
   values stayed below for ``clear_after``, and is kept, marked, while there are no fresh values.
   The same function serves the live service and the replay: only ``now`` differs.

Thresholds keep the meaning they had in ``soca_fm.thresholds``: a value is compared only with
thresholds of its own averaging period, a mean needs enough hours, ``persist`` consecutive periods
must all be above, and old values raise nothing.
"""

from __future__ import annotations

import bisect
import dataclasses
import datetime as dt
import math
from typing import Any

import numpy as np
import pandas as pd

from .table import PERIODS, Rule, span

HOUR = pd.Timedelta(hours=1)
DAY = pd.Timedelta(days=1)
# A daily value is published in the morning after its day and replaced a day later: counted from
# the END of its day (the old table counted 56 h from the start).
DAILY_MAX_AGE = pd.Timedelta(hours=32)
MIN_CLEAR = pd.Timedelta(minutes=30)
GIVE_UP = 4  # an alert without fresh values ends after this many max_age


@dataclasses.dataclass(frozen=True)
class Series:
    """What the registry says about a series, as far as rules need it."""

    series_id: int
    key: str
    source: str
    quantity: str
    quantity_name: str = ""
    unit: str | None = None
    quantity_unit: str | None = None
    official: bool = False
    statistic: str = "instant"
    period: dt.timedelta | None = None
    time_label: str = "instant"
    detail: str | None = None  # what the provider called the statistic: max1h, max8h
    valid_min: float | None = None
    valid_max: float | None = None
    entity_id: int | None = None
    place: str | None = None
    meta: dict[str, Any] = dataclasses.field(default_factory=dict)  # the record of series.jsonl
    attrs: dict[str, Any] = dataclasses.field(default_factory=dict)  # of the entity

    @property
    def name(self) -> str:
        return self.place or self.key


@dataclasses.dataclass
class Samples:
    """Judged moments of one series for one rule, oldest first."""

    t: list[pd.Timestamp] = dataclasses.field(default_factory=list)
    x: list[float] = dataclasses.field(default_factory=list)
    fire: list[bool] = dataclasses.field(default_factory=list)
    below: list[bool] = dataclasses.field(default_factory=list)
    last_t: pd.Timestamp | None = None  # time of the newest value there is, judged or not
    fresh_for: pd.Timedelta | None = None  # None: the values never go out of date
    clear_after: pd.Timedelta = dataclasses.field(default_factory=lambda: pd.Timedelta(0))
    clear_reason: str = "cleared"
    evidence: dict[str, Any] = dataclasses.field(default_factory=dict)  # for an alert that opens
    notes: dict[pd.Timestamp, dict[str, Any]] = dataclasses.field(default_factory=dict)  # ... at this sample

    def add(self, t: pd.Timestamp, x: float, fire: bool, below: bool, note: dict[str, Any] | None = None) -> None:
        self.t.append(t)
        self.x.append(x)
        self.fire.append(fire)
        self.below.append(below)
        if note:
            self.notes[t] = note


@dataclasses.dataclass
class Episode:
    """An alert, as it is or as it shall be."""

    opened_at: pd.Timestamp
    last_ts: pd.Timestamp
    last_value: float | None
    peak_value: float | None
    peak_ts: pd.Timestamp | None
    below_since: pd.Timestamp | None = None
    stale_since: pd.Timestamp | None = None
    closed_at: pd.Timestamp | None = None
    reason: str | None = None
    alert_id: int | None = None  # None: not in the table yet
    evidence: dict[str, Any] = dataclasses.field(default_factory=dict)  # of a new one: what it was judged by

    def _see(self, t: pd.Timestamp, x: float) -> None:
        self.last_ts, self.last_value, self.stale_since = t, x, None
        if self.peak_value is None or x > self.peak_value:
            self.peak_value, self.peak_ts = x, t

    def _close(self, at: pd.Timestamp, reason: str) -> None:
        self.closed_at, self.reason = max(at, self.opened_at), reason


# ------------------------------------------------------------------ the alert through the samples
def step(open_: Episode | None, after: pd.Timestamp | None, s: Samples, now: pd.Timestamp) -> list[Episode]:
    """The alerts of one rule on one subject after these samples, oldest first.

    ``open_``: the open alert, if there is one. ``after``: when the last alert ended; samples up to
    then have been judged. At most the last one of the result is open. An alert that is in the
    table has ``alert_id``; the others are new.
    """
    out: list[Episode] = []
    cur = dataclasses.replace(open_) if open_ else None
    for t, x, fire, below in zip(s.t, s.x, s.fire, s.below, strict=True):
        if cur is None:
            if fire and (after is None or t > after):
                cur = Episode(opened_at=t, last_ts=t, last_value=x, peak_value=x, peak_ts=t)
                cur.evidence = {**s.evidence, **s.notes.get(t, {})}
            continue
        if t < cur.last_ts:
            continue  # judged in an earlier pass; the newest one again, for it may have been corrected
        cur._see(t, x)
        if fire or not below:
            cur.below_since = None
            continue
        cur.below_since = cur.below_since or t
        if t - cur.below_since >= s.clear_after:
            cur._close(cur.below_since, s.clear_reason)
            out.append(cur)
            cur = None
    if cur is None:
        return out
    fresh = s.fresh_for is None or (s.last_t is not None and now - s.last_t <= s.fresh_for)
    if fresh:
        if cur.below_since is not None and now - cur.below_since >= s.clear_after:
            cur._close(cur.below_since, s.clear_reason)
    else:
        assert s.fresh_for is not None
        cur.stale_since = cur.stale_since or cur.last_ts
        if now - cur.last_ts > GIVE_UP * s.fresh_for:
            cur._close(cur.last_ts + GIVE_UP * s.fresh_for, "no data")
    out.append(cur)
    return out


# ------------------------------------------------------------------ thresholds
def how(rule: Rule, series: Series) -> str | None:
    """How a series relates to the period of a threshold: ``direct``, ``mean`` (average it first),
    ``max`` (a daily maximum of that period), or None: not comparable."""
    if series.detail in ("max1h", "max8h"):
        return "max" if rule.period == series.detail[3:] else None
    if series.statistic in ("max", "min", "sum", "count", "median"):
        return None  # an extreme or a total of something unnamed is no mean and no reading
    if not rule.period:
        return "direct" if series.statistic == "instant" else None  # a reading is compared with readings
    if series.period is not None and series.period >= DAY:
        return "direct" if rule.period == "1d" and series.period == DAY else None
    return "direct" if rule.period == "1h" else "mean"


def threshold_of(rule: Rule, series: Series) -> float | None:
    """The number the rule compares this series with; None: the rule does not hold for it."""
    kind, _, name = rule.value_from.partition(":")
    try:
        if kind == "constant":
            v: Any = rule.value
        elif kind == "series_meta":
            name, _, i = name.partition(".")
            v = series.meta[name][int(i)]
        else:
            v = series.attrs[name]
        v = float(v)
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def applies(rule: Rule, series: Series) -> bool:
    """Whether the rule's selection names this series (not yet whether it may raise an alert)."""
    if "*" not in rule.quantities and series.quantity not in rule.quantities:
        return False
    return not rule.sources or series.source in rule.sources


def may_alert(rule: Rule, series: Series) -> bool:
    if not rule.alerts or (rule.official_only and not series.official):
        return False
    # a threshold is a number in the unit of the quantity: a series kept in another unit is not judged
    return not (
        rule.kind == "threshold" and series.unit and series.quantity_unit and series.unit != series.quantity_unit
    )


def known_after(series: Series) -> pd.Timedelta:
    """How long after its time stamp a value of the series is complete: its period, when the stamp is the start."""
    if series.period is not None and series.time_label in ("period_start", "local_day"):
        return pd.Timedelta(series.period)
    return pd.Timedelta(0)


def end_times(ts: pd.Series, series: Series) -> pd.Series:
    """When the period of each value ended (a daily value carries the start of its day)."""
    return ts + known_after(series)


def clean(df: pd.DataFrame, series: Series, now: pd.Timestamp, ahead: pd.Timedelta = HOUR) -> pd.DataFrame:
    """``ts`` and ``value`` without missing, future and implausible values; one row per time, the later wins.

    Future: the period of the value ends after ``now + ahead``. The service allows an hour for clocks
    that disagree; a replay allows nothing, or a daily mean would be known on the morning of its day."""
    df = df.dropna(subset=["value"])
    df = df[end_times(df["ts"], series) <= now + ahead]
    if series.valid_min is not None:
        df = df[df["value"] >= series.valid_min]
    if series.valid_max is not None:
        df = df[df["value"] <= series.valid_max]
    return df.drop_duplicates("ts", keep="last").sort_values("ts")


def window(rule: Rule) -> pd.Timedelta:
    """How far back the values of a series are needed to judge the rule."""
    if rule.kind == "flatline":
        return max(2 * _span(rule.period), 12 * HOUR)
    assert rule.max_age is not None
    period = PERIODS[rule.period]
    if period is None:
        return pd.Timedelta(rule.max_age)
    return pd.Timedelta(period) * (rule.persist + 1) + (
        DAILY_MAX_AGE if rule.period == "1d" else pd.Timedelta(rule.max_age)
    )


def _span(text: str) -> pd.Timedelta:
    t = span(text)
    assert t is not None
    return pd.Timedelta(t)


def threshold(
    df: pd.DataFrame, rule: Rule, series: Series, now: pd.Timestamp, ahead: pd.Timedelta = HOUR
) -> Samples | None:
    """Samples of a threshold rule; None when the rule does not hold for the series.

    ``df``: columns ``ts`` (UTC) and ``value``, already without masked values.
    """
    h = how(rule, series)
    value = threshold_of(rule, series)
    if h is None or value is None or (h == "max" and rule.persist > 1):  # a daily maximum cannot show consecutive hours
        return None
    assert rule.max_age is not None
    period = PERIODS[rule.period]
    daily = h == "max" or (h == "direct" and rule.period == "1d")
    s = Samples(
        fresh_for=DAILY_MAX_AGE if daily else pd.Timedelta(rule.max_age),
        clear_after=max(pd.Timedelta(period) if period else MIN_CLEAR, MIN_CLEAR),
        evidence={"threshold": value, "how": h, "period": rule.period or "reading", "persist": rule.persist},
    )
    df = clean(df, series, now, ahead)
    if df.empty:
        return s
    times = pd.DatetimeIndex(end_times(df["ts"], series))
    v = df["value"].to_numpy(dtype=float)
    s.last_t = times[-1]
    low = rule.below(value)
    if h == "mean":
        assert period is not None
        x, fire = _means(times, v, pd.Timedelta(period), rule, value)
    else:
        x = v
        step_ = DAY if daily else pd.Timedelta(period) if period else None
        fire = _streak(times, v > value, step_, rule.persist)
        if rule.hold is not None:
            fire &= _held(times, v > value, pd.Timedelta(rule.hold))
    for i in range(len(times)):
        if not math.isnan(x[i]):
            s.add(times[i], float(x[i]), bool(fire[i]), bool(x[i] < low))
    return s


def _streak(times: pd.DatetimeIndex, above: np.ndarray, step_: pd.Timedelta | None, persist: int) -> np.ndarray:
    """Where the last ``persist`` values, without a gap between them, were all above."""
    out = np.zeros(len(times), dtype=bool)
    run = 0
    for i in range(len(times)):
        if step_ is not None and i and times[i] - times[i - 1] > 1.5 * step_:
            run = 0
        run = run + 1 if above[i] else 0
        out[i] = run >= persist
    return out


_WHAT = {
    "en": {"": "a reading", "1h": "the mean of an hour", "8h": "the mean of the last 8 hours",
           "1d": "the mean of a day", "persist": "{n} periods on end", "hold": "above for {t}",
           "together": "at {n} stations at once"},
    "sl": {"": "posamezna meritev", "1h": "urno povprečje", "8h": "povprečje zadnjih 8 ur",
           "1d": "dnevno povprečje", "persist": "{n} obdobij zapored", "hold": "nad mejo {t}",
           "together": "na {n} postajah hkrati"},
}  # fmt: skip


def describe(rule: Rule, lang: str = "en") -> str:
    """What a threshold is compared with, in words: 'the mean of a day', 'a reading, above for 1 h'."""
    w = _WHAT["sl" if lang == "sl" else "en"]
    parts = [w.get(rule.period, rule.period)]
    if rule.persist > 1:
        parts.append(w["persist"].format(n=rule.persist))
    if rule.hold is not None:
        minutes = rule.hold.total_seconds() / 60
        t = f"{minutes / 60:g} h" if minutes % 60 == 0 else f"{minutes:g} min"
        parts.append(w["hold"].format(t=t))
    if rule.together > 1:
        parts.append(w["together"].format(n=rule.together))
    return ", ".join(parts)


def _held(times: pd.DatetimeIndex, above: np.ndarray, hold: pd.Timedelta) -> np.ndarray:
    """Where the values have stayed above for ``hold``: from the first of the run to this one, no value
    below and no silence longer than ``hold`` between two of them (a silent meter proves nothing)."""
    out = np.zeros(len(times), dtype=bool)
    start = None
    for i in range(len(times)):
        if not above[i] or (start is not None and times[i] - times[i - 1] > hold):
            start = i if above[i] else None
        elif start is None:
            start = i
        out[i] = start is not None and times[i] - times[start] >= hold
    return out


def together(samples: dict[int, Samples], least: int, near: pd.Timedelta) -> dict[int, Samples]:
    """Keep a firing value only where at least ``least`` series fire at that time.

    A series fires at time t when its newest value at or before t fires and is not older than ``near``.
    What remains carries ``evidence.together``: how many fired then.
    """
    out = {}
    for sid, s in samples.items():
        kept = dataclasses.replace(s, t=[], x=[], fire=[], below=[], notes={}, evidence=dict(s.evidence))
        for t, x, f, b in zip(s.t, s.x, s.fire, s.below, strict=True):
            n = sum(1 for other in samples.values() if _fires_at(other, t, near)) if f else 0
            note = dict(s.notes.get(t) or {})
            if f and n >= least:
                note["together"] = n
            kept.add(t, x, f and n >= least, b, note or None)
        out[sid] = kept
    return out


def _fires_at(s: Samples, t: pd.Timestamp, near: pd.Timedelta) -> bool:
    i = bisect.bisect_right(s.t, t) - 1
    return i >= 0 and s.fire[i] and t - s.t[i] <= near


def _means(
    times: pd.DatetimeIndex, v: np.ndarray, period: pd.Timedelta, rule: Rule, value: float
) -> tuple[np.ndarray, np.ndarray]:
    """The mean of the period that ends at each value (NaN without enough hours), and where
    ``persist`` such periods on end, back from there, were all above."""
    frame = pd.DataFrame(
        {"v": v, "hour": (~pd.Series(times.floor("h")).duplicated()).to_numpy(dtype=float)}, index=times
    )
    roll = frame.rolling(period)  # (t - period, t]
    need = rule.min_coverage * (period / HOUR)
    mean = roll["v"].mean().where(roll["hour"].sum() >= need).to_numpy()
    above = mean > value  # NaN is not above
    fire = above.copy()
    for k in range(1, rule.persist):  # the periods before: the newest value at or just before their end
        at = times - k * period
        i = times.searchsorted(at, side="right") - 1
        ok = (i >= 0) & (at - times[np.clip(i, 0, None)] < HOUR)
        fire &= ok & above[np.clip(i, 0, None)]
    return mean, fire


# ------------------------------------------------------------------ data rules
def flatline(df: pd.DataFrame, rule: Rule, series: Series, now: pd.Timestamp, ahead: pd.Timedelta = HOUR) -> Samples:
    """The same value ``persist`` times on end, over at least the rule's period, and above the
    rule's ``value`` if it has one: near its detection limit a quantity rests on one value for hours.

    The alert carries where the run began (``evidence.run_start``): values from there on are suspect.
    """
    assert rule.max_age is not None
    s = Samples(fresh_for=pd.Timedelta(rule.max_age))
    df = df.dropna(subset=["value"])
    df = df[df["ts"] <= now + ahead].drop_duplicates("ts", keep="last").sort_values("ts")
    if df.empty:
        return s
    times = pd.DatetimeIndex(df["ts"])
    v = df["value"].to_numpy(dtype=float)
    least = _span(rule.period)
    s.last_t = times[-1]
    start = 0
    for i in range(len(v)):
        if i and v[i] != v[i - 1]:
            start = i
        n = i - start + 1
        fire = n >= rule.persist and times[i] - times[start] >= least and (rule.value is None or v[i] > rule.value)
        s.add(
            times[i],
            float(n),
            fire,
            n == 1,
            {"run_start": times[start].isoformat(), "value": float(v[i])} if fire else None,
        )
    return s


def out_of_range(ts: pd.Timestamp, value: float, lo: float | None, hi: float | None, rule: Rule) -> Samples:
    """The newest value of a series against its valid range."""
    assert rule.max_age is not None
    out = (lo is not None and value < lo) or (hi is not None and value > hi)
    s = Samples(last_t=ts, fresh_for=pd.Timedelta(rule.max_age), evidence={"valid_min": lo, "valid_max": hi})
    s.add(ts, float(value), out, not out)
    return s


def stale_limit(rule: Rule, period: dt.timedelta | None) -> pd.Timedelta:
    """How long a series of this period may be silent."""
    assert rule.max_age is not None and rule.value is not None
    return max(pd.Timedelta(rule.max_age), rule.value * pd.Timedelta(period or 0))


FORGET = pd.Timedelta(days=7)  # silent for longer: the series has ended, nobody waits for it


def stale(ts: pd.Timestamp, limit: pd.Timedelta, now: pd.Timestamp) -> Samples:
    """Silence since ``ts``, the newest value of a series. The alert opens ``limit`` after it and
    ends with the next value that is newer than that, or when the series is given up."""
    s = Samples(last_t=ts, evidence={"last_value_at": ts.isoformat(), "limit_h": round(limit / HOUR, 2)})
    silent = now - ts
    if silent <= limit:
        s.add(ts, 0.0, False, True)  # a value came
    elif silent > FORGET:
        s.clear_reason = "given up"
        s.add(ts + FORGET, round(FORGET / HOUR, 2), False, True)
    else:
        s.add(ts + limit, round(limit / HOUR, 2), True, False)
    return s
