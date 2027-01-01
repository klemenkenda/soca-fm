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

from . import gusts
from .table import PERIODS, Rule, span

HOUR = pd.Timedelta(hours=1)
DAY = pd.Timedelta(days=1)
# A daily value is published in the morning after its day and replaced a day later: counted from
# the END of its day (the old table counted 56 h from the start).
DAILY_MAX_AGE = pd.Timedelta(hours=32)
MIN_CLEAR = pd.Timedelta(minutes=30)
CORRECTED = "value corrected"  # why an alert ended whose value has been replaced since
GIVE_UP = 4  # an alert without fresh values ends after this many max_age


@dataclasses.dataclass(frozen=True)
class Series:
    """What the registry says about a series, as far as rules need it."""

    series_id: int
    key: str
    source: str
    quantity: str
    variable: str = ""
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
    label: str | None = None  # its own name, for places with many series of a quantity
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
    rejudged: bool = (
        False  # the sample an alert opened at is judged again: if it does not fire now, its value was corrected
    )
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
    corrected = (
        s.rejudged
        and open_ is not None
        and any(t == open_.opened_at and not fire for t, fire in zip(s.t, s.fire, strict=True))
    )

    def reason(e: Episode) -> str:
        return CORRECTED if corrected and open_ is not None and e.opened_at == open_.opened_at else s.clear_reason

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
            cur._close(cur.below_since, reason(cur))
            out.append(cur)
            cur = None
    if cur is None:
        return out
    fresh = s.fresh_for is None or (s.last_t is not None and now - s.last_t <= s.fresh_for)
    if fresh:
        if cur.below_since is not None and now - cur.below_since >= s.clear_after:
            cur._close(cur.below_since, reason(cur))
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
        # a reading is compared with readings; a line that opens no alert is drawn beside means too
        return "direct" if series.statistic == "instant" or not rule.alerts else None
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
            v = v["value"] if isinstance(v, dict) else v
        elif kind == "gusts":
            v = gusts.limit(series.key, *name.split("."))
        else:
            v = series.attrs[name]
        v = float(v)
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def name_of(rule: Rule, series: Series) -> str | None:
    """What the owner of the series calls this threshold, where the list in its metadata says so."""
    kind, _, name = rule.value_from.partition(":")
    name, _, i = name.partition(".")
    said = series.meta.get(name) if kind == "series_meta" else None
    one = said[int(i)] if isinstance(said, list) and len(said) > int(i) else None
    return one.get("name") if isinstance(one, dict) else None


def applies(rule: Rule, series: Series) -> bool:
    """Whether the rule's selection names this series (not yet whether it may raise an alert)."""
    if "*" not in rule.quantities and series.quantity not in rule.quantities:
        return False
    if rule.variable and series.variable != rule.variable:
        return False
    return not rule.sources or series.source in rule.sources


IN_UNITS = ("threshold", "spike", "jump", "neighbour")  # kinds whose numbers are in the quantity's unit


def may_alert(rule: Rule, series: Series) -> bool:
    if not rule.alerts or (rule.official_only and not series.official):
        return False
    # a threshold (and the least of a spike) is a number in the unit of the quantity: a series kept in
    # another unit is not judged
    return not (rule.kind in IN_UNITS and series.unit and series.quantity_unit and series.unit != series.quantity_unit)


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


def supported(df: pd.DataFrame, beside: pd.DataFrame, times: float) -> pd.DataFrame:
    """The values that are at most ``times`` the value of ``beside`` at the same moment. One with nothing beside it
    cannot be checked and is left out as well."""
    both = df.merge(beside.drop_duplicates("ts", keep="last"), on="ts", how="inner", suffixes=("", "_beside"))
    return both.loc[both["value"] <= times * both["value_beside"], ["ts", "value"]].reset_index(drop=True)


