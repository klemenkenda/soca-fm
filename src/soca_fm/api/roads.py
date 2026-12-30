"""What a portal's dashboard of traffic says about its counters (D-237): of rows of values, without a look at the database.

A usual value stands on at least ``FEWEST_DAYS`` days of the same kind, workdays or days off, and says on how many."""

from __future__ import annotations

from typing import Any

import pandas as pd

from soca_fm.completeness import ZONE
from soca_fm.network_charge import is_off

DAYS = 28  # whole days that the usual course of a day is taken from
FEWEST_DAYS = 3
KINDS = ("work", "off")
FRESH = pd.Timedelta(hours=1)  # older counts say nothing about the road now
PACE_DAYS = 14  # as the map of the traffic has it: the speed in free traffic, from hours in which vehicles passed
PACE_HOURS = 12
PARK_DAYS = 21  # a car park read for less has no usual number of free spaces


def vehicles(values: pd.DataFrame, lanes: list[int]) -> pd.Series:
    """Vehicles per hour over the lanes of a direction, by the local start of the hour. An hour in which a lane is
    missing is left out: the sum of the others would look like less traffic."""
    of = values[values["series_id"].isin(lanes)].dropna(subset=["value"])
    if of.empty:
        return pd.Series(dtype=float)
    table = of.pivot_table(index="ts", columns="series_id", values="value")
    total = table.dropna().sum(axis=1) if len(table.columns) == len(set(lanes)) else pd.Series(dtype=float)
    if total.empty:
        return pd.Series(dtype=float)
    total.index = pd.DatetimeIndex(pd.to_datetime(total.index, utc=True)).tz_convert(ZONE)
    return total.sort_index()


def pace(lanes: list[dict[str, Any]], values: pd.DataFrame, now: pd.Timestamp) -> dict[str, Any] | None:
    """The speed now over the lanes of a direction, and the usual one, both weighted by the vehicles of now. ``lanes``:
    the newest count and speed of each, ``values``: the hours. A counter without vehicles reports 0 km/h, so an empty
    road has no speed."""
    fresh = [r for r in lanes if now - pd.Timestamp(r["ts"]) < FRESH and r["value"] is not None]
    if not fresh:
        return None
    flow = {r["lane"]: r["value"] for r in fresh if r["variable"] == "veh_per_h"}
    known = []
    for r in fresh:
        if r["variable"] != "speed_kmh" or r["value"] <= 0 or not flow.get(r["lane"]):
            continue
        of = values[(values["series_id"] == r["series_id"]) & (values["min"] > 0)]
        of = of.loc[pd.to_datetime(of["ts"], utc=True) >= now - pd.Timedelta(days=PACE_DAYS), "value"]
        if len(of) >= PACE_HOURS:
            known.append((flow[r["lane"]], r["value"], float(of.quantile(0.85))))
    total = sum(f for f, _, _ in known)
    return {
        "ts": max(r["ts"] for r in fresh),
        "speed": round(sum(f * v for f, v, _ in known) / total) if known else None,
        "usual_speed": round(sum(f * u for f, _, u in known) / total) if known else None,
    }


def kind(day: Any) -> str:
    return "off" if is_off(day) else "work"


def course(hours: pd.Series, now: pd.Timestamp) -> dict[str, dict[str, Any] | None]:
    """The usual vehicles in each hour of a workday and of a day off, of the whole days before today."""
    past = hours[(hours.index >= now.normalize() - pd.Timedelta(days=DAYS)) & (hours.index < now.normalize())]
    out: dict[str, dict[str, Any] | None] = dict.fromkeys(KINDS)
    if past.empty:
        return out
    kinds = {d: kind(d) for d in set(past.index.date)}
    of = pd.Series([kinds[d] for d in past.index.date], index=past.index)
    for k in KINDS:
        some = past[of == k]
        days = len(set(some.index.date))
        if days < FEWEST_DAYS:
            continue
        by = some.groupby(some.index.hour).agg(["mean", "count"])
        means = by["mean"].where(by["count"] >= FEWEST_DAYS)
        if means.isna().all():
            continue
        out[k] = {"days": days, "means": [None if pd.isna(means.get(h)) else round(float(means[h])) for h in range(24)]}
    return out


def last_hour(hours: pd.Series, usual: dict[str, dict[str, Any] | None], now: pd.Timestamp) -> dict[str, Any] | None:
    """The newest whole hour, at most three hours back, beside the usual one of such a day."""
    done = hours[(hours.index <= now - pd.Timedelta(hours=1)) & (hours.index > now - pd.Timedelta(hours=4))]
    if done.empty:
        return None
    at = done.index[-1]
    of = usual[kind(at.date())]
    return {
        "ts": at,
        "vehicles": round(float(done.iloc[-1])),
        "usual": of["means"][at.hour] if of else None,
        "days": of["days"] if of else 0,
    }


def usual_free(hours: pd.Series, since: pd.Timestamp, now: pd.Timestamp) -> tuple[int | None, int]:
    """The usual free spaces of a car park in this hour of such a day, of the whole days before today, and on how many
    days it stands. ``hours``: hourly means by the local start of the hour; ``since``: its first count."""
    if hours.empty or now - since < pd.Timedelta(days=PARK_DAYS):
        return None, 0
    past = hours[(hours.index >= now.normalize() - pd.Timedelta(days=DAYS)) & (hours.index < now.normalize())]
    same = [float(v) for t, v in past.items() if t.hour == now.hour and kind(t.date()) == kind(now.date())]
    return (round(sum(same) / len(same)), len(same)) if len(same) >= FEWEST_DAYS else (None, 0)


def today(hours: pd.Series, now: pd.Timestamp) -> list[int | None]:
    """The whole hours of today so far."""
    of = {t.hour: round(float(v)) for t, v in hours.items() if t.date() == now.date() and t.hour < now.hour}
    return [of.get(h) for h in range(now.hour)]
