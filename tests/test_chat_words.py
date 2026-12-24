"""The words of the helper's answers (D-205): no number and no direction that is not computed."""

from __future__ import annotations

import datetime as dt
import json

import pytest

from soca_fm.chat.words import (
    only_public,
    hints_at_closed,
    NotFromData,
    Result,
    Value,
    fill,
    number,
    own,
    shown,
    told,
    days_near,
)

AT = dt.datetime(2026, 7, 1, 12, 30, tzinfo=dt.UTC)
OPEN = {
    "r1": Result(
        "PM10, Testno",
        "PM10, Testno",
        {"max": Value(1234.56, "µg/m³"), "max_at": Value(AT, form="time"), "n": Value(720)},
    )
}
HIDDEN = {
    "r1": Result(
        "Zaprti vir", "power (closed_one)", {"mean": Value(41.7, "MW"), "last": Value(98.6, "MW")}, hidden=True
    )
}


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


def test_a_hidden_result_has_whole_sentences_with_our_values():
    """The words of the model were thrown away until D-209."""
    text = "Povprečje je {r1.mean}, zadnja vrednost pa {r1.last}. Graf kaže celo obdobje."
    assert (
        fill(text, HIDDEN, "?", [], "sl") == "Povprečje je 41,7 MW, zadnja vrednost pa 98,6 MW. Graf kaže celo obdobje."
    )
    beside = {**HIDDEN, "r2": OPEN["r1"]}
    assert fill("The open one rose to {r2.max}. The other has a mean of {r1.mean}.", beside, "?", [], "en")


def test_half_lie_between_the_quarters():
    r = {"r1": Result("a", "b", {"q1": Value(1.5, "°C"), "q3": Value(4.0, "°C"), "max": Value(9.0, "°C")}, hidden=True)}
    assert fill("Polovica je med {r1.q1} in {r1.q3}.", r, "?", [], "sl") == "Polovica je med 1,5 °C in 4 °C."
    with pytest.raises(NotFromData):
        fill("Polovica je pod {r1.max}.", r, "?", [], "sl")


@pytest.mark.parametrize("number_", ["98.6 MW", "41.7 MW", "42 MW", "7.3 MW"])
def test_a_guess_at_a_hidden_value_is_refused_alike_right_or_wrong(number_):
    with pytest.raises(NotFromData) as e:
        fill(f"It is {number_}.", HIDDEN, "?", [], "en")
    assert str(e.value) == "a number that no tool gave" and e.value.what.startswith(number_[:2])


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("I can only use data that is publicly accessible.", True),
        ("Uporabljam lahko samo javno dostopne podatke.", True),
        ("Samo podatki, ki so javni, so na voljo.", True),
        ("The source is public and has the licence CC BY 4.0.", False),
        ("Nobena taka časovna vrsta vam ni odprta.", False),
    ],
)
def test_only_public_data_is_never_said(text, said):
    assert only_public(text) is said


@pytest.mark.parametrize(
    "text",
    ["It rose to {r1.last}.", "It is above the mean.", "Vrednost pada.", "Da, narašča.", "Vrednost {r1.last} je višja kot običajno.",
     "{r1.last} is higher than {r2.max}."],
)  # fmt: skip
def test_no_judgement_of_a_hidden_result_is_used(text):
    with pytest.raises(NotFromData):
        fill(text, HIDDEN, "?", [], "en")
    with pytest.raises(NotFromData):  # nor beside an open one
        fill(text, {**HIDDEN, "r2": OPEN["r1"]}, "?", [], "en")


def test_a_hidden_result_is_told_without_values_and_written_by_us():
    sent = json.dumps(told("r1", HIDDEN["r1"]))
    assert "41" not in sent and "98" not in sent and "MW" not in sent and "Zaprti" not in sent
    assert json.loads(sent) == {
        "id": "r1", "about": "power (closed_one)", "values_not_shown_to_you": ["last", "mean"],
    }  # fmt: skip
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


