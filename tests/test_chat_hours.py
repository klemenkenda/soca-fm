"""A part of a day in the analyses of the helper (D-209): a night, a morning, and the days when the clock changes."""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")

sys.path.insert(0, str(Path(__file__).parent))
from test_api import app, twin  # noqa: E402, F401  (fixtures)
from test_chat import DAYS, MADE_UP, answer, conn, one, shut  # noqa: E402, F401  (fixtures)

from soca_fm.auth.access import Access  # noqa: E402
from soca_fm.chat import words  # noqa: E402
from soca_fm.chat.tools import Desk  # noqa: E402

NOW = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
NIGHT = {"first_day": "2026-01-01", "first_hour": 22, "last_day": "2026-01-02", "last_hour": 6}
RAIN, CARS = 700, 701


def desk(conn, lang="en", now=NOW):  # noqa: F811
    return Desk(conn, Access(user_id=20, role="viewer", via="session"), lang, now=now)


def series(conn, number, key, unit, statistic, label, first, n, period="1 hour", every="1 hour"):  # noqa: F811
    """A public series with ``n`` values of 1 from ``first`` (UTC) on."""
    conn.execute(
        "INSERT INTO series (series_id, key, source_id, entity_id, quantity_id, variable, unit, statistic, period, time_label, "
        "kind, official, access_class) OVERRIDING SYSTEM VALUE VALUES (%s, %s, 1, 1, 1, 'x', %s, %s, %s, %s, 'measured', true, 'public')",
        [number, key, unit, statistic, period, label],
    )
    conn.execute(
        "INSERT INTO obs (series_id, ts, value) SELECT %s, %s::timestamptz + i * %s::interval, 1 FROM generate_series(0, %s) i",
        [number, first, every, n - 1],
    )


def read(d, ids, kind="summary", **when):
    return d.run("analyse", {"kind": kind, "series_ids": ids, **when})


def test_a_night_goes_over_midnight_in_local_time(conn):  # noqa: F811
    d = desk(conn)
    got = read(d, [2], **NIGHT)
    v = got["results"][0]["values"]
    # 21:00 to 4:00 UTC: the value of the hour h after 1 January is 2 + h / 2
    assert (v["n"], v["n_expected"], v["min"], v["max"]) == (8, 8, "12.5 °C", "16.0 °C")
    assert v["from"].startswith("2026-01-01T22:00") and v["to"].startswith("2026-01-02T06:00") and "total" not in v
    assert got["these_hours"] == "2026-01-01 22:00 to 2026-01-02 06:00, local time" and d.notes == []
    text = "Between 22:00 and 06:00 it was {r1.min} to {r1.max}."
    assert words.fill(text, d.results, "?", d.names, "en", d.days, d.counts).endswith("12.5 °C to 16 °C.")
    with pytest.raises(words.NotFromData):
        words.fill("It was 22 °C at 6.", d.results, "?", d.names, "en", d.days, d.counts)


@pytest.mark.parametrize(("label", "first"), [("period_start", 5), ("period_end", 6), ("instant", 5)])
def test_which_value_belongs_to_an_hour(conn, label, first):  # noqa: F811
    series(conn, RAIN, "arso_live:x:rain", "mm", "sum", label, "2026-05-01T00:00Z", 48)
    d = desk(conn)
    # 7 to 10 in summer time is 5 to 8 UTC
    v = read(d, [RAIN], first_day="2026-05-01", first_hour=7, last_hour=10)["results"][0]["values"]
    assert (v["n"], v["n_expected"], v["total"]) == (3, 3, "3.0 mm")
    assert dt.datetime.fromisoformat(v["first_at"]).astimezone(dt.UTC).hour == first


def test_a_value_of_several_hours_lies_wholly_within(conn):  # noqa: F811
    series(conn, RAIN, "arso_live:x:rain", "mm", "sum", "period_end", "2026-05-01T00:00Z", 16, "3 hours", "3 hours")
    v = read(desk(conn), [RAIN], first_day="2026-05-01", first_hour=7, last_hour=12)["results"][0]["values"]
    assert (v["n"], v["n_expected"]) == (1, 1) and "T11:00" in v["last_at"]  # 6 to 9 UTC


