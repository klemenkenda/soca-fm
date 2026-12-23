"""The road weather feed that writes local time and marks it as UTC (offline): every reading is stored once, at the
instant it was taken, whatever the feed does."""

import json

import pandas as pd
import pytest

from soca_fm.ingest import nap

FEED = "weather_drsi2"
MIN = pd.Timedelta(minutes=1)


def utc(text):
    return pd.Timestamp(text, tz="UTC")


def marked(true, repaired):
    """What the feed writes for an instant: the local clock with the mark of UTC, or, repaired, UTC."""
    return true if repaired else true.tz_convert("Europe/Ljubljana").tz_localize(None).tz_localize("UTC")


def polls(start, hours, *, stuck=(), repaired_from=None, silent=(), restart_at=(), step=15):
    """Four stations that measure every 10 minutes, read every 15. ``stuck``: (from, to), the feed repeats its last
    answer; ``silent``: (from, to), station 1 repeats its last reading; ``restart_at``: the poller starts anew."""
    clock, stored, true_of, last, last_1 = {}, [], {}, None, None
    for n in range(int(hours * 60 / step)):
        now = utc(start) + n * step * MIN + pd.Timedelta(seconds=7)
        taken = (now - 8 * MIN).floor("10min")
        rows = []
        for st in range(1, 5):
            true = taken + pd.Timedelta(seconds=st)
            if st == 1:
                if silent and utc(silent[0]) <= now < utc(silent[1]):
                    true = last_1 or true
                last_1 = true
            written = marked(true, repaired_from is not None and now >= utc(repaired_from))
            rows.append((f"nap:{FEED}:{st}:airTemperature", written, float(true.timestamp())))
        if stuck and utc(stuck[0]) <= now < utc(stuck[1]) and last is not None:
            rows = last
        last = rows
        if any(abs(now - utc(t)) < step * MIN / 2 for t in restart_at):
            clock = json.loads(json.dumps(clock))  # through the file of the state
        got = nap.right_times(pd.DataFrame(rows, columns=["series_id", "timestamp", "value"]), now, clock)
        stored.append(got)
        true_of.update({(s, v): pd.Timestamp(v, unit="s", tz="UTC") for s, _t, v in rows})
    return pd.concat(stored), clock


def check(df):
    """The value of a reading is its instant: one stored time each, and the right one."""
    assert (df["timestamp"] == pd.to_datetime(df["value"], unit="s", utc=True)).all()
    assert (df.groupby(["series_id", "value"])["timestamp"].nunique() == 1).all()


@pytest.mark.parametrize("start", ["2026-12-23 10:00", "2027-07-01 10:00"])
def test_local_time_marked_as_utc_is_read_as_local(start):
    df, clock = polls(start, 6)
    check(df)
    assert clock["local"] is True


@pytest.mark.parametrize("start", ["2026-12-23 08:00", "2027-07-01 08:00"])
@pytest.mark.parametrize("hours", [1, 2, 5])
def test_a_feed_that_stands_still_stores_nothing_twice(start, hours):
    begin = utc(start) + 60 * MIN
    end = begin + hours * 60 * MIN
    df, clock = polls(start, hours + 4, stuck=(f"{begin:%F %T}", f"{end:%F %T}"), restart_at=[f"{begin + 45 * MIN:%F %T}"])
    check(df)
    assert clock["local"] is True


@pytest.mark.parametrize("start", ["2026-12-23 08:00", "2027-07-01 08:00"])
def test_a_repaired_feed_is_seen_at_once_and_after_a_restart(start):
    begin = f"{utc(start) + 120 * MIN:%F %T}"
    df, clock = polls(start, 8, repaired_from=begin, restart_at=[f"{utc(start) + 240 * MIN:%F %T}"])
    check(df)
    assert clock["local"] is False


def test_a_repaired_feed_may_stand_still_too():
    df, clock = polls("2026-12-23 08:00", 10, repaired_from="2026-12-23 10:00", stuck=("2026-12-23 12:00", "2026-12-23 15:00"))
    check(df)
    assert clock["local"] is False


@pytest.mark.parametrize("start", ["2027-10-30 21:00", "2027-03-27 21:00"])
@pytest.mark.parametrize("repaired", [None, "2027-01-01 00:00"])
def test_both_changes_of_the_clock(start, repaired):
    if repaired:  # a repair seen before that night
        clock_of = {"local": False}
        now, rows = utc(start), []
        for n in range(40):
            at = now + n * 15 * MIN
            row = pd.DataFrame([(f"nap:{FEED}:{s}:x", at - 8 * MIN, 1.0) for s in range(4)], columns=["series_id", "timestamp", "value"])
            rows.append((nap.right_times(row, at, clock_of)["timestamp"] == at - 8 * MIN).all())
        assert all(rows) and clock_of["local"] is False
    else:
        df, clock = polls(start, 10)
        check(df)
        assert clock["local"] is True


def test_standing_still_through_the_repeated_hour():
    # the clock shows 02:.. twice; what stopped in the first pass is not read as the second one later
    df, _ = polls("2027-10-30 22:00", 9, stuck=("2027-10-31 00:40", "2027-10-31 03:30"))
    check(df)
    df, _ = polls("2027-10-30 22:00", 9, silent=("2027-10-31 00:40", "2027-10-31 05:30"))
    check(df)


def test_one_station_with_an_old_time_decides_nothing():
    df, clock = polls("2026-12-23 08:00", 6, silent=("2026-12-23 08:30", "2026-12-23 13:00"))
    check(df)
    old = pd.DataFrame([(f"nap:{FEED}:3:x", utc("2026-11-05 17:19:47"), 1.0)] + [(f"nap:{FEED}:{s}:x", utc("2026-12-23 14:52"), 1.0) for s in (1, 2, 4)],
                       columns=["series_id", "timestamp", "value"])  # fmt: skip
    got = nap.right_times(old, utc("2026-12-23 14:00"), clock)
    assert list(got["timestamp"]) == [utc("2026-11-05 16:19:47")] + [utc("2026-12-23 13:52")] * 3 and clock["local"] is True


def test_a_value_without_a_time_of_its_own_keeps_ours():
    now, clock = utc("2026-12-23 14:00"), {}
    df = pd.DataFrame([(f"nap:{FEED}:1:x", now, 1.0), (f"nap:{FEED}:2:x", now + 52 * MIN, 1.0)], columns=["series_id", "timestamp", "value"])
    assert list(nap.right_times(df, now, clock)["timestamp"]) == [now, now - 8 * MIN]
    assert len(clock["known"]) == 1
