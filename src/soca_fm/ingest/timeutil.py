"""Time conversions of all connectors: the only place that names a time zone (plan 09, D-004, D-029).

Every stored instant is UTC with a time zone. Providers send local wall-clock time, fixed CET,
naive UTC or calendar days; each connector says which, in one call::

    local_to_utc(t)                        wall clock of Slovenia -> UTC
    cet_to_utc(t)                          fixed UTC+1 all year (ARSO) -> UTC
    as_utc(t)                              already UTC, only without a zone
    local_day_label(t)                     calendar day -> its label at 00:00 UTC (not an instant)

All of them take a scalar, a Series or a DatetimeIndex and return the same kind.

The repeated hour of the autumn change (02:00-03:00 local, last Sunday of October) cannot be
converted without more knowledge. ``ambiguous`` says what to do with it:

    "NaT"      (default) no time; use ``is_ambiguous`` to keep the row and flag it ``suspect``
    "first"    the first pass, still summer time (UTC+2)
    "second"   the second pass, winter time (UTC+1)

A time that is unknown is never replaced by the time of the request.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

LOCAL = "Europe/Ljubljana"
CET = dt.timezone(dt.timedelta(hours=1), "CET")
UTC = dt.UTC

_AMBIGUOUS = ("NaT", "first", "second")


def _is_scalar(t) -> bool:
    return not isinstance(t, (pd.Series, pd.Index, np.ndarray, list, tuple))


def _index(t) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.to_datetime(t if not _is_scalar(t) else [t]))


def _like(t, idx: pd.DatetimeIndex):
    """``idx`` in the shape of the input: scalar, Series (same index and name) or DatetimeIndex."""
    if _is_scalar(t):
        return idx[0]
    if isinstance(t, pd.Series):
        return pd.Series(idx, index=t.index, name=t.name)
    return idx


def local_to_utc(t, ambiguous: str = "NaT", nonexistent: str = "shift_forward", tz: str = LOCAL):
    """Naive wall-clock time of ``tz`` -> UTC.

    ``ambiguous``: see the module text. ``nonexistent`` (the hour skipped in spring): "shift_forward"
    (03:00), "NaT", "shift_backward"."""
    if ambiguous not in _AMBIGUOUS:
        raise ValueError(f"ambiguous must be one of {_AMBIGUOUS}, not {ambiguous!r}")
    idx = _index(t)
    if idx.tz is not None:
        raise ValueError("local_to_utc takes times without a zone; these already have one")
    amb = "NaT" if ambiguous == "NaT" else np.full(len(idx), ambiguous == "first", dtype=bool)
    return _like(t, idx.tz_localize(tz, ambiguous=amb, nonexistent=nonexistent).tz_convert("UTC"))


def is_ambiguous(t, tz: str = LOCAL):
    """True where a naive wall-clock time falls into the repeated autumn hour."""
    idx = _index(t)
    first = idx.tz_localize(tz, ambiguous=np.ones(len(idx), bool), nonexistent="shift_forward")
    second = idx.tz_localize(tz, ambiguous=np.zeros(len(idx), bool), nonexistent="shift_forward")
    out = np.asarray(first != second) & ~np.asarray(idx.isna())
    if _is_scalar(t):
        return bool(out[0])
    return pd.Series(out, index=t.index, name=t.name) if isinstance(t, pd.Series) else out


def local_to_utc_near(t, near, tz: str = LOCAL, slack: dt.timedelta = dt.timedelta(minutes=5)):
    """Local wall-clock time of a live reading -> UTC, when we know roughly when it was read.

    In the repeated autumn hour the reading is the later of the two instants that is not after
    ``near`` (the time of our request, with ``slack`` for clocks that differ); the earlier one if
    both would lie in the future. Outside that hour this is ``local_to_utc``."""
    first, second = local_to_utc(t, ambiguous="first", tz=tz), local_to_utc(t, ambiguous="second", tz=tz)
    limit = pd.Timestamp(near) + slack
    if _is_scalar(t):
        return second if pd.isna(second) or second <= limit else first
    return first.where(second > limit, second)


def cet_to_utc(t):
    """Naive time in fixed CET (UTC+1, no summer time; ARSO pages, D-004) -> UTC."""
    idx = _index(t)
    if idx.tz is not None:
        raise ValueError("cet_to_utc takes times without a zone")
    return _like(t, (idx - pd.Timedelta(hours=1)).tz_localize("UTC"))


def as_utc(t):
    """Times that are UTC already: add the zone (naive input) or convert (aware input)."""
    idx = _index(t)
    return _like(t, idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC"))


def utc_to_local(t, tz: str = LOCAL):
    """UTC instants -> naive wall-clock time of ``tz`` (for calendar features and day labels)."""
    idx = _index(t)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx
    return _like(t, idx.tz_convert(tz).tz_localize(None))


def local_day_label(t, tz: str = LOCAL):
    """The label of a daily value: its local calendar day stamped 00:00 UTC (D-004).

    Naive input is taken as local dates or times; aware input is converted to ``tz`` first."""
    idx = _index(t)
    if idx.tz is not None:
        idx = idx.tz_convert(tz).tz_localize(None)
    return _like(t, idx.normalize().tz_localize("UTC"))


def local_now(tz: str = LOCAL) -> pd.Timestamp:
    """The wall-clock time of ``tz`` now, without a zone."""
    return pd.Timestamp.now(tz).tz_localize(None)


def local_today(tz: str = LOCAL) -> dt.date:
    return local_now(tz).date()