@pytest.mark.parametrize(("day", "night"), [("2026-03-28", 7), ("2026-10-24", 9), ("2026-05-01", 8)])
def test_the_night_when_the_clock_changes(conn, day, night):  # noqa: F811
    series(conn, RAIN, "arso_live:x:rain", "mm", "sum", "period_start", f"{day}T00:00Z", 72)
    after = str(dt.date.fromisoformat(day) + dt.timedelta(days=1))
    got = read(desk(conn), [RAIN], first_day=day, first_hour=22, last_day=after, last_hour=6)
    v = got["results"][0]["values"]
    assert (v["n"], v["n_expected"], v["total"]) == (night, night, f"{night}.0 mm")


def test_counts_without_a_step_add_up_and_rates_do_not(conn):  # noqa: F811
    when = dict(first_day="2026-05-01", first_hour=7, last_hour=10)
    series(conn, CARS, "x:cars", "{vehicles}", "instant", "instant", "2026-05-01T00:00Z", 192, None, "15 minutes")
    series(conn, CARS + 1, "x:rate", "{vehicles}/h", "instant", "instant", "2026-05-01T00:00Z", 48)
    v, rate = (r["values"] for r in read(desk(conn), [CARS, CARS + 1], "compare", **when)["results"][:2])
    assert (v["n"], v["n_expected"], v["total"]) == (12, 12, 12.0) and "total" not in rate


def test_no_values_are_never_a_zero(conn):  # noqa: F811
    series(conn, CARS, "x:cars", "{vehicles}", "instant", "instant", "2026-05-01T00:00Z", 24, None)
    when = {"first_day": "2026-07-01", "first_hour": 6, "last_hour": 10}
    d = desk(conn)
    got = read(d, [CARS], **when)
    assert got["no_values_for_these_hours"] == [CARS]
    assert not {"n", "total", "mean"} & set(got["results"][0]["values"])
    with pytest.raises(words.NotFromData):
        words.fill("There were 0 cars.", d.results, "?", d.names, "en", d.days, d.counts)
    asked = "How many cars were there on the morning of 1 July 2026?"
    call = (
        "analyse",
        {"kind": "summary", "series_ids": [2], "first_day": "2025-07-01", "first_hour": 6, "last_hour": 10},
    )
    turn, _ = one(conn, call, answer("0 cars."), question=asked)
    assert turn["written_by"] == "server" and "no values" in turn["text"]
    assert "Hours: from 1 July 2025 at 06:00 to 1 July 2025 at 10:00." in turn["text"]


def test_missing_values_are_said(conn):  # noqa: F811
    conn.execute("DELETE FROM obs WHERE series_id = 2 AND ts IN ('2026-01-01T22:00Z', '2026-01-01T23:00Z')")
    call = ("analyse", {"kind": "summary", "series_ids": [2], **NIGHT})
    turn, model = one(conn, call, answer("Up to {r1.max} between 22:00 and 6:00."))
    assert turn["written_by"] == "model" and turn["text"].endswith("there are 6 of 8 expected values.")
    assert "not_all_values_of_these_hours" in model.text
    turn, _ = one(conn, call, answer("Up to {r1.max} from 22:00 to 06:00, {r1.n} of {r1.n_expected} values."))
    assert turn["text"] == "Up to 16 °C from 22:00 to 06:00, 6 of 8 values."
    beside = ("latest", {"series_ids": [4]})
    turn, _ = one(conn, call, beside, answer("Now {r2.last}."))
    assert "expected" not in turn["text"]


@pytest.mark.parametrize(
    ("lang", "text", "added"),
    [
        ("sl", "Med 22.00 in 6.00 je bilo do {r1.max}.", False),
        ("sl", "V noči, med 22. in 6. uro, je bilo do {r1.max}.", False),
        ("en", "Between 22.00 and 6.00 it was up to {r1.max}.", False),
        ("en", "From {r1.from} to {r1.to} it was up to {r1.max}.", False),
        ("sl", "V izbranem delu noči je bilo do {r1.max}.", True),
    ],
)
def test_the_answer_always_names_its_hours(conn, lang, text, added):  # noqa: F811
    call = ("analyse", {"kind": "summary", "series_ids": [2], **NIGHT})
    asked = "Kako toplo je bilo v noči na 2. januar 2026, med 22. in 6. uro?"
    turn, _ = one(conn, call, answer(text, lang=lang), lang=lang, question=asked)
    assert turn["written_by"] == "model" and "16 °C" in turn["text"]
    assert turn["text"].endswith("\nUre: od 1. 1. 2026 ob 22:00 do 2. 1. 2026 ob 06:00.") is added
    assert added or "\n" not in turn["text"]