def window(rule: Rule) -> pd.Timedelta:
    """How far back the values of a series are needed to judge the rule."""
    if rule.kind == "flatline":
        return max(2 * _span(rule.period), 12 * HOUR)
    if rule.kind == "spike":
        assert rule.max_age is not None
        return _span(rule.period) + pd.Timedelta(rule.max_age)
    if rule.kind == "jump":
        return _span(rule.period) + JUMP_BACK
    assert rule.max_age is not None
    period = PERIODS[rule.period]
    if period is None:  # with a time to stay below: as far back as that began
        return pd.Timedelta(rule.max_age) + pd.Timedelta(rule.clear or 0)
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
        clear_after=pd.Timedelta(rule.clear) if rule.clear else max(pd.Timedelta(period or MIN_CLEAR), MIN_CLEAR),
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


@dataclasses.dataclass(frozen=True)
class Expected:
    """What a forecast says about one threshold rule."""

    threshold: float
    p: float  # the highest probability, over the steps ahead, of being above
    first: pd.Timestamp  # the first step at which it is at least the asked one; else the step of the highest
    peak: float  # the highest value of the median curve (of the means the rule compares)
    peak_ts: pd.Timestamp


def _chance(x: np.ndarray, qs: np.ndarray, value: float) -> np.ndarray:
    """P(above ``value``) per row of quantiles; outside the outermost quantiles only a bound is known."""
    out = np.empty(len(x))
    for i, row in enumerate(np.maximum.accumulate(x, axis=1)):
        certain = row[0] == row[-1]  # measured, not forecast
        if value < row[0]:
            out[i] = 1.0 if certain else 1 - qs[0]
        elif value >= row[-1]:
            out[i] = 0.0 if certain else 1 - qs[-1]
        else:
            out[i] = 1 - np.interp(value, row, qs)
    return out


def expected(
    past: pd.DataFrame, ahead: pd.DataFrame, rule: Rule, series: Series, now: pd.Timestamp, least: float
) -> Expected | None:
    """A threshold rule held against a forecast; None when it does not hold for the series or nothing is ahead.

    ``past``: ``ts``, ``value`` as measured; ``ahead``: index ``ts``, one column per quantile (0.1, 0.5 ...).
    For a mean over hours the quantiles of the hours are averaged, as if a high hour were followed by
    high hours: the band of the mean is then rather too wide than too narrow. Of ``persist`` periods on
    end the least probable counts.
    """
    h = how(rule, series)
    value = threshold_of(rule, series)
    if h not in ("direct", "mean") or value is None or ahead.empty:
        return None
    qs = np.array(sorted(ahead.columns), dtype=float)
    period = PERIODS[rule.period]
    f = ahead[list(qs)].clip(lower=series.valid_min, upper=series.valid_max)
    if period is not None and not past.empty:
        before = past[past["ts"] < f.index[0]].drop_duplicates("ts", keep="last").set_index("ts")["value"].astype(float)
        f = pd.concat([pd.DataFrame({q: before for q in qs}), f])
    f = f.sort_index().dropna()
    f.index = pd.DatetimeIndex(f.index) + known_after(series)
    if f.empty:
        return None
    if h == "mean":
        assert period is not None
        hours = pd.Series((~pd.Series(f.index.floor("h")).duplicated()).to_numpy(dtype=float), index=f.index)
        enough = hours.rolling(pd.Timedelta(period)).sum() >= rule.min_coverage * (pd.Timedelta(period) / HOUR)
        f = f.rolling(pd.Timedelta(period)).mean()[enough]
        if f.empty:
            return None
    times = pd.DatetimeIndex(f.index)
    p = _chance(f.to_numpy(), qs, value)
    one = p.copy()
    for k in range(1, rule.persist):
        assert period is not None
        at = times - k * pd.Timedelta(period)
        i = times.searchsorted(at, side="right") - 1
        ok = (i >= 0) & (at - times[np.clip(i, 0, None)] < HOUR)
        p = np.where(ok, np.minimum(p, one[np.clip(i, 0, None)]), 0.0)
    coming = np.flatnonzero(times > now)
    if not len(coming):
        return None
    median = f.to_numpy()[:, int(np.argmin(np.abs(qs - 0.5)))]
    top = coming[int(np.argmax(p[coming]))]
    high = coming[int(np.argmax(median[coming]))]
    over = coming[p[coming] >= least]
    return Expected(
        threshold=value,
        p=float(p[top]),
        first=times[over[0] if len(over) else top],
        peak=float(median[high]),
        peak_ts=times[high],
    )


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


