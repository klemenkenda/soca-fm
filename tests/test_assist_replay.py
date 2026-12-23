"""The replay of the assistant (D-203): made-up past, a made-up model, no way out."""

import datetime as dt
import json

import httpx
import pytest
from test_assist import Model, conn, on, past, shut, world  # noqa: F401

from soca_fm.assist import around, cases, model, replay

LATE = {"key": "late:ecmwf_opendata", "job": "ecmwf_opendata"}
QUIET = {"say": lambda _: None}


class Models(httpx.BaseTransport):
    """Answers for each model by its name; keeps who was asked what."""

    def __init__(self, **answers):
        self.models, self.sent = answers, []

    def handle_request(self, request):
        body = json.loads(request.content)
        self.sent.append((body["model"], body["messages"][1]["content"]))
        return self.models[body["model"].split("/")[1]].handle_request(request)


@pytest.fixture
def record(conn, world, on, monkeypatch):  # noqa: F811
    """Eight problems of two jobs, six over soon; the first of each kind has no past, so six can be asked about."""
    monkeypatch.setenv("SOCA_FM_ASSIST_DAY_USD", "5")
    world[1]["alerts"].clear()
    world[1]["closed"](past(9, 30), past(8, 40), past(7, 900), past(6, 20), past(5, 900),
                       past(9.5, 5, **LATE), past(4, 5, **LATE), past(3, 6, **LATE))  # fmt: skip
    cases.refresh(conn)
    return conn


def test_the_simple_rule_is_measured_without_a_model(record):
    m = replay.measure(record)
    assert m["cases"] == 8 and m["first_of_their_kind"] == 2 and m["jobs"] == 2
    assert m["all"] == {"n": 6, "over_within_6h": 4, "simple_rule_right": 4}
    assert m["by_kind"]["scheduler:late"] == {"n": 2, "over_within_6h": 2, "simple_rule_right": 2}


def test_what_became_known_later_is_not_in_the_text(record, monkeypatch):
    rows = list(replay._known(record, ["scheduler"]))
    record.execute(
        "UPDATE problem_case SET error = 'HTTPError: 418 from the end' WHERE case_id = %s", [rows[0]["case_id"]]
    )
    row = next(r for r in replay._known(record, ["scheduler"]) if r["case_id"] == rows[0]["case_id"])
    assert "418" not in replay.text_of(record, row, [])
    # a lesson of the same day may rest on this very case; one of the day before may be known
    record.execute(
        "UPDATE problem_case SET kind = %s, opened_at = date_trunc('day', %s::timestamptz, 'UTC') WHERE ref = 'modis-400'",
        [row["kind"], row["opened_at"]],
    )
    assert "Too many requests at the same time" not in replay.text_of(record, row, [])
    record.execute("UPDATE problem_case SET opened_at = opened_at - interval '1 day' WHERE ref = 'modis-400'")
    assert "Too many requests at the same time" in replay.text_of(record, row, [])


def test_as_many_that_were_over_as_were_not():
    def case(i, over, job):
        return {"case_id": i, "over": over, "before": {"n": 1}, "kind": "stale", "job": job}

    known = [case(i, True, "a") for i in range(10)] + [case(20, True, "b"), case(30, False, "a"), case(31, False, "c")]
    got = replay.pick([*known, {**case(40, False, "d"), "before": None}], 6)
    assert [c["case_id"] for c in got] == [0, 30, 20, 31, 1, 2]


def test_all_models_get_the_same_cases_and_are_counted_apart(record):
    t = Models(yes=Model(passes="yes"), no=Model(passes="no"), shy=Model(passes="unknown", cost=0.02))
    out = replay.compare(record, ["a/yes", "a/no", "a/shy"], 4, 3.0, t, **QUIET)
    texts = {name: [s for n, s in t.sent if n == name] for name in ("a/yes", "a/no", "a/shy")}
    assert texts["a/yes"] == texts["a/no"] == texts["a/shy"] and len(texts["a/yes"]) == 4
    assert out["first_request"] == texts["a/yes"][0]
    assert out["cases_asked"] == 4 and out["over_within_6h"] == 2 and out["stopped"] is None
    yes, no, shy = (out["models"][f"a/{x}"] for x in ("yes", "no", "shy"))
    assert (yes["right"], yes["right_of_over"], yes["right_of_not_over"]) == (2, 2, 0)
    assert (no["right"], no["right_of_not_over"], shy["right"], shy["unknown"]) == (2, 2, 0, 4)
    assert yes["tokens_in"] == 4000 and shy["usd"] == pytest.approx(0.08) and out["spent_usd"] == pytest.approx(0.16)
    # asked once is enough: the next comparison takes the two that are left
    assert replay.compare(record, ["a/yes"], 9, 3.0, t, **QUIET)["cases"] == 2


