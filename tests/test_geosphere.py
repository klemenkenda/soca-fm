"""Weather stations in southern Austria (``ingest/geosphere.py``). The fixture holds the same 50 minutes
of three stations as both data sets of the API gave them."""

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import cli, common, geosphere
from soca_fm.ingest.contract import default_options
from soca_fm.registry import normalise

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "geosphere" / "answers.json").read_text("utf-8"))
TODAY = dt.date(2026, 12, 22)


def read(which):
    df, metas = geosphere.parse(FIXTURE[which], geosphere.LIVE if which == "live" else geosphere.ARCHIVE)
    return df.set_index(["series_id", "timestamp"])["value"], {m.series_id: m.record() for m in metas}


def test_the_archive_continues_the_live_series():
    (live, m1), (archive, m2) = read("live"), read("archive")
    both = live.index.intersection(archive.index)
    assert len(both) > 80
    allowed = {"rh_pct": 1, "snow_depth_cm": 3, "global_radiation_wm2": 12, "wind_speed_ms": 0.21}
    for key, at in both:
        assert abs(live[key, at] - archive[key, at]) <= allowed.get(key.split(":")[2], 0.101), (key, at)
    for key in set(m1) & set(m2):
        assert m1[key] == m2[key]  # one record, whichever wrote it last


def test_values_units_and_time():
    values, metas = read("archive")
    m = metas["geosphere:11331:precipitation_mm"]
    assert (m["station_name"], m["unit"], m["statistic"]) == ("Klagenfurt Flughafen", "mm", "sum")
    assert (m["time_label"], m["period"], m["country"]) == ("period_end", "10 minutes", "AT")
    assert metas["geosphere:11331:air_temp_c"]["time_label"] == "instant"
    assert values["geosphere:11331:precipitation_mm"].max() > 0
    assert values.index.get_level_values(1)[0] == pd.Timestamp(FIXTURE["archive"]["timestamps"][0])


def test_a_changed_unit_or_a_short_answer_is_an_error():
    a = json.loads(json.dumps(FIXTURE["live"]))
    a["features"][0]["properties"]["parameters"]["FFAM"]["unit"] = "km/h"
    with pytest.raises(ValueError, match="unit"):
        geosphere.parse(a, geosphere.LIVE)
    b = json.loads(json.dumps(FIXTURE["live"]))
    b["timestamps"].pop()
    with pytest.raises(ValueError, match="times"):
        geosphere.parse(b, geosphere.LIVE)


def test_every_series_has_a_meaning_and_a_place():
    values, metas = read("live")
    table = semantics.rows()
    got = {}
    for key, m in metas.items():
        n = normalise.normalise("geosphere", {"source": "geosphere", **m}, table)
        assert not n.needs_review, (key, n.review)
        assert n.place.scheme == "geosphere" and n.place.kind == "meteo" and not n.official
        got[n.variable] = (n.quantity_code, n.unit)
        for v in values[key]:
            assert n.meta["valid_min"] <= v <= n.meta["valid_max"]
    assert got["precipitation_mm"] == ("precipitation", "mm") and got["air_temp_c"] == ("air_temperature", "Cel")
    assert {v[0] for v in geosphere.VARS.values()} == {r[1] for r in table[0] if r[0] == "geosphere"}


def test_stations_are_paired_one_to_one():
    assert len({v[0] for v in geosphere.STATIONS.values()}) == len(geosphere.STATIONS)


@pytest.mark.parametrize(
    ("today", "first"),
    [
        ("2026-12-14", "2026-11-01"),
        ("2026-12-15", "2026-12-01"),
        ("2027-01-14", "2026-12-01"),
        ("2027-01-15", "2027-01-01"),
        ("2027-03-14", "2027-02-01"),
        ("2027-03-15", "2027-03-01"),
    ],
)
def test_a_month_comes_from_the_archive_or_from_the_live_feed(today, first):
    today, first = dt.date.fromisoformat(today), dt.date.fromisoformat(first)
    assert geosphere.live_from(today) == first
    chunks = geosphere.plan("history", default_options(geosphere.SPEC, today=today))
    assert chunks[0].end == first - dt.timedelta(days=1)  # no gap and no overlap
    assert chunks[-1].name == "history_202101" and not any(c.open for c in chunks)


