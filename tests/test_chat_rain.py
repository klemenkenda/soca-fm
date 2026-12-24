"""How much rain fell, from a running total that begins anew at 06 and 18 UTC (D-209). All values are invented."""

from __future__ import annotations

import datetime as dt
import random
import sys
from pathlib import Path

import pandas as pd
import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")

sys.path.insert(0, str(Path(__file__).parent))
from test_api import app, twin  # noqa: E402, F401  (fixtures)
from test_chat import answer, conn, one, shut  # noqa: E402, F401  (fixtures)

from soca_fm.auth.access import Access  # noqa: E402
from soca_fm.chat import rain, words  # noqa: E402
from soca_fm.chat.tools import Desk  # noqa: E402

RUNNING, POLLED, DAILY = 710, 711, 712


def readings(per_half_hour, first="2026-05-01T06:00Z", n=96, without=()):
    """The running total of a station with this rain in each half hour (a number, or by the time of its end)."""
    out, total = {}, 0.0
    for at in pd.date_range(pd.Timestamp(first) + rain.NEAR, periods=n, freq="30min"):
        if (at - rain.NEAR).hour in (6, 18) and (at - rain.NEAR).minute == 0:
            total = 0.0
        total += per_half_hour(at) if callable(per_half_hour) else per_half_hour
        out[at] = round(total, 3)
    return pd.Series({at: v for at, v in out.items() if f"{at:%d %H:%M}" not in without}, dtype=float)


def fell(total, lo, hi):
    return rain.fallen(total, pd.Timestamp(lo), pd.Timestamp(hi))


def test_the_rain_of_a_time_over_the_restarts():
    got = fell(readings(0.5), "2026-05-01T10:00Z", "2026-05-02T10:00Z")
    assert got.whole and got.amount == pytest.approx(24.0)
    assert got.parts == ((pd.Timestamp("2026-05-01T10:00Z"), pd.Timestamp("2026-05-02T10:00Z")),)


def test_what_is_missing_between_two_readings_loses_nothing():
    got = fell(readings(0.5, without=("01 12:00", "01 12:30", "01 13:00")), "2026-05-01T10:00Z", "2026-05-01T15:00Z")
    assert got.whole and got.amount == pytest.approx(5.0)


def test_without_the_reading_at_the_restart_it_is_at_least():
    got = fell(readings(0.5, without=("01 18:00",)), "2026-05-01T10:00Z", "2026-05-01T20:00Z")
    assert not got.whole and got.amount == pytest.approx(9.5)
    assert [(a.hour, b.hour, b.minute) for a, b in got.parts] == [(10, 17, 30), (18, 20, 0)]


def test_a_reading_near_an_edge_stands_for_it_and_the_times_say_so():
    total = readings(0.5)
    total.index = total.index + pd.Timedelta(minutes=10)
    total = total[[t.hour not in (6, 18) or t.minute > 10 for t in total.index]]
    got = fell(total, "2026-05-01T10:00Z", "2026-05-01T14:00Z")
    assert got.whole and [t.minute for t in got.parts[0]] == [10, 10]


def test_an_edge_far_from_a_reading_is_not_known_unless_nothing_fell_around_it():
    without = [f"01 {h:02d}:{m:02d}" for h in (9, 10, 11) for m in (0, 30)]
    wet = fell(readings(0.5, without=without), "2026-05-01T10:15Z", "2026-05-01T14:00Z")
    assert not wet.whole and wet.amount == pytest.approx(2.0) and wet.parts[0][0].hour == 12
    dry = fell(readings(0.0, without=without), "2026-05-01T10:15Z", "2026-05-01T14:00Z")
    assert dry.whole and dry.amount == 0


def test_a_total_that_falls_at_another_time_is_not_used():
    total = readings(0.5)
    total.loc["2026-05-01T12:00Z":] -= 1.5
    assert not fell(total, "2026-05-01T10:00Z", "2026-05-01T15:00Z").usable
    nothing = fell(readings(0.5)[:0], "2026-05-01T10:00Z", "2026-05-01T15:00Z")
    assert nothing.parts == () and not nothing.whole