def stale_limit(rule: Rule, period: dt.timedelta | None, own_h: float | None = None) -> pd.Timedelta:
    """How long a series of this period may be silent. ``own_h``: the least hours that the series itself is given
    (``meta.silent_after_h``), for one that reports more seldom than its source."""
    assert rule.max_age is not None and rule.value is not None
    return max(pd.Timedelta(rule.max_age), rule.value * pd.Timedelta(period or 0), pd.Timedelta(hours=own_h or 0))


FORGET = pd.Timedelta(days=7)  # silent for longer: the series has ended, nobody waits for it


def stale(ts: pd.Timestamp, limit: pd.Timedelta, now: pd.Timestamp) -> Samples:
    """Silence since ``ts``, the newest value of a series. The alert opens ``limit`` after it and
    ends with the next value that is newer than that, or when the series is given up."""
    s = Samples(last_t=ts, evidence={"last_value_at": ts.isoformat(), "limit_h": round(limit / HOUR, 2)})
    silent = now - ts
    if silent <= limit:
        s.add(ts, 0.0, False, True)  # a value came
    elif silent > FORGET:
        s.clear_reason = "still silent, see missing data"
        s.add(ts + FORGET, round(FORGET / HOUR, 2), False, True)
    else:
        s.add(ts + limit, round(limit / HOUR, 2), True, False)
    return s


# ------------------------------------------------------------------ spikes, gaps, neighbours
ROBUST = 1.4826  # MAD times this is the standard deviation of a normal distribution
SPIKE_CLEAR = HOUR  # a spike alert stays open this long after the last jump: one alert for a burst


def _scale(x: np.ndarray) -> float:
    """A standard deviation that a few outliers do not move."""
    return float(ROBUST * np.median(np.abs(x - np.median(x)))) if len(x) else 0.0


def spike(df: pd.DataFrame, rule: Rule, now: pd.Timestamp, ahead: pd.Timedelta = HOUR) -> Samples:
    """One value out of line with the values on both sides of it: a step away of at least ``least``
    and back again, each step larger than ``value`` robust standard deviations of the steps of the
    trailing ``period`` (and at least the series' resolution, its smallest step). A level that
    changes and stays is no spike. A value is judged when the next one has come; ``persist`` earlier
    steps are needed to know what is usual; only values of the last ``max_age`` are judged."""
    assert rule.max_age is not None and rule.value is not None and rule.least is not None
    s = Samples(fresh_for=pd.Timedelta(rule.max_age), clear_after=SPIKE_CLEAR)
    df = df.dropna(subset=["value"])
    df = df[df["ts"] <= now + ahead].drop_duplicates("ts", keep="last").sort_values("ts")
    if len(df) < 3:
        return s
    times = pd.DatetimeIndex(df["ts"])
    v = df["value"].to_numpy(dtype=float)
    d = np.diff(v)  # d[k]: the step into value k + 1
    s.last_t = times[-1]
    window, judged_from = _span(rule.period), now - pd.Timedelta(rule.max_age)
    for i in range(1, len(v) - 1):
        if times[i] <= judged_from:
            continue
        earlier = d[: i - 1][times[1:i] > times[i] - window]  # the steps before this value
        if len(earlier) < rule.persist:
            continue
        moved = np.abs(earlier[earlier != 0])
        scale = max(_scale(earlier), float(moved.min()) if len(moved) else 0.0)
        away, back = d[i - 1], d[i]
        least_step = min(abs(away), abs(back))
        k = least_step / scale if scale > 0 else (np.inf if least_step else 0.0)
        fire = bool(away * back < 0 and least_step >= rule.least and k > rule.value)
        note = {"jump": float(away), "back": float(back), "scale": round(scale, 6), "from": float(v[i - 1])}
        s.add(times[i], float(min(k, 1e6)), fire, not fire, note if fire else None)
    return s


