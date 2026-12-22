"""Rivers in southern Austria (``ingest/ehyd.py``). The fixture is the API's answer, cut to eight gauges."""

import json
from pathlib import Path

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import cli, common, ehyd
from soca_fm.ingest.contract import default_options
from soca_fm.registry import normalise

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "ehyd" / "pegel_aktuell.json").read_text("utf-8"))


def changed(number, **properties):
    a = json.loads(json.dumps(FIXTURE))
    next(f for f in a["features"] if f["properties"]["hzbnr"] == number)["properties"].update(properties)
    return a


def test_values_units_and_time():
    df, metas = ehyd.parse(FIXTURE)
    got = df.set_index("series_id")
    assert got.loc["ehyd:213173:discharge_m3s", "value"] == 223
    # 15:45+01:00 in the feed
    assert got.loc["ehyd:213173:discharge_m3s", "timestamp"] == pd.Timestamp("2026-12-22 14:45", tz="UTC")
    m = {m.series_id: m.record() for m in metas}["ehyd:213173:discharge_m3s"]
    assert (m["station_name"], m["river"], m["unit"], m["country"]) == ("Lavamünd Ort", "Drau (Drava)", "m3/s", "AT")
    assert 46 < m["lat"] < 47 and 14 < m["lon"] < 15 and m["time_label"] == "instant"


def test_only_the_two_basins_and_only_gauges_that_report():
    keys = set(ehyd.parse(FIXTURE)[0]["series_id"])
    assert "ehyd:212514:water_level_cm" in keys  # a lake gives its level
    assert "ehyd:203976:discharge_m3s" in keys and "ehyd:231092:discharge_m3s" in keys
    assert not [k for k in keys if ":211706:" in k]  # the Raab
    assert not [k for k in keys if ":212043:" in k]  # no reading
    assert len(keys) == 6


def test_an_unknown_unit_or_a_cut_answer_is_an_error():
    with pytest.raises(ValueError, match="not known"):
        ehyd.parse(changed(213173, einheit="l/s"))
    with pytest.raises(ValueError, match="gauges in the answer"):
        ehyd.parse({**FIXTURE, "numberMatched": 900})


def test_every_series_has_a_meaning_and_a_place():
    df, metas = ehyd.parse(FIXTURE)
    table, values, got = semantics.rows(), df.set_index("series_id")["value"], {}
    for m in metas:
        n = normalise.normalise("ehyd", {"source": "ehyd", **m.record()}, table)
        assert not n.needs_review, (m.series_id, n.review)
        assert n.place.scheme == "ehyd" and n.place.kind == "hydro" and not n.official
        attrs = dict(n.place.attrs)
        assert attrs["country"] == "AT" and attrs["water_body"]
        assert n.meta["valid_min"] <= values[m.series_id] <= n.meta["valid_max"]
        got[n.variable] = (n.quantity_code, n.unit)
    assert got == {"discharge_m3s": ("discharge", "m3/s"), "water_level_cm": ("water_level", "cm")}


def test_a_repeated_answer_stores_nothing_and_a_new_reading_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    monkeypatch.setattr(common, "OUTBOX_DIR", tmp_path / "outbox")
    p = ehyd.Gauges(session=object())
    answers = [FIXTURE, FIXTURE, changed(213173, wert=240, zeitpunkt="2026-12-22T16:15:00+01:00")]
    monkeypatch.setattr(p, "fetch", lambda feed: json.dumps(answers.pop(0)).encode())
    assert [p.run(once=True)["live"] for _ in range(3)] == [6, 0, 1]


def test_the_command_line_runs_the_loop_by_default():
    assert cli.parse_command(ehyd, [])[0] == ["live"]
    assert ehyd.run("live", default_options(ehyd.SPEC, dry_run=True)) == []