@pytest.fixture
def station(conn):  # noqa: F811
    """A station with the live rain and ARSO's daily amount, at place 1."""

    def put(number, source, key, variable, statistic, label, period, values):
        conn.execute(
            "INSERT INTO series (series_id, key, source_id, entity_id, quantity_id, variable, unit, statistic, period, time_label, "
            "kind, official, access_class) OVERRIDING SYSTEM VALUE SELECT %s, %s, source_id, 1, (SELECT quantity_id FROM quantity "
            "WHERE code = 'precipitation'), %s, 'mm', %s, %s, %s, 'measured', true, 'public' FROM source WHERE name = %s",
            [number, key, variable, statistic, period, label, source],
        )
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)",
                [(number, t, v) for t, v in values.items()],
            )
        conn.execute(
            "UPDATE series SET first_ts = %s, last_ts = %s, n_obs = %s WHERE series_id = %s",
            [min(values.index), max(values.index), len(values), number],
        )

    conn.execute(
        "INSERT INTO quantity (code, name_en, name_sl, unit) VALUES ('precipitation', 'Precipitation', 'Padavine', 'mm') "
        "ON CONFLICT DO NOTHING"
    )
    conn.execute(
        "INSERT INTO source (name, title, domain, publisher, access_class) VALUES ('arso_meteo', 'Archive', 'weather', 'ARSO', 'public')"
    )

    def make(total):
        put(RUNNING, "arso_live", "arso:obs:TOWN:tp_12h_acc", "tp_12h_acc", "instant", "instant", None, total)
        put(POLLED, "arso_live", "arso:obs:TOWN:rr_val", "rr_val", "instant", "instant", None, total * 0 + 0.1)
        day = pd.Series({pd.Timestamp("2026-05-03T00:00Z"): 7.5})
        put(
            DAILY, "arso_meteo", "arso:meteo:daily:1:padavine_klima", "padavine_klima", "sum", "local_day", "1 day", day
        )
        return conn

    return make


def ask(d, ids=(RUNNING,), kind="summary", **when):
    return d.run("analyse", {"kind": kind, "series_ids": list(ids), **when})


def desk(conn):  # noqa: F811
    return Desk(
        conn, Access(user_id=20, role="viewer", via="session"), "en", now=dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
    )


DAY = {"first_day": "2026-05-02", "last_day": "2026-05-02"}


def test_a_whole_day_and_beside_it_arsos_own_of_other_hours(station):
    got = ask(desk(station(readings(0.5, n=150))), **DAY)
    ours, theirs = (r["values"] for r in got["results"])
    assert ours["total"] == "24.0 mm" and not {"mean", "max", "min", "n"} & set(ours)
    assert ours["from"].startswith("2026-05-02T00:00") and ours["to"].startswith("2026-05-03T00:00")
    assert theirs["total"] == "7.5 mm" and "of other hours" in got["results"][1]["this_is"]
    # 7 to 7 by the clock of winter is 8 to 8 in May
    assert theirs["from"].startswith("2026-05-02T08:00") and theirs["to"].startswith("2026-05-03T08:00")


def test_hours_have_only_the_rain(station):
    got = ask(desk(station(readings(0.5))), first_day="2026-05-02", first_hour=6, last_hour=10)
    assert got["results"][0]["values"]["total"] == "4.0 mm" and len(got["results"]) == 1
    assert "n_expected" not in got["results"][0]["values"] and "no_values_for_these_hours" not in got


def test_at_least_is_said_once_and_the_known_times_below(station):
    c = station(readings(0.5, n=150, without=("02 06:00",)))
    call = ("analyse", {"kind": "summary", "series_ids": [RUNNING], **DAY})
    for text in ("It was {r1.at_least} on 2 May 2026.", "It was at least {r1.at_least} on 2 May 2026."):
        turn, model = one(c, call, answer(text))
        assert turn["written_by"] == "model" and turn["text"].startswith("It was at least 23.5 mm on 2 May 2026.")
        assert "Station 1: it is not known how much rain fell from 2 May 2026 at 07:30 to 08:00." in turn["text"]
    turn, _ = one(c, call, answer("It was {r1.total}."))
    assert turn["written_by"] == "server" and "at least 23.5 mm" in turn["text"]


def test_the_times_that_are_not_known():
    total = readings(0.0, n=96, without=[f"01 {h:02d}:{m:02d}" for h in range(12, 19) for m in (0, 30)])
    got = fell(total, "2026-05-01T10:00Z", "2026-05-02T04:00Z")
    assert [(a.hour, a.minute, b.hour) for a, b in got.gaps] == [(11, 30, 18)]
    open_end = fell(total, "2026-05-01T10:00Z", "2026-05-01T16:00Z")
    assert open_end.gaps == ((pd.Timestamp("2026-05-01T11:30Z"), pd.Timestamp("2026-05-01T16:00Z")),)
    assert fell(total[:0], "2026-05-01T10:00Z", "2026-05-01T16:00Z").gaps[0][1].hour == 16