JUMP_HELD = DAY  # a level that stayed this long after a jump is the new level: the alert ends
JUMP_BACK = 2 * DAY  # values this far back are judged, so that a pass sees where an open alert began
JUMP_NEAR = HOUR  # series that jump within this time jump together


def jump(df: pd.DataFrame, rule: Rule, now: pd.Timestamp, ahead: pd.Timedelta = HOUR) -> Samples:
    """A level that changes at once and stays: a step of at least ``least``, and larger than ``value`` times
    the usual large step (99 of 100 steps of the trailing ``period`` are smaller). Judged at the value
    itself, or, with ``later``, when so many values after it have come: some sources give the newest one
    before it is complete and correct it with the next.

    It fires until a step of at least half its size leads back, or a value is within a quarter of it from the
    level before (the hours of a day alone may cross the middle), or for ``JUMP_HELD``: then it is the new level. A step over missing values is
    not judged (a load changes in a few hours), nor a series that rests more than half of the time (a unit
    that is switched on and off steps by its nature). ``persist`` earlier steps are needed."""
    assert rule.max_age is not None and rule.value is not None and rule.least is not None
    s = Samples(fresh_for=pd.Timedelta(rule.max_age), rejudged=True)
    df = df.dropna(subset=["value"])
    df = df[df["ts"] <= now + ahead].drop_duplicates("ts", keep="last").sort_values("ts")
    if len(df) < 3:
        return s
    times = pd.DatetimeIndex(df["ts"])
    v = df["value"].to_numpy(dtype=float)
    s.last_t = times[-1]
    size = np.abs(np.diff(v))  # size[k]: the step into value k + 1
    apart = np.asarray((times[1:] - times[:-1]) / HOUR, dtype=float)
    whole = apart <= 1.5 * float(np.median(apart))
    window, judged_from = _span(rule.period), now - JUMP_BACK
    since: pd.Timestamp | None = None
    before = 0.0
    by = 0.0
    for i in range(1, len(v) - rule.later):
        t, x = times[i], float(v[i])
        if t <= judged_from:
            continue
        if since is not None:
            returned = (v[i - 1] - x) * by >= by * by / 2  # a step the other way
            back, old = returned or abs(x - before) <= abs(by) / 4, t - since >= JUMP_HELD
            if not back and not old:
                s.add(t, abs(x - before), True, False)
                continue
            since, s.clear_reason = None, "cleared" if back else "new level"
            s.add(t, abs(x - before), False, True)
            continue
        earlier = size[: i - 1][whole[: i - 1] & (times[1:i] > t - window)]
        usual = float(np.quantile(earlier, 0.99)) if len(earlier) >= rule.persist else math.inf
        fire = bool(
            whole[i - 1] and size[i - 1] >= rule.least and size[i - 1] > rule.value * usual and np.median(earlier) > 0
        )
        note = None
        if fire:
            since, before, by = t, float(v[i - 1]), x - float(v[i - 1])
            note = {"jump": round(by, 3), "from": round(before, 3), "to": round(x, 3), "usual": round(usual, 3)}
        s.add(t, float(size[i - 1]), fire, not fire, note)
    return s


def jumps_together(each: dict[int, Samples], rule: Rule) -> tuple[Samples, set[int]]:
    """The jumps of the series of one source as one matter: it fires when at least ``together`` of them
    jump within ``JUMP_NEAR``, and until fewer than half of these are still away. Also returns the series
    that ever took part."""
    assert rule.max_age is not None
    out = Samples(fresh_for=pd.Timedelta(rule.max_age), rejudged=True)
    out.last_t = max((s.last_t for s in each.values() if s.last_t is not None), default=None)
    crowd: set[int] = set()
    members: set[int] = set()
    for t in sorted({t for s in each.values() for t in s.t}):
        away = {i for i, s in each.items() if _fires_at(s, t, pd.Timedelta(rule.max_age))}
        note = None
        if not crowd:
            new = {i for i in away if any(t - JUMP_NEAR < at <= t for at in each[i].notes)}
            if len(new) >= rule.together:
                crowd = new
                members |= new
                note = {"together": len(new), "of": len(each), "series_ids": sorted(new)}
        elif len(crowd & away) < len(crowd) / 2:
            reasons = [each[i].clear_reason for i in crowd]
            out.clear_reason = max(sorted(set(reasons)), key=reasons.count)
            crowd = set()
        out.add(t, float(len(crowd & away)), bool(crowd), not crowd, note)
    return out, members