def test_the_plan_can_go_back_to_the_beginning_and_has_whole_months():
    plan = lambda **k: geosphere.plan("history", default_options(geosphere.SPEC, today=TODAY, **k))  # noqa: E731
    assert plan(start=dt.date(1980, 1, 1))[-1].name == "history_199206"
    some = plan(start=dt.date(2024, 2, 10), end=dt.date(2024, 4, 10))
    assert [(c.name, c.start.day, c.end.day) for c in some] == [("history_202403", 1, 31), ("history_202402", 1, 29)]


class Fake(geosphere.Stations):
    def __init__(self, clock="2026-12-22 14:20:30"):
        super().__init__(session=object())
        self.clock = pd.Timestamp(clock, tz="UTC")

    def now(self):
        return self.clock


@pytest.fixture
def asked(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    monkeypatch.setattr(common, "OUTBOX_DIR", tmp_path / "outbox")
    monkeypatch.setattr(geosphere, "RateLimiter", lambda s: None)
    out = []

    def ask(session, limiter, dataset, stations, start, end):
        out.append((dataset, len(stations), f"{start:%m-%d %H:%M}", f"{end:%m-%d %H:%M}"))
        steps = (end - start) // pd.Timedelta(minutes=10) + 1
        assert len(stations) * len(geosphere.VARS) * steps <= 1_000_000  # the API's limit
        return FIXTURE["live" if dataset == geosphere.LIVE else "archive"]

    monkeypatch.setattr(geosphere, "ask", ask)
    return out


def test_the_first_poll_fills_the_month_and_the_next_asks_only_for_what_is_new(asked):
    p = Fake()
    assert p.run(once=True)["live"] > 0
    assert [a[2:] for a in asked] == [("12-01 00:00", "12-14 23:50"), ("12-15 00:00", "12-22 14:20")]
    asked.clear()
    p.clock += pd.Timedelta(minutes=10)
    p.run(once=True)
    assert [a[2:] for a in asked] == [("12-22 13:30", "12-22 14:30")]
    p.clock += pd.Timedelta(days=60)  # a long outage: from the first month that the archive does not give
    assert p.since("live") == pd.Timestamp("2027-02-01", tz="UTC")


def test_a_server_that_hangs_holds_a_poll_for_two_minutes_at_most(monkeypatch):
    seen = []

    class Answer:
        raise_for_status = staticmethod(lambda: None)
        json = staticmethod(dict)

    monkeypatch.setattr(geosphere, "fetch", lambda session, url, **kw: seen.append((session, kw)) or Answer())
    p, now = Fake(), pd.Timestamp("2026-12-22 14:20", tz="UTC")
    p.session = None  # a real one, which is asked for nothing
    for start in (now - pd.Timedelta(hours=1), now - pd.Timedelta(days=9)):  # a usual poll, one after an outage
        monkeypatch.setattr(p, "since", lambda feed, start=start: start)
        p.fetch("live")
    assert [kw["timeout"] for _, kw in seen] == [45, 180] and seen[0][1]["attempts"] == 2
    assert seen[0][0].get_adapter(geosphere.API).max_retries.total == 0
    geosphere.ask(None, None, geosphere.ARCHIVE, list(geosphere.STATIONS)[:1], now, now)
    assert seen[-1][1]["timeout"] == 180


def test_the_history_is_fetched_once(asked):
    opts = default_options(geosphere.SPEC, today=TODAY, start=dt.date(2026, 10, 1), end=dt.date(2026, 10, 31))
    assert geosphere.run("history", opts) == ["history_202610"]
    assert [a[1:] for a in asked] == [(26, "10-01 00:00", "10-31 23:50"), (25, "10-01 00:00", "10-31 23:50")]
    assert geosphere.run("history", opts) == []


def test_the_command_line_runs_the_loop_by_default():
    products, opts = cli.parse_command(geosphere, ["live", "--once"])
    assert products == ["live"] and opts.once
    assert cli.parse_command(geosphere, [])[0] == ["live"]
    assert geosphere.run("live", default_options(geosphere.SPEC, dry_run=True)) == []