def test_every_answer_stands_beside_what_happened(record):
    t = Models(
        yes=Model(passes="yes", cause_en="See https://x.example <b>now</b>", cases=[987654]),
        odd=Model(answer={"what": "?"}),
    )
    out = replay.compare(record, ["a/yes", "a/odd"], 2, 3.0, t, **QUIET)
    assert [(a["model"], a["over_within_6h"]) for a in out["answers"]] == [
        ("a/yes", True), ("a/odd", True), ("a/yes", False), ("a/odd", False)]  # fmt: skip
    first, failed, second, _ = out["answers"]
    assert first["lasted_min"] < 360 < second["lasted_min"] and first["answer"]["passes"] == "yes"
    assert "://" not in first["answer"]["cause_en"] and "<" not in first["answer"]["cause_en"]
    assert first["cases_given"] and first["cases_made_up"] == [987654] and out["models"]["a/yes"]["made_up_cases"] == 2
    assert all(f'"id": {i},' in out["first_request"] for i in first["cases_given"])
    assert failed["failed"] == "bad_answer" and "answer" not in failed and "missing" in failed["reason"]
    json.dumps(out)


def test_how_a_case_ended_is_told_only_when_it_had_ended(record):
    """Two machines, one outage: the case of the other was still open when this one began."""
    now = dt.datetime.now(dt.UTC).replace(microsecond=0)
    began, over = now - dt.timedelta(hours=30), now - dt.timedelta(hours=29)
    record.execute(
        "INSERT INTO problem_case (origin, ref, machine, key, kind, job, source, level, opened_at, closed_at, title, ended) "
        "VALUES ('scheduler', 'twin-1', 'atena', 'stale:nap', 'stale', 'nap', 'nap', 'critical', %s, %s, 'Silent', 'by_itself')",
        [began, over],
    )
    facts = {"kind": "stale", "job": "nap", "source": "nap"}

    def told(at):
        found = [c for c in cases.similar(record, facts, at, at) if c["title"] == "Silent"]
        return {k: v for k, v in cases.for_model(found[0]).items() if k in ("ended", "lasted_min")}

    assert told(began + dt.timedelta(minutes=2)) == {"ended": "not_yet"}
    assert told(over + dt.timedelta(minutes=2)) == {"ended": "by_itself", "lasted_min": 60}


def test_it_stops_before_the_sum_and_says_first_what_it_can_cost(record):
    said = []
    out = replay.compare(record, ["a/yes"], 6, 0.10, Models(yes=Model(cost=0.03)), said.append)
    asked = out["models"]["a/yes"]["asked"]
    assert out["stopped"] == "most_usd" and 0 < asked < 6 and out["spent_usd"] <= 0.10
    assert "at most" in said[0] and out["highest_usd"] > 0.10


def test_the_limit_of_the_day_holds_too(record, monkeypatch):
    monkeypatch.setenv("SOCA_FM_ASSIST_DAY_USD", "0.05")
    t = Models(yes=Model())
    assert replay.compare(record, ["a/yes"], 6, 3.0, t, **QUIET)["stopped"] == "limit_day" and not t.sent


def test_a_cost_that_is_not_told_counts_as_the_highest(record):
    out = replay.compare(record, ["a/yes"], 1, 3.0, Models(yes=Model(cost=None)), **QUIET)
    assert out["spent_usd"] == pytest.approx(model.highest_cost(replay.bundle.RULES + out["first_request"]))


def test_a_model_that_is_refused_is_not_asked_again(record):
    t = Models(yes=Model(), gone=Model(status=404), odd=Model(answer={"what": "?"}))
    out = replay.compare(record, ["a/yes", "a/gone", "a/odd"], 3, 3.0, t, **QUIET)
    assert [n for n, _ in t.sent].count("a/gone") == 1 and out["models"]["a/gone"]["failed"] == {"no_provider": 1}
    assert out["models"]["a/odd"]["failed"] == {"bad_answer": 3} and out["models"]["a/odd"]["usd"] == pytest.approx(
        0.03
    )
    assert out["models"]["a/yes"]["asked"] == 3