def test_a_time_of_the_hours_is_known_with_a_point_too():
    clock = {(22, 0), (6, 0)}
    assert not any(c.isdigit() for c in words._without_times("med 22.00 in 6.00", clock))
    for other in ("med 21.00 in 5.00", "in 6.00 mm"):
        assert any(c.isdigit() for c in words._without_times(other, clock))


def test_what_has_no_hours_and_what_cannot_be_asked(conn):  # noqa: F811
    d = desk(conn)
    day = {"first_day": "2026-01-01", "first_hour": 6, "last_hour": 10}
    assert "it has no hours" in read(d, [19], **day)["error"] and d.hours_tried
    series(conn, RAIN, "x:samples", "mm", "instant", "instant", "2026-01-01T00:00Z", 5, None, "1 day")
    assert "it has no hours" in read(d, [RAIN], **day)["error"]
    assert "last_day is the day after" in read(d, [2], first_day="2026-01-01", first_hour=22, last_hour=6)["error"]
    assert (
        "24 at most" in read(d, [2], first_day="2026-01-01", last_day="2026-01-09", first_hour=6, last_hour=9)["error"]
    )
    assert "only for summary and compare" in read(d, [2], "trend", **day)["error"]
    assert "give first_day" in read(d, [2], first_hour=6)["error"]
    assert "not come yet" in read(d, [2], first_day="2027-01-01", first_hour=6)["error"]


def test_of_closed_series_the_model_gets_no_count(conn):  # noqa: F811
    call = ("analyse", {"kind": "summary", "series_ids": [MADE_UP], **NIGHT})
    turn, model = one(conn, ("series_of", {"source": "sunseed"}), call, answer("Up to {r1.max}."), user=21)
    assert turn["written_by"] == "model" and turn["why"] == "hidden" and "kW" in turn["text"]
    told = [json.loads(m["content"]) for m in model.sent[-1]["messages"] if m["role"] == "tool"][-1]
    assert "values" not in told["results"][0] and "n_expected" in told["results"][0]["values_not_shown_to_you"]


def test_a_part_of_a_day_is_not_told_from_whole_days(conn):  # noqa: F811
    asked = {"question": "How warm was it in the night to 2 January 2026?"}
    whole = ("analyse", {"kind": "summary", "series_ids": [2], **DAYS})
    hours = ("analyse", {"kind": "summary", "series_ids": [2], **NIGHT})
    turn, model = one(conn, whole, answer("Up to {r1.max}."), hours, answer("Up to {r2.max}."), **asked)
    assert "your results are of whole days" in model.text
    assert (
        turn["text"].startswith("Up to 16 °C.\nHours: from 1 January 2026 at 22:00") and turn["written_by"] == "model"
    )
    turn, _ = one(conn, whole, answer("Up to {r1.max}."), **asked)  # said to the end: our words, with the days
    assert turn["written_by"] == "server" and "Period:" in turn["text"]
    for fine in ("The lowest was {r1.min}, at {r1.min_at}.",):
        assert one(conn, whole, answer(fine), **asked)[0]["written_by"] == "model"
    by = ("analyse", {"kind": "by", "period": "hour", "series_ids": [2], **DAYS})
    turn, _ = one(conn, whole, by, answer("The mean was {r1.mean}, highest at {r2.highest}."), **asked)
    assert turn["written_by"] == "model"


@pytest.mark.parametrize(
    ("question", "is_part"),
    [
        ("Koliko avtomobilov je v noči z 10. na 11. december 2020 naštel števec?", True),
        ("Koliko dežja je padlo včeraj zjutraj?", True),
        ("Kakšna je bila temperatura med 6. in 9. uro?", True),
        ("How cold was it last night?", True),
        ("Rain between 06:00 and 10:00 yesterday", True),
        ("Good evening, how warm was it yesterday?", False),
        ("Dobro jutro, kako toplo je bilo včeraj?", False),
        ("Kakšna bo temperatura jutri?", False),
        ("Kakšen je bil pretok od 6. do 9. maja?", False),
        ("Is the flow between 5 and 9 normal?", False),
    ],
)
def test_the_words_for_a_part_of_a_day(question, is_part):
    assert words.part_of_day(question) is is_part