@pytest.mark.parametrize(
    "text",
    [
        "The site also holds fuel-price data that are not available to everybody.",
        "Such data are restricted.",
        "Fuel prices are not public.",
        "Cene goriva na tej strani niso javne.",
        "Podatki o cenah so zaprti.",
        "Ti podatki niso odprti vsem.",
    ],
)
def test_words_that_give_away_closed_data(text):
    assert hints_at_closed(text)


@pytest.mark.parametrize(
    "text",
    [
        "I can’t give the diesel price near Kranj for November 2026 because no fuel-price series is open to you.",
        "Nobena časovna vrsta s cenami goriva vam ni odprta.",
        "No series of it is available to you; you can look at the weather in Kranj.",
        # the right answer to who has traffic counts, which was thrown away in the trial of D-209
        "Traffic counts are available in the SURS SiStat tables. Yes, you may download them under CC BY 4.0, with no restrictions, "
        "provided you cite the source.",
        "Podatke lahko prenesete brez omejitev.",
    ],
)
def test_that_nothing_is_open_may_be_said(text):
    assert not hints_at_closed(text)


def test_a_result_that_our_words_have_no_name_for_is_not_called_empty():
    assert own({"r1": Result("a", "a", {"pairs": Value(410)})}, "en") == "a: see below."
    both = {"r1": Result("a / b", "", {"first_minus_second": Value(5.03, "µg/m³"), "pairs": Value(410)})}
    assert own(both, "en") == "a / b: the first is higher on average by: 5.03 µg/m³."


NIGHT = dt.date(2026, 12, 24)
AT = {"r1": Result("a", "a", {"last": Value(2.5, "°C"), "first_at": Value(dt.datetime(2026, 12, 18, 14, tzinfo=dt.UTC), form="time"),
                              "last_at": Value(dt.datetime(2026, 12, 24, 1, tzinfo=dt.UTC), form="time")})}  # fmt: skip
ONE = {
    "r1": Result(
        "a",
        "a",
        {"last": Value(14.0, "µg/m³"), "last_at": Value(dt.datetime(2026, 12, 24, 0, tzinfo=dt.UTC), form="time")},
    )
}


@pytest.mark.parametrize(
    ("text", "results", "told"),
    [  # as the model wrote them in the second trial, where they were thrown away
        (
            "I looked for Slovenia’s official electricity-load series, but the energy-charts series ends on 2026-12-22, so "
            "yesterday (2026-12-23) and its comparison with a week earlier are not available.",
            {},
            {dt.date(2026, 12, 22)},
        ),
        (
            "I looked for diesel (fuel) price series around Kranj, but the site has no fuel-price data for November 2026 "
            "(2026-11-01 to 2026-11-30), so I cannot give the price.",
            {},
            set(),
        ),
        (
            "Values cover 18 December 15:00 to 24 December 02:00, so the earlier part of 18 December is missing.",
            AT,
            set(),
        ),
        (
            "Na postaji CE bolnica v Celju so danes, 24. 12. 2026, ob 01.00 izmerili PM10; pokrivajo uro od 00.00 do 01.00.",
            ONE,
            set(),
        ),
    ],
)
def test_the_honest_words_of_the_second_trial_hold(text, results, told):
    question = "PM10 in November 2026?"
    assert fill(text, results, question, [], "en", {*days_near(NIGHT), *told}) == text


@pytest.mark.parametrize(
    ("text", "what"),
    [
        ("The series ends on 2026-10-05.", "2026-10-05"),
        ("At 03:00 it was less.", "03:00"),
        ("It rose to 1.00 mm.", "1.00"),  # not an hour
        ("Padlo je od 0.00 do 1.30 mm.", "1.30"),
        ("It was 12.30.", "12.30"),
    ],
)
def test_other_days_and_hours_are_still_refused(text, what):
    with pytest.raises(NotFromData) as e:
        fill(text, ONE, "?", [], "en", days_near(NIGHT))
    assert e.value.what.startswith(what)
