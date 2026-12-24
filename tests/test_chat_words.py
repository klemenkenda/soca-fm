"""The words of the helper's answers (D-205): no number and no direction that is not computed."""

from __future__ import annotations

import datetime as dt
import json

import pytest

from soca_fm.chat.words import NotFromData, Result, Value, fill, number, own, shown, told

AT = dt.datetime(2026, 7, 1, 12, 30, tzinfo=dt.UTC)
OPEN = {
    "r1": Result(
        "PM10, Testno",
        "PM10, Testno",
        {"max": Value(1234.56, "µg/m³"), "max_at": Value(AT, form="time"), "n": Value(720)},
    )
}
HIDDEN = {"r1": Result("Zaprti vir", "Zaprti vir", {"mean": Value(41.7, "MW"), "last": Value(98.6, "MW")}, hidden=True)}


def test_our_numbers_go_into_the_words():
    text = "The highest PM10 was {r1.max}, on {r1.max_at}."
    assert fill(text, OPEN, "How high was PM10?", [], "en") == (
        "The highest PM10 was 1,235 µg/m³, on 1 July 2026 at 14:30."
    )
    assert fill("Največ {r1.max}, {r1.max_at}.", OPEN, "?", [], "sl") == "Največ 1.235 µg/m³, 1. 7. 2026 ob 14:30."


@pytest.mark.parametrize(
    "text",
    [
        "It was 57 at most.",
        "It was {r1.max}, about 3,5 more than usual.",
        "{r2.max}",
        "{r1.price}",
        "{r1.max",
        "{r1.__class__}",
        "It has doubled.",
        "Vrednost se je podvojila.",
    ],
)
def test_other_numbers_are_refused(text):
    with pytest.raises(NotFromData):
        fill(text, OPEN, "How high was it?", [], "en")


def test_numbers_of_the_question_and_of_names_may_stand():
    said = fill("PM2.5 since 2020 at Testno 2: {r1.n} values.", OPEN, "PM2,5 since 2020?", ["Testno 2"], "en")
    assert said == "PM2.5 since 2020 at Testno 2: 720 values."


@pytest.mark.parametrize("text", ["It rose to {r1.last}.", "It is above the mean.", "Vrednost pada.", "See the chart."])
def test_nothing_the_model_says_about_a_hidden_result_is_used(text):
    with pytest.raises(NotFromData):
        fill(text, HIDDEN, "?", [], "en")
    with pytest.raises(NotFromData):  # nor beside an open one
        fill(text, {**HIDDEN, "r2": OPEN["r1"]}, "?", [], "en")


def test_a_hidden_result_is_told_without_values_and_written_by_us():
    sent = json.dumps(told("r1", HIDDEN["r1"]))
    assert "41" not in sent and "98" not in sent and "MW" not in sent and "Zaprti" not in sent
    assert json.loads(sent)["values_not_shown_to_you"] == ["last", "mean"]
    assert own(HIDDEN, "en") == "Zaprti vir: mean: 41.7 MW."
    assert own({"r1": Result("Prazno", "Prazno", {})}, "sl") == "Prazno: ni vrednosti."


def test_how_values_read():
    assert [number(x, "en") for x in (0.0, 0.01234, -5.25, 12.0, 3, 1234567)] == [
        "0", "0.0123", "−5.25", "12", "3", "1,234,567",
    ]  # fmt: skip
    assert shown(Value(0.125, form="share"), "sl") == "12,5 %" and shown(Value(0.125, form="share"), "en") == "12.5%"
    assert shown(Value(7, form="month"), "sl") == "julij" and shown(Value(1, form="weekday"), "en") == "Monday"
    assert (
        shown(Value("2026-02", form="yearmonth"), "en") == "February 2026"
        and shown(Value(2026, form="year"), "sl") == "2026"
    )
    assert shown(Value(9, form="hour"), "en") == "09:00"


DAYS = [dt.date(2026, 12, 1), dt.date(2026, 12, 18), dt.date(1979, 12, 31)]
MEAN = {"r1": Result("a", "a", {"mean": Value(36.853, "µg/m³"), "n": Value(410), "low": Value(-5.25, "°C")})}


@pytest.mark.parametrize(
    "text",
    [
        "From 1 to 18 December 2026 the mean was 36.9 µg/m³.",
        "Od 1. do 18. decembra 2026 je bilo povprečje 36,9 µg/m³.",
        "December 1, 2026; 1.\N{EN DASH}18. 12. 2026; it ended on 31 December 1979.",
        "410 values from 4 stations within 25 km, at least \N{MINUS SIGN}5.3 °C.",
    ],
)
def test_days_counts_and_rounded_values_may_be_written(text):
    assert fill(text, MEAN, "?", [], "en", DAYS, {"4", "25"}) == text


@pytest.mark.parametrize(
    ("text", "what"),
    [
        ("The mean was 37.9 µg/m³.", "37.9"),
        ("The mean was 36.9.", "36.9"),  # without its unit it could be anything
        ("At least 5.3 °C.", "5.3"),  # the sign is lost
        ("It was 18 °C.", "18"),  # a day is no temperature
        ("There were 25 mm.", "25"),  # nor is a distance rain
        ("On 19 December 2026.", "19"),
        ("On 1 March.", "1 March"),
    ],
)
def test_a_number_in_a_wrong_place_is_refused_and_named(text, what):
    with pytest.raises(NotFromData) as e:
        fill(text, MEAN, "?", [], "en", DAYS, {"4", "25"})
    assert e.value.what.startswith(what)


def test_a_result_that_our_words_have_no_name_for_is_not_called_empty():
    assert own({"r1": Result("a", "a", {"pairs": Value(410)})}, "en") == "a: see below."
    both = {"r1": Result("a / b", "", {"first_minus_second": Value(5.03, "µg/m³"), "pairs": Value(410)})}
    assert own(both, "en") == "a / b: the first is higher on average by: 5.03 µg/m³."