def gap(n: int, expected: float, last: pd.Timestamp, rule: Rule) -> Samples:
    """The share of the values of the window that are missing, judged at the newest value."""
    assert rule.max_age is not None and rule.value is not None
    missing = max(0.0, 1 - n / expected) if expected > 0 else 0.0
    fire = missing > rule.value
    s = Samples(last_t=last, fresh_for=pd.Timedelta(rule.max_age))
    # not "expected": under that name stands what a forecast expects (notify.coming)
    note = {"values": n, "expected_values": round(expected, 1)} if fire else None
    s.add(last, round(missing, 4), fire, not fire, note)
    return s


def distance_km(lon1: float, lat1: float, lon2: np.ndarray, lat2: np.ndarray) -> np.ndarray:
    """Great-circle distance, enough for neighbours inside one country."""
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lon2 - lon1) / 2) ** 2
    return np.asarray(6371.0 * 2 * np.arcsin(np.sqrt(a)))


NEIGHBOURS_LEAST = 3  # fewer neighbours with a value in the hour: nothing is said


def neighbour(
    means: pd.DataFrame, places: pd.DataFrame, rule: Rule, judged: set[int] | None = None
) -> dict[int, Samples]:
    """Each series against the median of the series of its quantity within ``near_km``, hour by hour.

    ``means``: series_id, hour (its end), value. ``places``: series_id, entity_id, quantity, lon, lat. A series
    stands apart in an hour when it is further from the median than ``value`` robust standard
    deviations of the neighbours and at least ``least``; it fires after ``persist`` such hours in a row. An hour
    without a value, or with too few neighbours, is passed over: it does not count, and the row goes on (D-231).
    Neighbours are of the same quantity; those at the same station do not count (they are the same
    instrument, or its twin). ``judged``: only these series are judged (None: all); every series is a
    neighbour."""
    assert rule.max_age is not None and rule.value is not None and rule.least is not None
    assert rule.near_km is not None
    out: dict[int, Samples] = {}
    if means.empty or places.empty:
        return out
    wide = means.pivot_table(index="hour", columns="series_id", values="value").sort_index()
    places = places.dropna(subset=["lon", "lat"]).drop_duplicates("series_id").set_index("series_id")
    ids = [i for i in wide.columns if i in places.index]
    lon, lat, ent, qty = (places.loc[ids, c].to_numpy() for c in ("lon", "lat", "entity_id", "quantity"))
    grid = wide[ids].to_numpy(dtype=float)
    for j, sid in enumerate(ids):
        if judged is not None and int(sid) not in judged:
            continue
        near = (distance_km(lon[j], lat[j], lon, lat) <= rule.near_km) & (ent != ent[j]) & (qty == qty[j])
        if near.sum() < NEIGHBOURS_LEAST:
            continue
        s = out.setdefault(int(sid), Samples(fresh_for=pd.Timedelta(rule.max_age)))
        run = 0
        for h, hour in enumerate(wide.index):
            x, others = grid[h, j], grid[h, near]
            others = others[~np.isnan(others)]
            if np.isnan(x) or len(others) < NEIGHBOURS_LEAST:
                continue
            middle = float(np.median(others))
            apart = abs(x - middle)
            scale = _scale(others)
            k = apart / scale if scale > 0 else (np.inf if apart else 0.0)
            stands = apart >= rule.least and k > rule.value
            run = run + 1 if stands else 0
            fire = run >= rule.persist
            t = pd.Timestamp(hour)
            s.last_t = t
            note = {"value": round(float(x), 3), "median": round(middle, 3), "neighbours": len(others)}
            s.add(t, float(min(k, 1e6)), fire, not stands, note if fire else None)
    return {i: s for i, s in out.items() if s.t}
