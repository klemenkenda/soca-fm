"""Shared bikes (``ingest/bike_share.py``). The fixture holds the feeds' answers, cut to two stations a system."""

import json
from pathlib import Path

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import bike_share, cli, common
from soca_fm.ingest.contract import default_options
from soca_fm.registry import normalise
from soca_fm.store import flags

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "bike_share" / "answers.json").read_text("utf-8"))


def parse(system):
    return bike_share.parse(system, FIXTURE[system]["information"], FIXTURE[system]["status"])


def test_both_versions_of_the_format_give_counts_at_the_time_of_the_feed():
    df, metas = parse("bicikelj")
    s = next(s for s in FIXTURE["bicikelj"]["status"]["data"]["stations"] if s["station_id"] == "1")
    got = df.set_index("series_id")
    assert got.loc["bike_share:bicikelj:1:bikes_available", "value"] == s["num_vehicles_available"]
    assert got.loc["bike_share:bicikelj:1:docks_free", "value"] == s["num_docks_available"]
    # the feed's own time, not the station's last_reported of that morning
    assert set(df["timestamp"]) == {pd.Timestamp("2026-12-22 17:20:53", tz="UTC")}
    m = {m.series_id: m.record() for m in metas}["bike_share:bicikelj:1:bikes_available"]
    assert m["station_name"] == "PREŠERNOV TRG-PETKOVŠKOVO NABREŽJE" and m["docks_total"] == 20
    df, metas = parse("go2go")
    assert set(df["timestamp"]) == {pd.Timestamp(1797960003, unit="s", tz="UTC")} and len(df) == 4
    assert all(m.record()["station_name"] and 45.8 < m.lat < 46.1 for m in metas)


def test_a_closed_station_is_marked_and_one_that_is_not_there_left_out():
    df, _ = parse("go2go")
    assert sorted(df["quality_flag"].fillna("open")) == ["closed", "closed", "open", "open"]
    assert flags.flag_of("bike_share", "closed") == (flags.OTHER, True)
    assert set(parse("mbajk")[0]["series_id"].str.split(":").str[2]) == {"1"}  # 23 is not installed


def test_every_series_has_a_meaning_and_a_place():
    table = semantics.rows()
    for system in FIXTURE:
        df, metas = parse(system)
        assert set(df["series_id"]) == {m.series_id for m in metas}
        for m in metas:
            n = normalise.normalise("bike_share", {"source": "bike_share", **m.record()}, table)
            assert not n.needs_review, (m.series_id, n.review)
            assert (n.place.type, n.place.scheme) == ("bike_station", "bike_share")
            assert n.place.code.startswith(f"{system}:") and n.quantity_code == n.variable and n.unit == "{count}"


@pytest.mark.parametrize(
    ("lat", "lon", "place"),
    [
        (46.0515, 14.5063, ("bike_share", "bicikelj:1")),
        (46.0535, 14.5065, ("atena_bicikelj", "1")),  # 230 m away: another place
        (None, None, ("atena_bicikelj", "1")),
    ],
)
def test_a_station_of_2014_is_todays_when_number_and_place_agree(lat, lon, place):
    record = {"source": "atena", "series_id": "atena:bicikelj:1:bikes_available", "dataset": "bicikelj",
              "domain": "mobility", "station_id": "bicikelj-1", "station_name": "PREŠERNOV TRG", "lat": lat, "lon": lon,
              "variable": "bikes_available", "unit": "count"}  # fmt: skip
    n = normalise.normalise("atena", record, semantics.rows())
    assert (n.place.scheme, n.place.code) == place and n.place.type == "bike_station"
    assert n.quantity_code == "bikes_available"


def test_a_feed_that_stands_still_stores_nothing_and_places_are_asked_once_a_day(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    monkeypatch.setattr(common, "OUTBOX_DIR", tmp_path / "outbox")
    p, asked = bike_share.Bikes(session=object()), []
    answers = json.loads(json.dumps(FIXTURE["bicikelj"]))

    def get(system, name):
        asked.append(name)
        return json.loads(json.dumps(answers[name.removeprefix("station_")]))

    monkeypatch.setattr(p, "_get", get)
    assert p.run(["bicikelj"], once=True) == {"bicikelj": 4}
    assert p.run(["bicikelj"], once=True) == {"bicikelj": 0}
    answers["status"]["last_updated"] = "2026-12-22T17:30:53.5Z"
    assert p.run(["bicikelj"], once=True) == {"bicikelj": 4}
    assert asked.count("station_information") == 1


def test_the_command_line_runs_the_loop_by_default():
    assert cli.parse_command(bike_share, [])[0] == ["live"]
    assert bike_share.run("live", default_options(bike_share.SPEC, dry_run=True)) == []