def test_a_short_gap_at_an_edge_is_named_too():
    """The restart lies a few minutes after the beginning, and the last reading before it is too old to stand for it."""
    total = readings(0.5, without=("01 17:00", "01 17:30", "01 18:00"))
    got = fell(total, "2026-05-01T17:50Z", "2026-05-01T20:00Z")
    assert got.gaps == ((pd.Timestamp("2026-05-01T17:50Z"), pd.Timestamp("2026-05-01T18:00Z")),)
    end = fell(readings(0.5, without=("01 20:00", "01 20:30")), "2026-05-01T18:00Z", "2026-05-01T20:15Z")
    assert end.gaps == ((pd.Timestamp("2026-05-01T19:30Z"), pd.Timestamp("2026-05-01T20:15Z")),)


def test_what_is_not_whole_always_names_a_gap():
    rng = random.Random(5)
    seen = 0
    for _ in range(300):
        share = rng.choice((0.02, 0.1, 0.3))
        total = readings(lambda at: rng.choice((0, 0, 0.2)))
        total = total[[rng.random() < share for _ in total]]
        lo = pd.Timestamp("2026-05-01T12:00Z") + pd.Timedelta(minutes=5 * rng.randrange(250))
        hi = lo + pd.Timedelta(minutes=rng.choice((30, 60, 120, 600, 1440)))
        got = rain.fallen(total, lo, hi)
        assert got.whole is not bool(got.gaps) and all(a < b for a, b in got.gaps)
        seen += not got.whole
    assert seen > 50


def test_the_day_is_named_once_and_ends_at_24():
    at = [dt.datetime(2026, 5, 1, h, 30, tzinfo=dt.UTC) for h in (4, 6)]
    assert words.of_rain("Kraj", [(at[0], at[1])], True, True, True, "sl") == (
        "Kraj: ni znano, koliko dežja je padlo od 1. 5. 2026 ob 06:30 do 08:30."
    )
    midnight = dt.datetime(2026, 5, 1, 22, tzinfo=dt.UTC)
    assert words.of_rain("Kraj", [(at[0], midnight)], True, True, True, "sl").endswith("ob 06:30 do 24:00.")
    assert "2. 5. 2026" in words.of_rain("Kraj", [(at[0], midnight + dt.timedelta(hours=1))], True, True, True, "sl")


def test_of_several_parts_the_outer_ends_are_not_told(station):
    d = desk(station(readings(0.5, n=150, without=("02 06:00",))))
    assert set(ask(d, **DAY)["results"][0]["values"]) == {"at_least"}


def test_no_zero_where_a_part_is_not_known(station):
    c = station(readings(0.0, n=150, without=("02 06:00",)))
    call = ("analyse", {"kind": "summary", "series_ids": [RUNNING], **DAY})
    turn, _ = one(c, call, answer("There were 0 mm of rain."))
    assert turn["written_by"] == "server" and "0 mm" not in turn["text"]
    turn, model = one(c, call, answer("No rain was measured in the part that has values."))
    assert turn["written_by"] == "model" and "In the rest of the time no rain was measured." in turn["text"]
    assert "never 0 mm" in model.text


def test_all_of_a_dry_day_is_zero(station):
    call = ("analyse", {"kind": "summary", "series_ids": [RUNNING], **DAY})
    turn, _ = one(
        station(readings(0.0, n=150)), call, answer("On 2 May 2026 it was {r1.total}, from {r1.from} to {r1.to}.")
    )
    assert "it was 0 mm" in turn["text"] and "\n" not in turn["text"]


def test_a_station_that_is_not_regular_gives_no_amount(station):
    total = readings(0.5, n=150)
    total.loc["2026-05-02T12:00Z":"2026-05-02T18:00Z"] -= 3
    got = ask(desk(station(total)), **DAY)
    assert (
        not {"total", "at_least"} & set(got["results"][0]["values"])
        and "not regular" in got["rain"][0]["how_to_say_it"]
    )


def test_what_a_running_total_has_not_and_what_the_polled_one_is_not_for(station):
    d = desk(station(readings(0.5)))
    for kind in ("by", "trend", "extremes", "usual"):
        assert "running total" in ask(d, kind=kind, **DAY)["error"]
    assert "error" not in ask(d, kind="gaps", **DAY)
    uses = {
        s["series_id"]: s.get("use", "")
        for s in d.run("series_of", {"place": 1, "quantity": "precipitation"})["series"]
    }
    assert "gives the amount" in uses[RUNNING] and "not for amounts" in uses[POLLED] and uses[DAILY] == ""


def test_with_a_river_it_is_the_rain_of_each_hour(station):
    d = desk(station(readings(0.5, n=150)))
    got = ask(d, (RUNNING, POLLED), "correlation", first_day="2026-05-01", last_day="2026-05-04")
    assert "error" not in got
    line = next(b for b in d.blocks if b["type"] == "chart")["series"][0]
    assert {p[1] for p in line["points"][1:-2] if p[1] is not None} == {1.0}
