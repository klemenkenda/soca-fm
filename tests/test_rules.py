"""Rules and alerts (plan 11): the table of rules, what values say about a rule, the life of an alert,
and the engine on a database.

The threshold cases are those the old ``thresholds.py`` was tested with (removed in plan 11 step 20),
said in the words of the registry (quantity, statistic, period, time label). The tests with ``store`` need a database (see conftest).
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import json
import threading

import pandas as pd
import pytest

from soca_fm.registry import quantities
from soca_fm.rules import alerts, engine, evaluate, table
from soca_fm.rules.evaluate import Episode, Samples, Series, step

NOW = pd.Timestamp("2026-12-19T12:30Z")
RULES = table.read()
BY_CODE = {r.code: r for r in RULES}
H = pd.Timedelta(hours=1)
MIN = pd.Timedelta(minutes=1)


def frame(values, end, hours):
    """values oldest first, spaced by hours, the last one at end"""
    t = [pd.Timestamp(end) - pd.Timedelta(hours=hours * i) for i in range(len(values))][::-1]
    return pd.DataFrame({"ts": t, "value": [float(v) for v in values]})


def series(quantity, **kw):
    kw.setdefault("official", True)
    return Series(series_id=1, key=f"x:{quantity}", source="arso_live", quantity=quantity, **kw)


HOURLY = {"statistic": "mean", "period": dt.timedelta(hours=1), "time_label": "period_end"}
DAILY = {"statistic": "mean", "period": dt.timedelta(days=1), "time_label": "local_day"}
READING = {"statistic": "instant"}


def daily_max(detail):
    return {"statistic": "max", "period": dt.timedelta(days=1), "time_label": "local_day", "detail": detail}


def verdict(s: Series, df, now=NOW):
    """(level, threshold) of the highest rule that fires at the newest value, as the old ``evaluate`` said it."""
    best = None
    for rule in RULES:
        if rule.kind != "threshold" or not evaluate.applies(rule, s) or not evaluate.may_alert(rule, s):
            continue
        got = evaluate.threshold(df, rule, s, now)
        if got is None or not got.t or got.last_t is None or now - got.last_t > got.fresh_for:
            continue
        if got.fire[-1] and got.t[-1] == got.last_t and (best is None or rule.rank > best[0]):
            best = (rule.rank, (rule.level, got.evidence["threshold"]))
    return best and best[1]


# ------------------------------------------------------------------ the table
def test_the_table_reads_and_names_what_exists():
    known = {q["code"] for q in quantities.read()}
    for r in RULES:
        assert set(r.quantities) <= known | {"*"}, r.code
        assert r.max_age is not None and r.label_en and r.label_sl and r.basis
        if r.cls == "hazard":
            assert r.official_only, r.code
            named = r.kind == "forecast_exceedance" or (not r.alerts and r.value_from.startswith("series_meta:"))
            assert r.basis_url.startswith("http") or named, r.code  # numbers borrowed, or told by the owner
    assert {r.kind for r in RULES} == {
        "threshold",
        "range",
        "flatline",
        "stale",
        "spike",
        "jump",
        "gap",
        "neighbour",
        "scheduler",
        "forecast_exceedance",
    }
    # the words that went away with the old table
    text = table.TABLE.read_text(encoding="utf-8")
    assert "critical" not in text and "alert_sources" not in text and ",limit," not in text


def test_a_wrong_row_is_named(tmp_path):
    rows = list(csv.DictReader(table.TABLE.open(encoding="utf-8", newline="")))

    def written(**change):
        path = tmp_path / "rules.csv"
        with path.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, table.COLUMNS)
            w.writeheader()
            w.writerows([{**rows[1], **change}, rows[2]])
        return path

    assert len(table.read(written())) == 2
    for change, word in (
        ({"level": "critical"}, "level"),
        ({"value": "", "value_from": "constant"}, "value"),
        ({"period": "2h"}, "period"),
        ({"basis_url": ""}, "basis_url"),
        ({"hysteresis": "a bit"}, "hysteresis"),
        ({"code": rows[2]["code"]}, "twice"),
        ({"max_age": "soon"}, "time span"),
        ({"near": "25km"}, "near"),
        ({"least": "3"}, "least"),
    ):
        with pytest.raises(ValueError, match=word):
            table.read(written(**change))


def test_steps_of_a_family_are_ordered():
    ranks = [BY_CODE[c].rank for c in ("high_water_1", "high_water_2", "high_water_3")]
    assert ranks == sorted(ranks) and len({BY_CODE[c].family for c in ("high_water_1", "high_water_3")}) == 1
    assert BY_CODE["pm10_1d_warning"].rank < BY_CODE["pm10_1d_alarm"].rank
    assert not BY_CODE["pm10_1d_info"].alerts and BY_CODE["pm10_1d_warning"].alerts
    assert BY_CODE["dose_rate_warning"].below(250) == 237.5


# ------------------------------------------------------------------ thresholds, as they were
def test_one_high_hour_of_pm_is_no_warning():
    assert verdict(series("pm10", **HOURLY), frame([20] * 23 + [300], NOW, 1)) is None
    assert verdict(series("pm2_5", **HOURLY), frame([60] * 24, NOW, 1)) == ("warning", 50)
    assert verdict(series("pm2_5", **HOURLY), frame([60] * 10, NOW, 1)) is None  # too few hours for a mean
    assert verdict(series("pm2_5", **HOURLY), frame([60] * 72, NOW, 1)) == ("alarm", 50)


def test_daily_pm_alarm_needs_three_days():
    day = "2026-12-18T00:00Z"
    s = series("pm2_5", **DAILY)
    assert verdict(s, frame([40, 55, 60], day, 24)) == ("warning", 50)
    assert verdict(s, frame([51, 55, 60], day, 24)) == ("alarm", 50)
    assert verdict(s, frame([51, 55, 50], day, 24)) is None  # equal is not above
    assert verdict(s, frame([99, 99, 99], "2026-12-15T00:00Z", 24)) is None  # old


def test_a_daily_value_ages_from_the_end_of_its_day():
    """The label is the start of the day: 32 h after its end is 56 h after the label."""
    s, df = series("pm2_5", **DAILY), frame([60], "2026-12-18T00:00Z", 24)
    assert verdict(s, df, pd.Timestamp("2026-12-20T07:59Z")) == ("warning", 50)
    assert verdict(s, df, pd.Timestamp("2026-12-20T08:01Z")) is None


def test_gases():
    no2 = series("no2", **HOURLY)
    assert verdict(no2, frame([100, 210, 220], NOW, 1)) == ("warning", 150)
    assert verdict(no2, frame([205, 210, 220], NOW, 1)) == ("alarm", 200)
    gap = frame([205, 210, 220], NOW, 1)
    gap.loc[0, "ts"] -= pd.Timedelta(hours=3)
    assert verdict(no2, gap) == ("warning", 150)  # not consecutive
    assert verdict(series("o3", **HOURLY), frame([241], NOW, 1)) == ("alarm", 240)
    day = "2026-12-18T00:00Z"
    assert verdict(series("o3", **daily_max("max8h")), frame([300], day, 24)) is None  # only the target value: a line
    assert evaluate.how(BY_CODE["o3_8h_info"], series("o3", **daily_max("max8h"))) == "max"
    assert evaluate.how(BY_CODE["o3_1h_alarm"], series("o3", **daily_max("max8h"))) is None
    # a daily maximum of hourly means shows one hour above, never three on end
    assert verdict(series("no2", **daily_max("max1h")), frame([300] * 3, day, 24)) == ("warning", 150)


def test_citizen_sensors_and_models_raise_nothing():
    for kw in (
        {"official": False, **HOURLY},
        {"official": False, "statistic": "instant", "period": dt.timedelta(hours=1)},
    ):
        s = series("pm2_5", **kw)
        assert evaluate.applies(BY_CODE["pm2_5_1d_warning"], s)  # the line is theirs too
        assert verdict(s, frame([500] * 72, NOW, 1)) is None


def test_a_series_in_another_unit_is_not_judged():
    s = series("co", unit="ug/m3", quantity_unit="mg/m3", **HOURLY)
    assert not evaluate.may_alert(BY_CODE["no2_1h_alarm"], s)
    assert evaluate.may_alert(BY_CODE["no2_1h_alarm"], series("no2", unit="ug/m3", quantity_unit="ug/m3", **HOURLY))


def test_radiation():
    s = series("dose_rate", **READING)
    assert verdict(s, frame([90, 251], NOW, 0.5)) is None  # the warning needs an hour above (a probe test is shorter)
    assert verdict(s, frame([90, 251, 255, 260], NOW, 0.5)) == ("warning", 250)
    assert verdict(s, frame([251, 90, 255, 260], NOW, 0.5)) is None  # the hour begins again after a value below
    assert verdict(s, frame([90, 501], NOW, 0.5)) == ("alarm", 500)
    assert verdict(s, frame([501, 90], NOW, 0.5)) is None  # over again
    assert verdict(s, frame([90, 501], NOW - 7 * H, 0.5)) is None  # old


def test_a_corrected_value_replaces_the_first_one():
    s = series("dose_rate", **READING)
    first = frame([90] * 10 + [600], NOW, 0.5)
    fixed = pd.concat([first, frame([95], NOW, 0.5)], ignore_index=True)
    assert verdict(s, first) == ("alarm", 500) and verdict(s, fixed) is None


def test_river_thresholds_come_from_the_series():
    with_levels = series("discharge", meta={"high_water": [600.0, 905.0, 1180.0]}, **READING)
    assert verdict(with_levels, frame([950], NOW, 1)) == ("warning", 905)
    assert verdict(with_levels, frame([1200], NOW, 1)) == ("alarm", 1180)
    assert verdict(series("water_level", **READING), frame([9999], NOW, 1)) is None  # the station publishes none for it
    assert evaluate.threshold_of(BY_CODE["high_water_2"], series("discharge", meta={"high_water": [600.0]})) is None


def test_a_level_marked_by_its_owner_is_a_line_with_the_name_and_no_alert():
    marks = {"marked_levels": [{"name": "višje", "value": 40}]}
    marked = dataclasses.replace(series("water_level", meta=marks, **HOURLY), source="hrastnica")
    assert verdict(marked, frame([95], NOW, 1)) is None
    for lang, words in (("sl", "višje (po oznaki občine)"), ("en", "višje (as marked by the municipality)")):
        (line,) = engine._limits(RULES, marked, lang)
        assert (line["value"], line["label"], line["alerts"], line["basis_url"]) == (40, words, False, None)
    assert engine._limits(RULES, series("water_level", **HOURLY), "en") == []


def test_implausible_values_take_no_part():
    s = series("dose_rate", valid_min=0, valid_max=2000, **READING)
    assert verdict(s, frame([90, 99999], NOW, 0.5)) is None  # the newest plausible value is the one before
    # judged alone, the value before still stands; the engine holds such a series as suspect (see below)
    assert verdict(s, frame([501, 99999], NOW, 0.5)) == ("alarm", 500)


def test_period_start_hours_are_aligned_by_their_end():
    """EEA labels an hour by its start, ARSO by its end (D-004): the same hours give the same mean."""
    arso = frame([60] * 24, NOW, 1)
    eea = arso.assign(ts=arso["ts"] - H)
    by_end = evaluate.threshold(arso, BY_CODE["pm2_5_1d_warning"], series("pm2_5", **HOURLY), NOW)
    by_start = evaluate.threshold(
        eea, BY_CODE["pm2_5_1d_warning"], series("pm2_5", **{**HOURLY, "time_label": "period_start"}), NOW
    )
    assert by_end.t == by_start.t and by_end.fire == by_start.fire and by_end.fire[-1]


# ------------------------------------------------------------------ the life of an alert
def samples(points, clear_after=30 * MIN, fresh_for=6 * H, start=NOW, every=30 * MIN):
    """points: values against the threshold 250 with 5 % hysteresis, one every half hour."""
    s = Samples(fresh_for=fresh_for, clear_after=clear_after, evidence={"threshold": 250.0})
    for i, x in enumerate(points):
        s.add(start + i * every, float(x), x > 250, x < 237.5)
    s.last_t = s.t[-1] if s.t else None
    return s


def test_a_value_around_the_threshold_is_one_alert():
    s = samples([240, 251, 249, 252, 248, 251, 245, 253])  # never below 237.5
    (e,) = step(None, None, s, s.t[-1])
    assert e.opened_at == NOW + 30 * MIN and e.closed_at is None and e.peak_value == 253 and e.last_value == 253
    assert e.evidence == {"threshold": 250.0}


def test_an_alert_ends_after_staying_below():
    s = samples([260, 230, 255, 230, 231, 100])
    (e,) = step(None, None, s, s.t[-1])
    assert e.opened_at == NOW and e.closed_at == NOW + 90 * MIN  # the first value of the stay below
    assert e.reason == "cleared" and e.peak_value == 260
    # one value below is not a stay; the clock ends it when the value is still fresh
    one = samples([260, 230])
    (e,) = step(None, None, one, one.t[-1])
    assert e.closed_at is None and e.below_since == NOW + 30 * MIN
    (e,) = step(None, None, one, one.t[-1] + 31 * MIN)
    assert e.closed_at == NOW + 30 * MIN


def test_pass_by_pass_gives_what_one_pass_gives():
    points = [240, 260, 270, 230, 255, 230, 229, 228, 300, 100, 100]
    whole = step(None, None, samples(points), NOW + 5 * H)
    assert [(e.opened_at, e.closed_at) for e in whole] == [
        (NOW + 30 * MIN, NOW + 150 * MIN),
        (NOW + 4 * H, NOW + 270 * MIN),
    ]
    done, cur, after = [], None, None
    for n in range(1, len(points) + 1):
        s = samples(points[:n])
        got = step(cur, after, s, s.t[-1])
        for e in got:
            e.alert_id = e.alert_id or 1 + len(done)  # as if written
        done += [e for e in got if e.closed_at is not None]
        cur = got[-1] if got and got[-1].closed_at is None else None
        after = done[-1].closed_at if done else None
    assert [(e.opened_at, e.closed_at, e.peak_value) for e in done] == [
        (e.opened_at, e.closed_at, e.peak_value) for e in whole
    ]


def test_without_fresh_values_an_alert_waits_and_then_ends():
    s = samples([260])
    (e,) = step(None, None, s, NOW + 7 * H)  # max_age is 6 h
    assert e.closed_at is None and e.stale_since == NOW
    (e,) = step(e, None, Samples(fresh_for=6 * H), NOW + 25 * H)
    assert e.closed_at == NOW + 24 * H and e.reason == "no data"
    # values again: the mark goes
    e = Episode(opened_at=NOW, last_ts=NOW, last_value=260, peak_value=260, peak_ts=NOW, stale_since=NOW, alert_id=7)
    (e,) = step(e, None, samples([270], start=NOW + 8 * H), NOW + 8 * H)
    assert e.stale_since is None and e.last_value == 270 and e.alert_id == 7


def test_what_was_judged_is_not_judged_again():
    s = samples([260, 230, 230, 300])
    first, second = step(None, None, s, s.t[-1])
    assert first.closed_at == NOW + 30 * MIN and second.opened_at == NOW + 90 * MIN
    (again,) = step(None, first.closed_at, s, s.t[-1])  # the first one is in the table
    assert again.opened_at == second.opened_at
    assert step(second, None, s, s.t[-1]) == [second]  # nothing new: nothing changes


def test_the_newest_value_is_judged_again_for_it_may_be_corrected():
    (e,) = step(None, None, samples([90, 600]), NOW + 30 * MIN)
    e.alert_id = 1
    (e,) = step(e, None, samples([90, 95]), NOW + 30 * MIN)
    assert e.below_since == NOW + 30 * MIN and e.closed_at is None and e.peak_value == 600
    (e,) = step(e, None, samples([90, 95, 96]), NOW + 60 * MIN)
    assert e.closed_at == NOW + 30 * MIN


def test_flatline():
    rule = BY_CODE["flatline"]  # 12 equal values over at least 6 h
    s = series("dose_rate", **READING)
    values = [90, 91, 92] + [600] * 14 + [95]
    got = evaluate.flatline(frame(values, NOW, 0.5), rule, s, NOW)
    first = got.fire.index(True)
    assert got.t[first] == NOW - H  # the 13th equal value: 12 are not yet 6 h
    assert got.notes[got.t[first]]["run_start"] == (NOW - 7 * H).isoformat()
    (e,) = step(None, None, got, NOW)
    assert e.closed_at == NOW and e.evidence["value"] == 600  # ends with the first other value
    quick = evaluate.flatline(frame([50] * 30, NOW, 0.1), rule, s, NOW)  # 30 equal values in 3 h
    assert not any(quick.fire)
    # ozone on a winter night rests near nothing: equal values below the rule's floor are no fault
    assert rule.value == 10 and not any(evaluate.flatline(frame([2] * 30, NOW, 1), rule, s, NOW).fire)
    assert any(evaluate.flatline(frame([11] * 30, NOW, 1), rule, s, NOW).fire)


def test_range_and_stale():
    rule = BY_CODE["range"]
    out = evaluate.out_of_range(NOW, -3.0, 0.0, 2000.0, rule)
    assert out.fire == [True] and evaluate.out_of_range(NOW, 3.0, 0.0, None, rule).fire == [False]
    stale = BY_CODE["stale"]  # silent for 3 periods, at least 6 h
    assert evaluate.stale_limit(stale, dt.timedelta(hours=1)) == 6 * H
    assert evaluate.stale_limit(stale, dt.timedelta(days=1)) == 72 * H and evaluate.stale_limit(stale, None) == 6 * H
    assert evaluate.stale_limit(stale, None, 36.0) == 36 * H  # a well that reports once a day
    (e,) = step(None, None, evaluate.stale(NOW - 7 * H, 6 * H, NOW), NOW)
    assert e.opened_at == NOW - H and e.closed_at is None
    e.alert_id = 1
    assert step(e, None, evaluate.stale(NOW - 7 * H, 6 * H, NOW + H), NOW + H) == [e]  # still silent: nothing to write
    (e2,) = step(e, None, evaluate.stale(NOW + H, 6 * H, NOW + H), NOW + H)
    assert e2.closed_at == NOW + H and e2.reason == "cleared"
    (e3,) = step(e, None, evaluate.stale(NOW - 7 * H, 6 * H, NOW + pd.Timedelta(days=8)), NOW + pd.Timedelta(days=8))
    assert e3.reason == "still silent, see missing data" and e3.closed_at == NOW - 7 * H + evaluate.FORGET
    assert not any(evaluate.stale(NOW - pd.Timedelta(days=30), 6 * H, NOW).fire)  # ended long ago: nobody waits


# ------------------------------------------------------------------ on a database
def test_new_kinds_are_checked_in_the_table(tmp_path):
    rows = {r["code"]: r for r in csv.DictReader(table.TABLE.open(encoding="utf-8", newline=""))}

    def read(code, **change):
        path = tmp_path / "rules.csv"
        with path.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, table.COLUMNS)
            w.writeheader()
            w.writerow({**rows[code], **change})
        return table.read(path)[0]

    assert read("neighbour_pm").near_km == 30 and read("spike_temperature").least == 5
    for code, change, word in (
        ("neighbour_pm", {"near": ""}, "near"),
        ("neighbour_pm", {"near": "30 miles"}, "near"),
        ("spike_temperature", {"least": ""}, "least"),
        ("spike_temperature", {"persist": "2"}, "persist"),
        ("spike_temperature", {"quantity": "*"}, "names its quantities"),
        ("gap", {"value": "2"}, "share"),
        ("gap", {"class": "values"}, "class data"),
        ("jump_load", {"class": "data"}, "class values"),
    ):
        with pytest.raises(ValueError, match=word):
            read(code, **change)
    rule = read("neighbour_pm")  # what the table keeps comes back
    back = table._loaded(1, rule.code, rule.cls, rule.kind, rule.level, rule.selector(), rule.params(), "", "", "", "")
    assert (back.near_km, back.least, back.persist) == (30, 20, 24)


def calm(n, end, minutes=10, base=2.0, seed=1):
    """n readings with small steps, every ``minutes``, the last at end."""
    import numpy as np

    rng = np.random.default_rng(seed)
    t = [pd.Timestamp(end) - pd.Timedelta(minutes=minutes * i) for i in range(n)][::-1]
    return pd.DataFrame({"ts": t, "value": base + np.cumsum(rng.normal(0, 0.1, n))})


def test_a_spike_is_one_value_out_of_line_with_both_sides():
    rule = BY_CODE["spike_temperature"]  # 4 robust deviations, at least 5 degrees, 12 earlier steps
    df = calm(150, NOW)
    assert not any(evaluate.spike(df, rule, NOW).fire)  # a day of small steps
    df.loc[df.index[-3], "value"] += 9  # one reading 9 degrees off: up, and down again
    got = evaluate.spike(df, rule, NOW)
    assert [t for t, f in zip(got.t, got.fire, strict=True) if f] == [df["ts"].iloc[-3]]
    assert got.notes[df["ts"].iloc[-3]]["jump"] == pytest.approx(9, abs=0.5) and got.t[-1] == df["ts"].iloc[-2]
    step_up = calm(150, NOW)
    step_up.loc[step_up.index[-10] :, "value"] += 9  # a level that changes and stays: no spike
    assert not any(evaluate.spike(step_up, rule, NOW).fire)
    small = calm(150, NOW)
    small.loc[small.index[-3], "value"] += 3  # far beyond the usual steps, and below the least that counts
    assert not any(evaluate.spike(small, rule, NOW).fire)
    assert not evaluate.spike(df.tail(10), rule, NOW).t  # too few earlier steps to know what is usual
    old = calm(150, NOW)
    old.loc[old.index[-60], "value"] += 9  # ten hours ago: the measure, not judged any more
    assert not any(evaluate.spike(old, rule, NOW).fire)
    # a sensor of whole degrees: most steps are none, the scale is its resolution, not zero
    coarse = frame([15, 15, 16, 15, 15, 16, 16, 15] * 3 + [15, 22, 15, 15], NOW, 1 / 6)
    hit = evaluate.spike(coarse, rule, NOW)
    assert sum(hit.fire) == 1 and hit.notes[max(hit.notes)]["scale"] == 1
    rise = frame([11, 11, 12, 11, 11, 12, 12, 11] * 3 + [11, 16, 14, 13], NOW, 1 / 6)  # up, and partly down
    assert not any(evaluate.spike(rise, rule, NOW).fire)


def load(n, end, seed=3):
    """n quarter hours of a load that follows the hour of the day, the last at end."""
    import numpy as np

    rng = np.random.default_rng(seed)
    t = pd.date_range(end=pd.Timestamp(end), periods=n, freq="15min")
    hour = t.hour + t.minute / 60
    return pd.DataFrame({"ts": t, "value": 1600 + 400 * np.sin((hour - 8) / 24 * 2 * np.pi) + rng.normal(0, 15, n)})


def test_a_jump_is_a_level_that_changes_at_once_and_stays():
    rule = dataclasses.replace(BY_CODE["jump_load"], later=0)  # judged at once
    week = 9 * 96
    assert not any(evaluate.jump(load(week, NOW), rule, NOW).fire)
    df = load(week, NOW)
    df.loc[df.index[-1], "value"] = 347  # judged at once, not when the next value comes
    got = evaluate.jump(df, rule, NOW)
    assert got.fire[-1] and sum(got.fire) == 1 and got.notes[df["ts"].iloc[-1]]["to"] == 347
    df = load(week, NOW)
    df.loc[df.index[-10:-4], "value"] = 347  # and back: the way back is the end, not a second jump
    got = evaluate.jump(df, rule, NOW)
    assert sum(got.fire) == 6 and len(got.notes) == 1 and got.below[-4:] == [True] * 4
    df = load(week, NOW)
    df.loc[df.index[-120:], "value"] -= 1100  # a day later it is the new level
    got = evaluate.jump(df, rule, NOW)
    assert sum(got.fire) == 96 and got.clear_reason == "new level" and not got.fire[-1]
    small = load(week, NOW)
    small.loc[small.index[-1], "value"] += 95  # below the least that counts
    assert not any(evaluate.jump(small, rule, NOW).fire)
    hole = load(week, NOW).drop(index=range(week - 30, week - 4))
    hole.loc[hole.index[-4:], "value"] = 347  # over missing values nobody knows how fast it went
    assert not any(evaluate.jump(hole, rule, NOW).fire)
    assert not any(evaluate.jump(df.tail(60), rule, NOW).fire)  # too few earlier steps
    pump = load(week, NOW)
    pump["value"] = 0.0
    pump.loc[pump.index[-3:], "value"] = 180  # a pump that is switched on
    assert not any(evaluate.jump(pump, rule, NOW).fire)


def test_a_value_that_comes_before_it_is_complete_waits_for_the_next_one():
    rule = BY_CODE["jump_load"]
    assert rule.later == 1 and BY_CODE["jump_power_source"].later == 1 and BY_CODE["spike_pressure"].later == 0
    df = load(9 * 96, NOW)
    df.loc[df.index[-1], "value"] = 347
    got = evaluate.jump(df, rule, NOW)
    assert not any(got.fire) and got.t[-1] == df["ts"].iloc[-2] and got.last_t == df["ts"].iloc[-1]
    df.loc[df.index[-2], "value"] = 347  # it stays there with the next one
    got = evaluate.jump(df, rule, NOW)
    assert got.fire[-1] and sum(got.fire) == 1 and got.t[-1] == df["ts"].iloc[-2]


def test_an_alert_whose_value_was_corrected_says_so():
    rule = BY_CODE["jump_load"]
    df = load(9 * 96, NOW)
    df.loc[df.index[-4:], "value"] = 347
    (alert,) = evaluate.step(None, None, evaluate.jump(df, rule, NOW), NOW)
    assert alert.closed_at is None and alert.opened_at == df["ts"].iloc[-4]
    open_ = dataclasses.replace(alert, alert_id=1)
    right = evaluate.jump(load(9 * 96, NOW), rule, NOW)
    (end,) = evaluate.step(open_, None, right, NOW)
    assert end.closed_at is not None and end.reason == "value corrected"
    back = df.copy()
    back.loc[back.index[-2:], "value"] = load(9 * 96, NOW)["value"].iloc[-2:]  # a true fall, and back
    (end,) = evaluate.step(open_, None, evaluate.jump(back, rule, NOW), NOW)
    assert end.reason == "cleared"


def test_a_gap_is_counted_against_what_the_series_usually_delivers():
    rule = BY_CODE["gap"]  # more than half missing
    assert not evaluate.gap(30, 48, NOW, rule).fire[0]
    got = evaluate.gap(20, 48, NOW, rule)
    assert got.fire[0] and got.x[0] == pytest.approx(1 - 20 / 48, abs=1e-3)
    assert got.notes[NOW] == {"values": 20, "expected_values": 48.0}


def test_a_station_far_from_its_neighbours():
    rule = BY_CODE["neighbour_pm"]  # 4 robust deviations, at least 20 ug/m3, 24 hours, within 30 km
    assert rule.persist == 24
    hours = [NOW.floor("h") - H * i for i in range(27)][::-1]
    places = pd.DataFrame(
        [(i, i, "pm10", 14.5 + 0.02 * i, 46.05) for i in range(1, 7)]  # six stations a few km apart
        + [(7, 6, "pm10", 14.62, 46.05), (8, 8, "pm2_5", 14.5, 46.05), (9, 9, "pm10", 16.0, 46.05)],
        columns=["series_id", "entity_id", "quantity", "lon", "lat"],
    )
    rows = []
    for h, t in enumerate(hours):
        for i in range(1, 10):
            v = 20 + i % 3
            if i == 1 and h >= 1:
                v = 95  # stands apart from the second hour on
            if i == 1 and h == 10:
                continue  # an hour without a value: passed over, the row goes on
            if i == 3 and h != 12:
                v = 95  # apart too, but for one hour back among the others: its row begins anew
            if i == 8:
                v = 5  # another quantity: not a neighbour of anybody here
            rows.append((i, t, float(v)))
    means = pd.DataFrame(rows, columns=["series_id", "hour", "value"])
    got = evaluate.neighbour(means, places, rule)
    assert got[1].fire == [False] * 24 + [True] * 2 and got[1].below == [True] + [False] * 25
    assert got[1].t[24] == hours[25]  # the 24th hour with a value, an hour later for the one that is missing
    assert not any(got[3].fire)
    assert got[1].notes[hours[25]] == {
        "value": 95.0,
        "median": 21.5,
        "neighbours": 6,
    }  # 7 shares a station with 6, not with 1
    assert not any(got[2].fire)  # its neighbour's fault is not its own
    assert 9 not in got and 8 not in got  # nobody near; a quantity with no neighbours
    assert evaluate.neighbour(means, places.iloc[[0, 1, 2]], rule) == {}  # fewer than three neighbours: nothing


T0 = pd.Timestamp("2026-12-19T10:00Z")


class Store:
    """A schema with a few sources, quantities and series, and a way to add values as the loader does."""

    def __init__(self, schema, plain_rules=None):
        """``plain_rules`` (a path): the rules of the file without ``hold`` and ``together``. The tests of the
        engine use dose rates as plain readings; how the two conditions work is tested on its own."""
        self.schema = schema
        self.conn = schema.connect(autocommit=True)
        self.ids: dict[str, int] = {}
        c = self.conn
        for name in ("arso_live", "radioaktivnost", "sensor_community", "goriva", "eles_slovenija"):
            c.execute("INSERT INTO source (name, title, domain) VALUES (%s, %s, 'x')", [name, name])
        for q in quantities.read():
            if q["code"] in ("pm2_5", "dose_rate", "discharge", "water_level", "air_temperature", "fuel_price",
                             "electric_load", "electric_power", "wind_speed"):  # fmt: skip
                c.execute(
                    "INSERT INTO quantity (code, name_en, unit, valid_min, valid_max) VALUES (%s, %s, %s, %s, %s)",
                    [q["code"], q["name_en"], q["unit"], float(q["valid_min"]), float(q["valid_max"])],
                )
        c.execute(
            "INSERT INTO entity_type (code, name_en, geom_kind) VALUES ('monitoring_station', 'Station', 'point')"
        )
        if plain_rules is not None:
            rows = list(csv.DictReader(table.TABLE.open(encoding="utf-8", newline="")))
            for r in rows:
                r["hold"] = r["together"] = ""
            with plain_rules.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, table.COLUMNS)
                w.writeheader()
                w.writerows(rows)
        table.sync(c, plain_rules)

    def series(
        self, key, source, quantity, official=True, period=None, statistic="instant", label="instant", raw=None, at=None
    ):
        """``at``: the key of a series of the same station."""
        c = self.conn
        if at is not None:
            entity = c.execute("SELECT entity_id FROM series WHERE key = %s", [at]).fetchone()[0]
        else:
            entity = c.execute("INSERT INTO entity (type, name) VALUES ('monitoring_station', %s) RETURNING entity_id", [f"Station {key}"]).fetchone()[0]  # fmt: skip
        sid = c.execute(
            """INSERT INTO series (key, source_id, entity_id, quantity_id, unit, statistic, period, time_label, official, meta)
               SELECT %s, so.source_id, %s, q.quantity_id, q.unit, %s, %s, %s, %s, %s
                 FROM source so, quantity q WHERE so.name = %s AND q.code = %s RETURNING series_id""",
            [key, entity, statistic, period, label, official, json.dumps({"raw": raw or {}}), source, quantity],
        ).fetchone()[0]
        self.ids[key] = sid
        return sid

    def put(self, key, points, flag=0):
        """points: (minutes after T0, value)."""
        sid = self.ids[key]
        rows = [(sid, (T0 + m * MIN).to_pydatetime(), float(v), flag) for m, v in points]
        self.conn.cursor().executemany(
            "INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (series_id, ts) DO UPDATE SET value = EXCLUDED.value, flag = EXCLUDED.flag", rows)  # fmt: skip
        self.conn.execute(
            """INSERT INTO series_latest (series_id, ts, value, flag)
               SELECT series_id, ts, value, flag FROM obs WHERE series_id = %s ORDER BY ts DESC LIMIT 1
               ON CONFLICT (series_id) DO UPDATE SET ts = EXCLUDED.ts, value = EXCLUDED.value, flag = EXCLUDED.flag, updated_at = now()""",
            [sid],
        )

    def run(self, minutes, conn=None, **kw):
        from soca_fm.rules import engine

        return engine.run_pass(conn or self.conn, now=T0 + minutes * MIN, **kw)

    def alerts(self, where="true"):
        q = f"""SELECT r.code, a.state, a.opened_at, a.closed_at, a.peak_value, a.last_value, a.evidence, a.subject, a.title, a.class, a.level, a.text
                  FROM alert a JOIN rule r USING (rule_id) WHERE {where} ORDER BY a.opened_at, r.rule_id"""
        cols = (
            "rule",
            "state",
            "opened_at",
            "closed_at",
            "peak",
            "last",
            "evidence",
            "subject",
            "title",
            "class",
            "level",
            "text",
        )
        return [dict(zip(cols, row, strict=True)) for row in self.conn.execute(q)]

    def told(self):
        return [
            (r[0], r[1]["alert_id"])
            for r in self.conn.execute("SELECT kind, payload FROM job WHERE queue = 'notify' ORDER BY job_id")
        ]


@pytest.fixture
def store(db_schema, tmp_path):
    s = Store(db_schema, tmp_path / "plain_rules.csv")
    try:
        yield s
    finally:
        s.conn.close()


def test_sync_switches_off_and_never_deletes(store, tmp_path):
    c = store.conn
    assert c.execute("SELECT count(*) FROM rule WHERE enabled").fetchone()[0] == len(RULES)
    assert table.sync(c)["written"] == 3  # the fixture's plain rules: two dose rates and the common jump differ
    assert table.sync(c) == {"rules": len(RULES), "written": 0, "disabled": 0}
    loaded = {r.code: r for r in table.load(c)}
    for r in RULES:  # what the table holds is what the file says
        assert dataclass_without_id(loaded[r.code]) == dataclass_without_id(r)
    rows = [r for r in csv.DictReader(table.TABLE.open(encoding="utf-8", newline="")) if r["code"] != "dose_rate_alarm"]
    rows[0]["value"] = "45"
    path = tmp_path / "rules.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, table.COLUMNS)
        w.writeheader()
        w.writerows(rows)
    c.execute(
        "INSERT INTO rule (code, class, kind, level, selector, params) VALUES ('job_late', 'system', 'custom', 'warning', '{}', '{}')"
    )
    assert table.sync(c, path) == {"rules": len(RULES) - 1, "written": 1, "disabled": 1}
    assert c.execute("SELECT enabled FROM rule WHERE code = 'dose_rate_alarm'").fetchone()[0] is False
    assert c.execute("SELECT enabled FROM rule WHERE code = 'job_late'").fetchone()[0] is True  # not this file's
    assert table.sync(c)["written"] == 2  # back again: the value, and the rule switched on


def dataclass_without_id(rule):
    import dataclasses

    return dataclasses.replace(rule, rule_id=None)


def test_from_a_value_to_an_alert_and_its_end(store):
    store.series("rad:1", "radioaktivnost", "dose_rate")
    store.put("rad:1", [(0, 90), (30, 300), (60, 310)])
    stats = store.run(61)
    (a,) = store.alerts()
    assert (a["rule"], a["state"], a["class"], a["level"]) == ("dose_rate_warning", "open", "hazard", "warning")
    assert a["opened_at"] == T0 + 30 * MIN and a["peak"] == 310  # the time of the data, not of the pass
    assert a["evidence"]["threshold"] == 250 and a["evidence"]["rule"] == "dose_rate_warning"
    assert (
        a["title"] == "Station rad:1: Dose rate above the warning level"
        and a["subject"] == f"series:{store.ids['rad:1']}"
    )
    assert stats.n["opened"] == 1 and store.told() == [("alert_opened", 1)]
    assert store.run(62).n["opened"] == 0 and store.run(62, since=stats.started).n["updated"] == 0  # nothing new

    store.put("rad:1", [(90, 240)])  # in the band below the threshold: it stays
    store.run(91)
    assert store.alerts()[0]["state"] == "open" and store.alerts()[0]["last"] == 240
    store.put("rad:1", [(120, 100), (150, 101)])
    store.run(151)
    (a,) = store.alerts()
    assert a["state"] == "closed" and a["closed_at"] == T0 + 120 * MIN and a["evidence"]["closed_reason"] == "cleared"
    assert store.told() == [("alert_opened", 1), ("alert_closed", 1)]
    store.run(152)
    assert len(store.alerts()) == 1 and len(store.told()) == 2


def test_what_ended_before_anybody_looked_is_history_not_news(store):
    store.series("rad:1", "radioaktivnost", "dose_rate")
    store.put("rad:1", [(0, 300), (30, 90), (60, 91), (90, 92)])
    assert store.run(91).n["past"] == 1
    (a,) = store.alerts()
    assert a["state"] == "closed" and (a["opened_at"], a["closed_at"]) == (T0, T0 + 30 * MIN)
    assert store.told() == [] and store.run(92).n["past"] == 0 and len(store.alerts()) == 1


def test_a_river_climbs_its_ladder_one_alert_per_level(store):
    sid = store.series("hydro:7:discharge", "arso_live", "discharge", raw={"high_water": [100.0, 200.0, 300.0]})
    store.series("hydro:7:level", "arso_live", "water_level")  # the station's other quantity has no levels
    store.put("hydro:7:level", [(0, 2500)])
    climb = [
        (0, 50),
        (30, 150),
        (60, 250),
        (90, 350),
        (120, 310),
        (150, 240),
        (180, 230),
        (210, 120),
        (240, 60),
        (270, 55),
    ]
    for minute, value in climb:
        store.put("hydro:7:discharge", [(minute, value)])
        store.run(minute + 1)
    got = {a["rule"]: a for a in store.alerts()}
    assert set(got) == {"high_water_1", "high_water_2", "high_water_3"} and len(store.alerts()) == 3
    assert all(a["state"] == "closed" and a["subject"] == f"series:{sid}" for a in got.values())
    span = {k: ((a["opened_at"] - T0) / MIN, (a["closed_at"] - T0) / MIN) for k, a in got.items()}
    # each level from its first value above to its first value of the stay below (5 % under the level)
    assert span == {"high_water_1": (30, 240), "high_water_2": (60, 210), "high_water_3": (90, 150)}
    assert got["high_water_3"]["peak"] == 350 and got["high_water_1"]["peak"] == 350
    assert (
        got["high_water_2"]["evidence"]["escalated_from"] == 1
        and got["high_water_3"]["evidence"]["escalated_from"] == 2
    )
    # the news follows the top step: up, up, up, down from the top (the second goes on), and the end
    told = store.told()
    assert told[:3] == [("alert_opened", 1), ("alert_escalated", 2), ("alert_escalated", 3)]
    assert sorted(told[3:]) == [("alert_closed", 1), ("alert_closed", 2), ("alert_closed", 3)]
    still = [
        r[0]
        for r in store.conn.execute("SELECT payload->'still_open' FROM job WHERE kind = 'alert_closed' ORDER BY job_id")
    ]
    assert still == [2, 1, None]


def test_a_flood_seen_at_once_tells_of_its_top_step_only(store):
    store.series("hydro:7:discharge", "arso_live", "discharge", raw={"high_water": [100.0, 200.0, 300.0]})
    store.put("hydro:7:discharge", [(0, 50), (30, 350)])
    store.run(31)
    assert [a["rule"] for a in store.alerts()] == ["high_water_1", "high_water_2", "high_water_3"]
    top = store.conn.execute(
        "SELECT alert_id FROM alert a JOIN rule r USING (rule_id) WHERE r.code = 'high_water_3'"
    ).fetchone()[0]
    assert store.told() == [("alert_opened", top)]


def test_a_flat_lined_sensor_above_a_threshold_is_a_data_alert_and_no_hazard(store):
    store.series("rad:1", "radioaktivnost", "dose_rate")
    store.put("rad:1", [(0, 90), (30, 95)] + [(60 + 30 * i, 600) for i in range(14)])  # stuck for 6.5 h
    store.run(60 + 30 * 13 + 1)
    (a,) = store.alerts("a.state <> 'closed'")
    assert (a["rule"], a["class"]) == ("flatline_dose", "values") and a["evidence"]["suppresses"] == [
        "dose_rate_alarm",
        "dose_rate_warning",
    ]
    assert not store.alerts("a.class = 'hazard'") and store.told() == [("alert_opened", 1)]


def test_a_hazard_alert_raised_by_a_stuck_sensor_ends_when_the_sensor_is_found_out(store):
    store.series("rad:1", "radioaktivnost", "dose_rate")
    store.put("rad:1", [(-60, 300), (-30, 310), (0, 600)])
    store.run(1)
    assert [(a["rule"], a["state"]) for a in store.alerts()] == [
        ("dose_rate_warning", "open"),
        ("dose_rate_alarm", "open"),
    ]
    for i in range(1, 14):
        store.put("rad:1", [(30 * i, 600)])
        store.run(30 * i + 1)
    by = {a["rule"]: a for a in store.alerts()}
    assert by["flatline_dose"]["state"] == "open" and by["flatline_dose"]["evidence"]["run_start"] == T0.isoformat()
    # the alarm began with the stuck value: it ends. The warning is older: it waits for values it can trust
    assert (
        by["dose_rate_alarm"]["state"] == "closed"
        and by["dose_rate_alarm"]["evidence"]["closed_reason"] == "suspect data"
    )
    assert by["dose_rate_warning"]["state"] == "open" and "stale_since" in by["dose_rate_warning"]["evidence"]
    store.put("rad:1", [(30 * 14, 95)])  # it moves again
    store.run(30 * 14 + 1)
    by = {a["rule"]: a for a in store.alerts()}
    assert by["flatline_dose"]["state"] == "closed" and by["dose_rate_warning"]["state"] == "open"
    store.put("rad:1", [(30 * 15, 96)])
    store.run(30 * 15 + 1)
    assert {a["rule"]: a["state"] for a in store.alerts()}["dose_rate_warning"] == "closed"


def test_an_implausible_or_masked_value_is_a_data_alert_at_most(store):
    store.series("rad:1", "radioaktivnost", "dose_rate")
    store.series("rad:2", "radioaktivnost", "dose_rate")
    store.put("rad:1", [(0, 90), (30, 99999)])  # outside 0 to 2000
    store.put("rad:2", [(0, 90)])
    store.put("rad:2", [(30, 700)], flag=4)  # the provider says: invalid
    store.run(31)
    (a,) = store.alerts()
    assert (a["rule"], a["class"], a["subject"]) == ("range", "values", f"series:{store.ids['rad:1']}")
    assert a["evidence"]["suppresses"] == ["dose_rate_alarm", "dose_rate_warning"]
    store.put("rad:1", [(60, 95)])
    store.run(61)
    assert [a["state"] for a in store.alerts()] == ["closed"]


def test_a_value_marked_invalid_ends_the_alert_on_it_at_once(store):
    """A failed citizen sensor: its values are flagged from now on, and nobody is to be reminded of it."""
    store.series("rad:1", "radioaktivnost", "dose_rate")
    store.put("rad:1", [(0, 99999)])
    store.run(1)
    assert [(a["rule"], a["state"]) for a in store.alerts()] == [("range", "open")]
    store.put("rad:1", [(30, 99999)], flag=4)
    store.run(31)
    store.put("rad:1", [(60, 99999)], flag=4)
    store.run(61)
    assert [(a["rule"], a["state"]) for a in store.alerts()] == [("range", "closed")]
    assert store.alerts()[0]["evidence"]["closed_reason"] == "value marked invalid"


@pytest.mark.parametrize(
    "value, flag, reason", [(99999, 4, "value marked invalid"), (90, 0, "cleared"), (99999, 0, None)]
)
def test_an_alert_whose_value_moved_back_in_time_ends_with_what_is_there_now(store, value, flag, reason):
    """The times of a feed were put right by an hour: the value the alert saw last is gone from its time."""
    store.series("rad:1", "radioaktivnost", "dose_rate")
    store.put("rad:1", [(60, 99999)])
    store.run(61)
    store.conn.execute("DELETE FROM obs")
    store.conn.execute("DELETE FROM series_latest")
    store.put("rad:1", [(0, value)], flag=flag)
    store.run(120)
    store.run(121)
    (a,) = store.alerts()
    assert a["state"] == ("closed" if reason else "open") and a["evidence"].get("closed_reason") == reason
    assert a["opened_at"] == T0 + 60 * MIN and (a["closed_at"] is None or a["closed_at"] >= a["opened_at"])


def test_only_official_series_raise_hazard_alerts(store):
    store.series(
        "citizen:1",
        "sensor_community",
        "pm2_5",
        official=False,
        period=dt.timedelta(hours=1),
        statistic="mean",
        label="period_start",
    )
    store.put("citizen:1", [(60 * i, 500) for i in range(-80, 1)])
    store.run(1)
    assert store.alerts() == []


def test_two_evaluators_make_one_alert_and_tell_once(store):
    for i in range(20):
        store.series(f"rad:{i}", "radioaktivnost", "dose_rate")
        store.put(f"rad:{i}", [(0, 90), (30, 600)])
    conns = [store.schema.connect(autocommit=True) for _ in range(3)]
    errors = []

    def work(conn):
        try:
            store.run(31, conn=conn)
        except Exception as exc:  # the test fails below with what it was
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(c,)) for c in conns]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for c in conns:
        c.close()
    assert not errors
    got = store.alerts()
    assert len(got) == 40 and len({(a["rule"], a["subject"]) for a in got}) == 40
    assert len(store.told()) == 20 and {k for k, _ in store.told()} == {"alert_opened"}  # of the top step each


def test_a_well_that_reports_once_a_day_is_silent_after_a_day_and_a_half(store):
    store.conn.execute("UPDATE rule SET enabled = false WHERE kind IN ('gap', 'spike')")
    for key in ("well", "gauge"):
        store.series(key, "arso_live", "air_temperature")
        store.put(key, [(0, 9.0)])
    store.conn.execute("""UPDATE series SET meta = meta || '{"silent_after_h": 36}' WHERE key = 'well'""")
    store.run(24 * 60)
    assert [a["subject"] for a in store.alerts()] == [f"series:{store.ids['gauge']}"]
    store.run(37 * 60)
    got = {a["subject"]: a["opened_at"] for a in store.alerts()}
    assert got[f"series:{store.ids['well']}"] == T0 + 36 * 60 * MIN


def test_silence_of_a_series_and_of_a_whole_source(store):
    store.conn.execute(
        "UPDATE rule SET enabled = false WHERE kind IN ('gap', 'spike')"
    )  # their own tests: this one is about silence
    for i in range(12):
        store.series(f"t:{i}", "arso_live", "air_temperature", period=dt.timedelta(minutes=30))
        store.put(f"t:{i}", [(0, 5.0)])
    store.run(60)
    assert store.alerts() == []
    store.put("t:0", [(30 * i, 5.0 + i) for i in range(1, 30)])  # one goes on; the others fall silent, 6 h count
    for i in range(1, 12):
        store.put(f"t:{i}", [(30, 5.5)] if i < 3 else [(30 * k, 5.0 + k) for k in range(1, 30)])
    store.run(30 * 29)  # t:1 and t:2 silent since minute 30
    got = store.alerts()
    assert [(a["rule"], a["class"], a["opened_at"]) for a in got] == [("stale", "data", T0 + 390 * MIN)] * 2
    assert got[0]["title"] == "Station t:1: Air temperature: no new values"
    # ten more of the twelve fall silent together: that is the source, not the sensors
    store.put("t:0", [(30 * 60, 1.0)])
    store.put("t:1", [(30 * 60, 1.0)])
    stats = store.run(30 * 60 + 1)
    got = {a["subject"]: a for a in store.alerts("a.state <> 'closed'")}
    assert set(got) == {"source:arso_live", f"series:{store.ids['t:2']}"} and stats.n["stale_under_source"] == 9
    assert got["source:arso_live"]["title"] == "arso_live: 10 of 12 series without new values"
    assert [a["state"] for a in store.alerts(f"a.subject = 'series:{store.ids['t:1']}'")] == [
        "closed"
    ]  # its value came
    for i in range(12):
        store.put(f"t:{i}", [(30 * 61, 2.0)])
    store.run(30 * 61 + 1)
    assert store.alerts("a.state <> 'closed'") == []


def test_check_keeps_nothing(store, monkeypatch, capsys):
    from soca_fm import config
    from soca_fm.rules import cli

    store.series("rad:1", "radioaktivnost", "dose_rate")
    store.put("rad:1", [(0, 90), (30, 300), (60, 300), (90, 310)])  # an hour above: the warning's hold
    store.conn.execute("DELETE FROM rule")
    url = store.schema.url
    monkeypatch.setenv(
        "SOCA_FM_DATABASE_URL", f"{url}{'&' if '?' in url else '?'}options=-csearch_path%3D{store.schema.name},public"
    )
    config.reload()
    try:
        assert cli.main(["check", "--now", (T0 + 91 * MIN).isoformat()]) == 0
    finally:
        monkeypatch.undo()
        config.reload()
    out = capsys.readouterr().out
    assert '"opened": 1' in out and "Dose rate above the warning level" in out
    assert store.conn.execute(
        "SELECT (SELECT count(*) FROM rule), (SELECT count(*) FROM alert), (SELECT count(*) FROM job)"
    ).fetchone() == (0, 0, 0)


def test_a_replay_sees_no_value_before_its_time():
    """A daily mean carries the start of its day: on that morning nobody knows it yet."""
    s, df = series("pm2_5", **DAILY), frame([60], "2026-12-18T00:00Z", 24)
    rule = BY_CODE["pm2_5_1d_warning"]
    none = pd.Timedelta(0)
    assert not evaluate.threshold(df, rule, s, pd.Timestamp("2026-12-18T12:00Z"), none).t
    assert evaluate.threshold(df, rule, s, pd.Timestamp("2026-12-19T00:00Z"), none).fire == [True]
    # a reading is compared with readings: the daily mean of a river is not judged by its high-water levels
    daily_river = series("discharge", meta={"high_water": [1.0, 2.0, 3.0]}, **DAILY)
    assert evaluate.how(BY_CODE["high_water_1"], daily_river) is None


CLIMB = [(0, 50), (30, 150), (60, 250), (90, 350), (120, 310), (150, 240), (180, 230), (210, 120), (240, 60), (270, 55)]


def test_replay_writes_nothing_real_and_gives_one_alert_per_gauge_and_level(store):
    from soca_fm.rules import replay

    # the gauge's live series publishes the levels; the values of that day are in its archive series
    store.series("hydro:7:live", "arso_live", "discharge", raw={"high_water": [100.0, 200.0, 300.0]})
    store.series("hydro:7:hourly", "arso_live", "discharge", period=dt.timedelta(minutes=30), at="hydro:7:live")
    store.series(
        "hydro:7:daily",
        "arso_live",
        "discharge",
        period=dt.timedelta(days=1),
        statistic="mean",
        label="local_day",
        at="hydro:7:live",
    )
    store.series("rad:1", "radioaktivnost", "dose_rate")
    store.put("hydro:7:hourly", CLIMB)
    store.put("hydro:7:daily", [(-600, 400)])
    store.put("rad:1", [(30 * i, 90 + i % 3) for i in range(12)])
    store.conn.execute("DELETE FROM rule WHERE code = 'high_water_3'")  # the table is behind the file: the file counts
    with store.schema.connect(autocommit=True) as conn, pytest.raises(ValueError, match="no such rule"):
        replay.replay(conn, T0, T0 + H, codes=["range"])
    with store.schema.connect(autocommit=True) as conn:
        res = replay.replay(conn, T0 - H, T0 + 6 * H)
        assert conn.execute("SELECT count(*) FROM alert").fetchone()[0] == 3  # this connection's own tables
    assert res.passes == 15 and len(res.alerts) == 3
    span = {r.rule: ((r.opened_at - T0) / MIN, (r.closed_at - T0) / MIN) for r in res.alerts.itertuples()}
    assert span == {"high_water_1": (30, 240), "high_water_2": (60, 210), "high_water_3": (90, 150)}
    assert set(res.alerts["subject"]) == {f"series:{store.ids['hydro:7:hourly']}"}
    # nothing real: no alert, no message, and the rule that was missing from the table is still missing
    c = store.conn
    assert c.execute("SELECT (SELECT count(*) FROM alert), (SELECT count(*) FROM job)").fetchone() == (0, 0)
    assert c.execute("SELECT count(*) FROM rule WHERE code = 'high_water_3'").fetchone()[0] == 0
    with store.schema.connect(autocommit=True) as conn:  # of years with daily values only: the mean as a reading
        by_day = replay.replay(conn, T0 - 24 * H, T0 + 30 * H, 6 * H, ["high_water_3"], daily_means=True)
    daily = by_day.alerts[by_day.alerts["subject"] == f"series:{store.ids['hydro:7:daily']}"]
    assert list(daily["peak"]) == [400.0] and len(by_day.alerts) == 2  # and the gauge's half-hourly series
    assert daily["opened_at"].iloc[0] == (T0 - 600 * MIN) + 24 * H  # known when its day has ended
    rows = {r["rule"]: r for r in replay.summary(res)}
    assert (
        rows["high_water_3"]["alerts"] == 1
        and rows["high_water_3"]["series"] == 1
        and rows["high_water_3"]["most_at_once"] == 1
    )
    assert rows["dose_rate_alarm"]["alerts"] == 0 and rows["dose_rate_alarm"]["series"] == 1
    assert (
        rows["high_water_1"]["median"] == 210 * MIN and not rows["high_water_1"]["ready"]
    )  # 1 alert in 7 h is many a year
    text = replay.report(res)
    assert "| `high_water_2` | warning | 1 | 1 | 1 | 2.5 h | 0 |" in text and "Station hydro:7:live" in text
    assert (
        "Discharge above the third high-water level | 2026-12-19 11:30 | 2026-12-19 12:30 | 1.0 h | 350 | 300.0 | cleared |"
        in text
    )


def test_replay_pass_by_pass_is_the_live_engine(store, tmp_path, monkeypatch):
    """What the service wrote while the values came is what a replay finds afterwards."""
    from soca_fm import config
    from soca_fm.rules import cli

    store.series("hydro:7:live", "arso_live", "discharge", raw={"high_water": [100.0, 200.0, 300.0]})
    for minute, value in CLIMB:
        store.put("hydro:7:live", [(minute, value)])
        store.run(minute + 1)
    live = [(a["rule"], a["opened_at"], a["closed_at"]) for a in store.alerts()]
    url = store.schema.url
    monkeypatch.setenv(
        "SOCA_FM_DATABASE_URL", f"{url}{'&' if '?' in url else '?'}options=-csearch_path%3D{store.schema.name},public"
    )
    config.reload()
    out = tmp_path / "report.md"
    try:
        start, end = (T0 - H).isoformat(), (T0 + 6 * H).isoformat()
        assert (
            cli.main(
                [
                    "replay",
                    "--start",
                    start,
                    "--end",
                    end,
                    "--rules",
                    "high_water_1,high_water_2,high_water_3",
                    "--out",
                    str(out),
                ]
            )
            == 0
        )
    finally:
        monkeypatch.undo()
        config.reload()
    text = out.read_text(encoding="utf-8")
    for rule, opened, closed in live:
        assert f"| {opened:%Y-%m-%d %H:%M} | {closed:%Y-%m-%d %H:%M} |" in text, rule
    assert (
        text.count("| cleared |") == 3
        and "| `high_water_1` | warning | 1 | 1 | 1 | 3.5 h | 0 |" in text
        and "| 1 | 1 | **not ready** |" in text  # most at once, and the one alert of the real table
    )
    assert [(a["rule"], a["opened_at"], a["closed_at"]) for a in store.alerts()] == live


def test_worth_a_look_spares_the_transaction(store):
    s = Samples(fresh_for=6 * H)
    assert not alerts.worth_a_look(None, s, NOW)
    s.add(NOW, 300.0, True, False)
    assert alerts.worth_a_look(None, s, NOW)


def test_what_the_scheduler_found_stands_as_system_alerts(store, tmp_path, monkeypatch):
    import time

    from soca_fm.jobs import common as scheduler

    state = tmp_path / "state.json"
    monkeypatch.setattr(scheduler, "STATE", state)

    def says(problems, age_s=0.0):
        doc = {"at": time.time() - age_s, "host": "here", "alerts": {"open": problems}}
        state.write_text(json.dumps(doc), encoding="utf-8")

    assert store.run(0).n["scheduler_silent"] == 1 and store.alerts() == []  # no state file: nothing said
    seen = (T0 - 20 * MIN).timestamp()
    feed = {"level": "critical", "job": "arso_live", "title": "arso_live: no new data in 1 of 3 feeds", "since": seen}
    lag = {
        "level": "warning",
        "job": "loader",
        "title": "The loader is 20 min behind",
        "text": "7 notices",
        "since": seen,
    }
    says({"stale:arso_live": {**feed, "text": "air: nothing for 25 min."}, "loader_lag": lag})
    store.run(0)
    got = {a["subject"]: a for a in store.alerts()}
    assert set(got) == {"scheduler:stale:arso_live", "scheduler:loader_lag"}
    a = got["scheduler:stale:arso_live"]
    assert (a["rule"], a["class"], a["level"], a["state"]) == ("scheduler_alarm", "system", "alarm", "open")
    assert a["opened_at"] == T0 - 20 * MIN and a["title"] == feed["title"] and a["evidence"]["job"] == "arso_live"
    assert got["scheduler:loader_lag"]["rule"] == "scheduler_warning"
    assert store.told() == []  # the scheduler mails its problems itself: nobody is told twice
    says({"stale:arso_live": {**feed, "text": "air: nothing for 55 min."}, "loader_lag": lag})
    store.run(30)  # still there: nothing new, nobody told again
    assert len(store.alerts()) == 2 and store.told() == []
    says({"loader_lag": lag}, age_s=3600)  # the scheduler itself has stopped: its old file ends nothing
    assert store.run(40).n["scheduler_silent"] == 1 and len(store.alerts("a.state = 'open'")) == 2
    says({"loader_lag": {**lag, "level": "critical"}})  # one solved, the other grew
    store.run(60)
    by = {(a["rule"], a["state"]): a for a in store.alerts()}
    assert set(by) == {
        ("scheduler_alarm", "closed"),
        ("scheduler_warning", "closed"),
        ("scheduler_alarm", "open"),
    }
    assert by[("scheduler_alarm", "closed")]["closed_at"] == T0 + 60 * MIN
    assert by[("scheduler_alarm", "closed")]["evidence"]["closed_reason"] == "solved"
    assert by[("scheduler_alarm", "open")]["subject"] == "scheduler:loader_lag"


def test_a_radiation_warning_needs_an_hour_and_an_alarm_three_meters(db_schema):
    """The tuning after the replay of 2025: a probe test (one meter, half an hour) opens nothing;
    rain that holds three meters above the warning level for an hour opens three warnings; the alarm
    opens when the third meter goes above it, on all three, and not before."""
    store = Store(db_schema)  # the rules as the file has them
    try:
        for i in range(4):
            store.series(f"rad:{i}", "radioaktivnost", "dose_rate")

        def level(i, m):
            if i == 0 and m <= 30:
                return 600  # the yearly test of one probe
            if (i == 2 and m >= 210) or (i in (0, 1) and m >= 200):
                return 600
            if i in (1, 2, 3) and 60 <= m <= 150:
                return 300  # rain
            return 100

        def until(a, b):
            for i in range(4):
                store.put(f"rad:{i}", [(m, level(i, m)) for m in range(a, b + 1, 10)])

        until(0, 40)
        store.run(41)
        assert store.alerts() == []
        until(50, 160)
        store.run(161)
        got = store.alerts()
        assert {(a["rule"], a["opened_at"]) for a in got} == {("dose_rate_warning", T0 + 120 * MIN)} and len(got) == 3
        until(170, 205)  # two meters above the alarm level: not yet the network's alarm
        store.run(206)
        assert store.alerts("r.code = 'dose_rate_alarm'") == []
        until(210, 210)
        store.run(211)
        alarm = store.alerts("r.code = 'dose_rate_alarm'")
        assert {a["subject"] for a in alarm} == {f"series:{store.ids[f'rad:{i}']}" for i in range(3)}
        assert {a["opened_at"] for a in alarm} == {T0 + 210 * MIN} and alarm[0]["evidence"]["together"] == 3
    finally:
        store.conn.close()


def test_a_series_that_delivers_half_of_what_it_did_has_a_gap(store):
    for k in ("usual", "sparse", "silent"):
        store.series(f"g:{k}", "arso_live", "air_temperature")
    week = range(-9 * 24 * 60, -24 * 60, 30)  # every half hour for eight days
    for k in ("usual", "sparse", "silent"):
        store.put(f"g:{k}", [(m, 2 + (m // 30) % 7 * 0.3) for m in week])
    store.put("g:usual", [(m, 3.0 + (m // 30) % 5 * 0.2) for m in range(-24 * 60, 1, 30)])
    store.put("g:sparse", [(m, 3.0 + (m // 120) % 3 * 0.2) for m in range(-24 * 60, 1, 120)])  # one in four
    store.put("g:silent", [(m, 3.0 + (m // 30) % 5 * 0.2) for m in range(-24 * 60, -8 * 60, 30)])
    store.run(0)
    got = store.alerts("r.code = 'gap'")
    assert [a["subject"] for a in got] == [f"series:{store.ids['g:sparse']}"]  # the silent one is the stale rule's
    assert got[0]["title"] == "Station g:sparse: Air temperature: many values missing" and got[0]["peak"] > 0.5
    store.put("g:sparse", [(m, 3.0) for m in range(-24 * 60, 1, 30)])  # what was missing came after all
    store.run(1)
    assert [a["state"] for a in store.alerts("r.code = 'gap'")] == ["closed"]


def test_a_jump_of_nine_degrees_is_a_spike_and_suppresses_nothing_else(store):
    store.series("t:jumpy", "arso_live", "air_temperature")
    df = calm(150, T0)
    df.loc[df.index[-3], "value"] += 9  # judged when the value after it comes
    store.put("t:jumpy", [((t - T0) / MIN, v) for t, v in zip(df["ts"], df["value"], strict=True)])
    store.run(0)
    (a,) = store.alerts("r.code = 'spike_temperature'")
    assert a["class"] == "values" and a["state"] == "open" and a["evidence"]["jump"] == pytest.approx(9, abs=0.5)
    store.put("t:jumpy", [(10 * i, 2.0 + 0.05 * i) for i in range(1, 8)])  # an hour and more of calm
    store.run(70)
    assert [a["state"] for a in store.alerts("r.code = 'spike_temperature'")] == ["closed"]


def test_a_source_whose_series_all_jump_is_one_alarm(db_schema):
    """A report can put nearly every series of a source at zero and leave it there. The numbers are made up."""
    store = Store(db_schema)  # the rules as they are in the file, with ``together``
    try:
        keys = [f"e:{i}" for i in range(6)]
        for i, k in enumerate(keys):
            store.series(k, "eles_slovenija", "electric_load" if i < 5 else "electric_power", period="15 min",
                         statistic="mean", label="period_start")  # fmt: skip
            df = load(9 * 96, T0, seed=i)
            store.put(k, [((t - T0) / MIN, v) for t, v in zip(df["ts"], df["value"], strict=True)])
        store.run(0)
        assert store.alerts("r.kind = 'jump'") == []
        store.put("e:0", [(15, 0)])  # one alone
        store.run(16)
        assert store.alerts("r.kind = 'jump'") == []  # the newest value may not be complete
        store.put("e:0", [(30, 0)])  # its own warning, and somebody is told
        store.run(31)
        (a,) = store.alerts("r.kind = 'jump'")
        assert (a["rule"], a["level"], a["class"]) == ("jump_load", "warning", "values") and a["evidence"]["to"] == 0
        assert a["title"] == "Station e:0: Electric load: a sudden change of level"
        assert [w for w, _ in store.told()] == ["alert_opened"]
        assert a["opened_at"] == T0 + 15 * MIN and a["text"].startswith("In the 15 minutes from ")
        for k in keys[1:5]:
            store.put(k, [(15, 0), (30, 0)])
        store.run(32)
        (s,) = store.alerts("r.code = 'jump_power_source'")
        assert s["subject"] == "source:eles_slovenija" and s["level"] == "alarm" and s["evidence"]["together"] == 5
        assert s["opened_at"] == T0 + 15 * MIN
        assert len(store.alerts("r.code = 'jump_load'")) == 5  # each page shows it ...
        assert len(store.told()) == 2  # ... and nobody is told five times
        store.put(keys[5], [(15, 0), (30, 0)])  # the second file of the source
        store.run(33)
        (s,) = store.alerts("r.code = 'jump_power_source'")
        assert s["evidence"]["together"] == 6 and s["title"] == "eles_slovenija: 6 of 6 series jumped at once"
        for k in keys:
            store.put(k, [(15, 1800), (30, 1800), (45, 1800)])  # the provider corrects it
        store.run(46)
        ended = store.alerts("r.kind = 'jump'")
        assert {a["state"] for a in ended} == {"closed"}
        assert {a["evidence"]["closed_reason"] for a in ended} == {"value corrected"}
        assert [w for w, _ in store.told()] == ["alert_opened", "alert_opened", "alert_closed"]
    finally:
        store.conn.close()


def test_a_citizen_sensor_far_above_the_others_near_it(store):
    for i in range(6):
        store.series(f"pm:{i}", "sensor_community", "pm2_5", official=False)
        store.conn.execute(
            "UPDATE entity SET geom = ST_SetSRID(ST_MakePoint(%s, 46.05), 4326) "
            "WHERE entity_id = (SELECT entity_id FROM series WHERE key = %s)", [14.5 + 0.02 * i, f"pm:{i}"])  # fmt: skip
        store.put(f"pm:{i}", [(m, (95.0 if i == 0 and m > -25 * 60 else 15.0 + i)) for m in range(-27 * 60, 1, 10)])
    store.series("pm:official", "arso_live", "pm2_5", official=True)  # far above too: a street, not a fault
    store.conn.execute(
        "UPDATE entity SET geom = ST_SetSRID(ST_MakePoint(14.53, 46.06), 4326) "
        "WHERE entity_id = (SELECT entity_id FROM series WHERE key = 'pm:official')")  # fmt: skip
    store.put("pm:official", [(m, 90.0 if m > -25 * 60 else 16.0) for m in range(-27 * 60, 1, 60)])
    store.run(0)
    (a,) = store.alerts("r.code = 'neighbour_pm'")
    assert a["subject"] == f"series:{store.ids['pm:0']}" and a["evidence"]["neighbours"] == 6
    assert a["evidence"]["median"] == pytest.approx(18.5) and a["title"].endswith("far from the stations near it")


def test_a_series_in_another_unit_is_not_held_to_the_quantitys_range(store):
    store.series("t:kelvin", "arso_live", "air_temperature")
    store.series("t:celsius", "arso_live", "air_temperature")
    store.conn.execute("UPDATE series SET unit = 'K' WHERE key = 't:kelvin'")
    store.put("t:kelvin", [(0, 275.0)])
    store.put("t:celsius", [(0, 275.0)])
    store.run(1)
    assert [a["subject"] for a in store.alerts("r.code = 'range'")] == [f"series:{store.ids['t:celsius']}"]


def test_a_fuel_price_of_0_001_is_no_price_and_not_out_of_range(store):
    store.series("fuel:placeholder", "goriva", "fuel_price")
    store.series("fuel:typo", "goriva", "fuel_price")
    store.put("fuel:placeholder", [(0, 0.001)])  # a fuel the station does not sell (D-111)
    store.put("fuel:typo", [(0, 1020.0)])
    store.run(1)
    assert [a["subject"] for a in store.alerts("r.code = 'range'")] == [f"series:{store.ids['fuel:typo']}"]
    store.put("fuel:typo", [(60, 0.001)])  # the newest is no value: the alert ends at once, not days later
    store.run(61)
    assert all(a["state"] == "closed" for a in store.alerts("r.code = 'range'"))


def test_a_hazard_alert_is_also_an_event_with_its_start_and_end(store):
    c = store.conn
    c.execute("INSERT INTO event_type (code, name_en) VALUES ('threshold_exceedance', 'Threshold exceedance')")
    assert c.execute("SELECT access_class FROM source WHERE name = 'soca_rules'").fetchone() == (
        "public",
    )  # rules sync
    store.series("rad:1", "radioaktivnost", "dose_rate")
    c.execute("UPDATE series SET access_class = 'public' WHERE key = 'rad:1'")
    store.series("t:1", "arso_live", "air_temperature")
    store.put("rad:1", [(0, 90), (30, 300), (60, 310)])
    store.put("t:1", [(0, 99.0)])  # out of range: a data alert, and no event
    store.run(61)
    events = (
        "SELECT type, ext_id, t_start, t_end, severity, magnitude, access_class, attrs FROM event ORDER BY event_id"
    )
    ((kind, ext, start, end, severity, peak, cls, attrs),) = c.execute(events).fetchall()
    (a,) = store.alerts("a.class = 'hazard'")
    assert (kind, start, end, severity, peak, cls) == ("threshold_exceedance", a["opened_at"], None, 2, 310, "public")
    assert attrs["rule"] == "dose_rate_warning" and attrs["threshold"] == 250 and ext.startswith("alert:")
    store.put("rad:1", [(120, 100), (150, 101)])
    store.run(151)
    assert c.execute("SELECT count(*), max(t_end) FROM event").fetchone() == (1, T0 + 120 * MIN)  # the same row, ended


def test_times_go_to_the_database_in_microseconds():
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")  # pandas warns when it drops nanoseconds
        assert alerts._py(pd.Timestamp("2026-12-21T01:00:00.123456789Z")) == dt.datetime(
            2026, 12, 21, 1, 0, 0, 123456, tzinfo=dt.UTC
        )


# ------------------------------------------------------------------ warnings from forecasts (plan 13, step 17)
def quantile_frame(start, medians, spread=10.0):
    """Hourly quantiles around the medians: 0.1 and 0.9 lie ``spread`` away."""
    t = pd.date_range(start, periods=len(medians), freq="h", name="ts")
    return pd.DataFrame({0.1: [m - spread for m in medians], 0.5: medians, 0.9: [m + spread for m in medians]}, index=t)


def test_the_probability_of_a_reading_is_read_from_the_quantiles():
    river = series("discharge", meta={"high_water": [100.0, 200.0, 300.0]}, **READING)
    ahead = quantile_frame(NOW.ceil("h"), [80.0, 100.0, 105.0, 90.0])
    x = evaluate.expected(frame([80], NOW, 1), ahead, BY_CODE["high_water_1"], river, NOW, 0.5)
    assert x.threshold == 100 and x.p == pytest.approx(0.7)  # 105 is the median, 95 the 0.1 quantile
    assert x.first == NOW.ceil("h") + H and x.peak == 105 and x.peak_ts == NOW.ceil("h") + 2 * H
    # outside the quantiles only a bound is known: at most a tenth
    assert evaluate.expected(frame([80], NOW, 1), ahead, BY_CODE["high_water_2"], river, NOW, 0.5).p == pytest.approx(
        0.1
    )
    # steps that are over say nothing
    assert evaluate.expected(frame([80], NOW, 1), ahead, BY_CODE["high_water_1"], river, NOW + 9 * H, 0.5) is None


def test_the_mean_of_a_day_takes_the_measured_hours_with_it_and_three_days_need_three():
    pm = series("pm10", **HOURLY)
    past = frame([100] * 20, NOW.floor("h"), 1)
    ahead = quantile_frame(NOW.floor("h") + H, [100.0] * 72)
    day = evaluate.expected(past, ahead, BY_CODE["pm10_1d_warning"], pm, NOW, 0.5)
    assert day.p == pytest.approx(0.9) and day.first == NOW.floor("h") + H  # 20 measured hours already say it
    three = evaluate.expected(past, ahead, BY_CODE["pm10_1d_alarm"], pm, NOW, 0.5)
    assert three.first >= NOW.floor("h") + 40 * H and three.p >= 0.5  # not before three days are nearly full
    calm = evaluate.expected(
        past, quantile_frame(NOW.floor("h") + H, [20.0] * 72), BY_CODE["pm10_1d_alarm"], pm, NOW, 0.5
    )
    assert calm.p < 0.5


def test_a_forecast_rule_is_checked_in_the_table(tmp_path):
    row = next(
        r for r in csv.DictReader(table.TABLE.open(encoding="utf-8", newline="")) if r["code"] == "forecast_threshold"
    )
    for change, word in (({"level": "alarm"}, "level warning"), ({"value": "50"}, "probability"), ({"period": ""}, "period"), ({"quantity": "*"}, "quantities")):  # fmt: skip
        path = tmp_path / "rules.csv"
        with path.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, table.COLUMNS)
            w.writeheader()
            w.writerow({**row, **change})
        with pytest.raises(ValueError, match=word):
            table.read(path)


def test_a_warning_from_a_forecast_from_its_beginning_to_the_measured_alert(store, monkeypatch):
    pytest.importorskip("yaml")
    from soca_fm.forecast import serve, targets
    from soca_fm.rules import cap

    c = store.conn
    sid = store.series("gauge", "arso_live", "discharge", raw={"high_water": [100.0, 200.0, 300.0]})
    doc = {
        "quantiles": [0.1, 0.5, 0.9], "reference": "naive",
        "groups": {"rivers": {"enabled": True, "step": "1h", "horizon": 72, "context": 48, "min_context": 24, "max_stale": 6,
                              "season": 24, "every": "6h", "models": ["naive"], "shown": "naive",
                              "select": [{"source": "arso_live", "keys": ["gauge"]}]}},
    }  # fmt: skip
    t = targets.parse(doc)
    monkeypatch.setattr(targets, "load", lambda: t)
    monkeypatch.setattr(serve, "membership", lambda conn: {sid: "rivers"})
    model = c.execute("INSERT INTO model (name, version, kind) VALUES ('naive', '1', 'baseline') RETURNING model_id").fetchone()[0]  # fmt: skip

    def issue(minutes, medians):
        at = T0 + minutes * MIN
        run = c.execute(
            "INSERT INTO forecast_run (model_id, issue_time, inputs, status) VALUES (%s, %s, %s, 'done') RETURNING run_id",
            [model, at.to_pydatetime(), json.dumps({"groups": {"rivers": {}}})],
        ).fetchone()[0]
        for h, m in enumerate(medians, 1):
            for q, d in ((100, -10), (500, 0), (900, 10)):
                c.execute("INSERT INTO forecast_value (run_id, series_id, valid_ts, q, value) VALUES (%s, %s, %s, %s, %s)",
                          [run, sid, (at + h * H).to_pydatetime(), q, m + d])  # fmt: skip

    def coming():
        return store.alerts("r.kind = 'forecast_exceedance'")

    store.put("gauge", [(0, 50)])
    issue(0, [60, 80, 95])
    store.run(1)
    assert coming() == []  # the first level lies inside the band, with less than a half

    issue(360, [60, 110, 120])
    store.put("gauge", [(360, 55)])
    store.run(361)
    (a,) = coming()
    told = a["evidence"]["expected"]
    assert a["state"] == "open" and a["level"] == "warning" and a["class"] == "hazard"
    assert "expected above the first high-water level" in a["title"]
    assert told["rule"] == "high_water_1" and told["peak"] == 120 and told["probability"] == 0.9
    assert pd.Timestamp(told["from"]) == T0 + 360 * MIN + 2 * H
    assert store.told() == []  # nobody is notified of a forecast
    assert c.execute("SELECT count(*) FROM event").fetchone()[0] == 0  # and it is no event
    assert not cap.eligible({"class": "hazard", "level": "warning", "kind": "forecast_exceedance"})
    store.run(362)
    assert len(coming()) == 1

    # the next run expects more: the same warning, in new words
    issue(720, [150, 220, 230])
    store.put("gauge", [(720, 90)])
    store.run(721)
    (a,) = coming()
    assert (
        a["evidence"]["expected"]["rule"] == "high_water_2"
        and "second" in a["title"]
        and a["evidence"]["threshold"] == 200
    )

    # the first level is measured: the second is still ahead
    store.put("gauge", [(750, 150)])
    store.run(751)
    (a,) = coming()
    assert a["state"] == "open"
    # and when the highest is measured, nothing is left to expect
    store.put("gauge", [(780, 310)])
    store.run(781)
    (a,) = coming()
    assert a["state"] == "closed" and a["evidence"]["closed_reason"] == "measured" and a["evidence"]["measured_alert"]


def test_a_group_that_does_worse_than_naive_warns_of_nothing_until_it_does_better(store, monkeypatch):
    pytest.importorskip("yaml")
    from soca_fm.forecast import serve, targets

    c = store.conn
    sid = store.series("gauge", "arso_live", "discharge", raw={"high_water": [100.0, 200.0, 300.0]})
    group = {"enabled": True, "step": "1h", "horizon": 72, "context": 48, "min_context": 24, "max_stale": 6, "season": 24,
             "every": "6h", "models": ["naive", "clever"], "shown": "clever",
             "select": [{"source": "arso_live", "keys": ["gauge"]}]}  # fmt: skip
    t = targets.parse({"quantiles": [0.1, 0.5, 0.9], "reference": "naive", "groups": {"rivers": group}})
    monkeypatch.setattr(targets, "load", lambda: t)
    monkeypatch.setattr(serve, "membership", lambda conn: {sid: "rivers"})
    model = c.execute("INSERT INTO model (name, version, kind) VALUES ('clever', '1', 'ml') RETURNING model_id").fetchone()[0]  # fmt: skip

    def issue(minutes):
        at = T0 + minutes * MIN
        run = c.execute(
            "INSERT INTO forecast_run (model_id, issue_time, inputs, status) VALUES (%s, %s, %s, 'done') RETURNING run_id",
            [model, at.to_pydatetime(), json.dumps({"groups": {"rivers": {}}})],
        ).fetchone()[0]
        for h in range(1, 4):
            for q, v in ((100, 110), (500, 120), (900, 130)):
                c.execute("INSERT INTO forecast_value (run_id, series_id, valid_ts, q, value) VALUES (%s, %s, %s, %s, %s)",
                          [run, sid, (at + h * H).to_pydatetime(), q, v])  # fmt: skip

    def scored(days_ago, mae, origin="live"):
        c.execute(
            "INSERT INTO forecast_score (model_id, series_id, issue_date, lead_bucket, origin, target_group, n, n_all, mae, mae_ref) "
            "VALUES (%s, %s, %s, 1, %s, 'rivers', 6, 6, %s, 1.0)",
            [model, sid, (T0 - days_ago * 24 * H).date(), origin, mae],
        )

    def coming():
        return [
            (a["state"], a["evidence"].get("closed_reason")) for a in store.alerts("r.kind = 'forecast_exceedance'")
        ]

    for d in range(1, 7):  # six bad days are too few to judge by
        scored(d, 2.0)
    scored(40, 9.0)  # too long ago, and a back-test: neither counts
    scored(8, 0.1, "backtest")
    store.put("gauge", [(0, 50)])
    issue(0)
    store.run(1)
    assert coming() == [("open", None)]

    scored(7, 2.0)  # the seventh
    assert serve.worse_than_reference(c, t, T0.to_pydatetime()) == {"rivers": pytest.approx(-1.0)}
    store.run(20)
    ended = ("closed", "forecast worse than naive")
    assert coming() == [ended]
    issue(360)
    store.put("gauge", [(360, 50)])
    store.run(361)
    assert coming() == [ended]  # the next run opens nothing either

    c.execute("UPDATE forecast_score SET mae = 0.5 WHERE origin = 'live'")
    store.run(380)
    assert coming() == [ended, ("open", None)]


def test_a_warning_from_a_forecast_ends_when_the_next_forecast_is_calm(store, monkeypatch):
    pytest.importorskip("yaml")
    from soca_fm.rules import engine

    # the life of the alert alone: one sample per run, at its time of issue
    rule = next(r for r in table.load(store.conn) if r.kind == "forecast_exceedance")
    sid = store.series("gauge", "arso_live", "discharge")
    who = alerts.Subject(f"series:{sid}", "expected", "", sid)

    def run(hours, p):
        s = Samples(last_t=T0 + hours * H, fresh_for=pd.Timedelta(rule.max_age), clear_reason="no longer expected")
        s.add(T0 + hours * H, 100.0, p >= rule.value, p < rule.below(rule.value))
        alerts.apply(store.conn, rule, who, s, T0 + hours * H, None, False)
        return [a["state"] for a in store.alerts()]

    assert run(0, 0.6) == ["open"]
    assert run(6, 0.4) == ["open"]  # between 0.35 and 0.5: it stays
    assert run(12, 0.3) == ["closed"]
    assert store.alerts()[0]["evidence"]["closed_reason"] == "no longer expected"
    assert run(18, 0.6) == ["closed", "open"]
    assert engine._due(rule, T0, {}) is True


def test_a_citizen_sensor_far_from_its_neighbours_is_judged_when_its_day_comes_late(store):
    keys = [f"arso:aq:E{i}:pm2_5:1h" for i in range(4)]
    for i, k in enumerate(keys):
        store.series(k, "arso_live", "pm2_5")
        store.conn.execute(
            "UPDATE entity SET geom = ST_SetSRID(ST_MakePoint(%s, 46.05), 4326) WHERE entity_id = "
            "(SELECT entity_id FROM series WHERE key = %s)",
            [14.5 + 0.02 * i, k],
        )
        store.put(k, [(m, 10 + i) for m in range(0, 24 * 60 + 1, 60)])
    cit = "sensor_community:7:pm25"
    store.series(cit, "sensor_community", "pm2_5", official=False)
    store.conn.execute(
        "UPDATE entity SET geom = ST_SetSRID(ST_MakePoint(14.53, 46.06), 4326) WHERE entity_id = "
        "(SELECT entity_id FROM series WHERE key = %s)",
        [cit],
    )
    store.run(24 * 60)  # the day passes, nothing from the citizen yet
    assert not store.alerts("r.code = 'neighbour_pm'")
    store.put(cit, [(m, 650) for m in range(0, 24 * 60 + 1, 15)])  # the whole day, a day and a half late
    store.run(60 * 60)
    got = store.alerts("r.code = 'neighbour_pm'")
    assert len(got) == 1 and got[0]["opened_at"] < T0 + 24 * 60 * MIN
    store.run(61 * 60)
    assert len(store.alerts("r.code = 'neighbour_pm'")) == 1  # judged once, not again