def test_a_dry_run_and_a_missing_key_send_nothing(record, monkeypatch):
    t = Models(yes=Model())
    out = replay.compare(record, ["a/yes"], 3, 3.0, t, dry=True, **QUIET)
    assert out["first_request"] and out["highest_usd"] > 0 and not t.sent
    monkeypatch.setenv("SOCA_FM_OPENROUTER_KEY", "")
    assert replay.compare(record, ["a/yes"], 3, 3.0, t, **QUIET)["stopped"] == "no_key" and not t.sent


def test_the_commands_without_a_call(record, world, db_schema, monkeypatch, capsys):  # noqa: F811
    import dataclasses

    from soca_fm.assist import __main__ as cli
    from soca_fm.config import get_settings

    url = f"{db_schema.url}{'&' if '?' in db_schema.url else '?'}options=-csearch_path%3D{db_schema.name},public"
    monkeypatch.setattr(cli, "get_settings", lambda: dataclasses.replace(get_settings(), database_url=url))
    monkeypatch.setenv("SOCA_FM_ASSIST_ON", "")  # they do not need the switch, and dry sends nothing
    assert cli.main(["measure"]) == 0 and '"simple_rule_right"' in capsys.readouterr().out
    assert cli.main(["compare", "--models", "a/b", "c/d", "--cases", "2", "--most-usd", "0.5", "--dry"]) == 0
    out = capsys.readouterr().out
    assert "USD" in out and "the first request, exactly" in out and "<facts>" in out


def test_an_answer_that_was_paid_for_is_kept_when_the_window_breaks(record, monkeypatch, tmp_path):
    import argparse

    from soca_fm.assist import __main__ as cli

    monkeypatch.setattr(cli.C, "JOBS", tmp_path)
    monkeypatch.setattr(
        replay, "call", lambda limits, text, transport: model.call(limits, text, Model(what_sl="Vir molči."))
    )

    def gone(line):
        if line.startswith("case "):
            raise BrokenPipeError

    real = replay.compare
    monkeypatch.setattr(replay, "compare", lambda *a, **kw: real(*a, say=gone, **kw))
    args = argparse.Namespace(models=["a/b", "c/d"], cases=2, most_usd=1.0, dry=False, again=False)
    with pytest.raises(BrokenPipeError):
        cli._compare(record, args)
    (kept,) = (tmp_path / "assist_compare.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(kept)["answer"]["what_sl"] == "Vir molči." and "molči" in kept


def test_the_same_cases_again_after_a_change(record):
    t = Models(yes=Model())
    first = replay.compare(record, ["a/yes"], 2, 5.0, t, say=lambda _: None)
    cost = record.execute("SELECT sum(cost)::float8 FROM assistant_replay").fetchone()[0]
    again = replay.compare(record, ["a/yes"], 2, 5.0, t, say=lambda _: None, again=True)
    assert {a["case"] for a in again["answers"]} == {a["case"] for a in first["answers"]} and len(again["answers"]) == 2
    assert all(a["seconds"] >= 0 for a in again["answers"])
    rows = record.execute("SELECT count(*), sum(cost)::float8, count(said) FROM assistant_replay").fetchone()
    assert rows == (2, pytest.approx(2 * cost), 2)  # one row each, and both costs count


def test_a_past_case_knows_what_was_open_then(record):
    at = "now() - interval '40 days'"
    record.execute(
        "INSERT INTO problem_case (origin, ref, machine, key, kind, job, source, opened_at, closed_at, title) VALUES "
        f"('scheduler', 'q1', 'sentinel', 'stale:q', 'stale', 'q', 'arso_live', {at}, now(), 'x'), "
        f"('scheduler', 'q2', 'atena', 'stale:q', 'stale', 'q', 'arso_live', {at} - interval '2 hours', now(), 'x'), "
        f"('scheduler', 'q3', 'sentinel', 'stale:r', 'stale', 'r', 'nap', {at} - interval '5 minutes', now(), 'x'), "
        f"('scheduler', 'q4', 'sentinel', 'stale:s', 'stale', 's', 'nap', {at} + interval '5 minutes', now(), 'later')"
    )
    row = next(c for c in replay._known(record, ["scheduler"]) if c["ref"] == "q1")
    got = around.then(record, row)
    assert got["other_machine"]["same_problem_open"] and got["opened_together"]["n"] == 1  # not the one that came later
    assert "opened_together" in replay.text_of(record, row, [])
