"""The base of the pollers (plan 09 C): staging, state across restarts, the day merge, metadata."""
import datetime as dt
import json
import logging
import os
import time

import pandas as pd
import pytest

from soca_fm.ingest import common
from soca_fm.ingest.meta import SeriesMeta
from soca_fm.ingest.poller import FeedSpec, Poller


class Fake(Poller):
    source = "fake"
    feeds = {"a": FeedSpec(every=dt.timedelta(minutes=15), raw_every=2),
             "b": FeedSpec(every=dt.timedelta(minutes=60), time="fetch", keep="first"),
             "raw": FeedSpec(every=dt.timedelta(minutes=15), raw_every=1, parsed=False)}

    def __init__(self):
        self.clock = pd.Timestamp("2026-12-20 10:00:00", tz="UTC")
        self.asked, self.fail, self.value, self.unit = [], set(), 1.0, "m"

    def now(self):
        return self.clock

    def fetch(self, feed):
        self.asked.append(feed)
        if feed in self.fail:
            raise RuntimeError("down")
        return b"payload-" + feed.encode()

    def parse(self, feed, payload, fetched_at):
        ts = fetched_at if feed == "b" else pd.Timestamp("2026-12-20 09:00", tz="UTC")
        df = pd.DataFrame({"series_id": [f"fake:{feed}"], "timestamp": [ts], "value": [self.value]})
        return df, [SeriesMeta(f"fake:{feed}", unit=self.unit)]


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    monkeypatch.delenv("SOCA_FM_NO_COMPACT", raising=False)
    return tmp_path


def _meta(raw):
    return {r["series_id"]: r for r in map(json.loads, (raw / "fake" / "series.jsonl").read_text().splitlines())}


def test_one_round_stages_each_feed_whole(raw):
    p = Fake()
    assert p.run(once=True) == {"a": 1, "b": 1, "raw": 0}
    staged = sorted(f.name for f in (raw / "fake" / "_polls" / "20261220").iterdir())
    assert staged == ["a_100000.parquet", "b_100000.parquet"]              # no .part left, raw-only feed not staged
    df = pd.read_parquet(raw / "fake" / "_polls" / "20261220" / "a_100000.parquet")
    assert list(df.columns) == ["series_id", "timestamp", "value", "fetched"]
    assert df["fetched"][0] == p.clock
    raws = sorted(f.name for f in (raw / "fake" / "files" / "20261220").iterdir())
    assert raws == ["a_20261220T100000.gz", "raw_20261220T100000.gz"]
    m = _meta(raw)
    assert m["fake:a"]["time_source"] == "feed" and m["fake:b"]["time_source"] == "fetch"
    state = json.loads((raw / "fake" / "_polls" / "state.json").read_text())
    assert set(state["feeds"]) == {"a", "b", "raw"} and state["feeds"]["a"]["n"] == 1


def test_restart_does_not_ask_again_and_does_not_rewrite_metadata(raw, monkeypatch):
    p = Fake()
    monkeypatch.setattr(time, "time", lambda: p.clock.timestamp())
    p.run(once=True)
    series = raw / "fake" / "series.jsonl"
    old = time.mktime((2020, 1, 1, 0, 0, 0, 0, 0, 0))
    os.utime(series, (old, old))
    # a new process five minutes later: nothing is due
    q = Fake()
    q.clock = p.clock + pd.Timedelta(minutes=5)
    monkeypatch.setattr(time, "time", lambda: q.clock.timestamp())
    assert q.poll(list(q.feeds), q.load_state(), due_only=True) == {} and q.asked == []
    # twenty minutes later the 15-minute feeds are due, the hourly one is not
    q.clock = p.clock + pd.Timedelta(minutes=20)
    assert set(q.poll(list(q.feeds), q.load_state(), due_only=True)) == {"a", "raw"}
    assert series.stat().st_mtime == old, "unchanged metadata must not be written again"
    # the raw answer of feed a is kept every second poll, counted across the restart
    assert len(list((raw / "fake" / "files").rglob("a_*.gz"))) == 1
    # metadata that did change is written
    r = Fake()
    r.clock, r.unit = p.clock + pd.Timedelta(minutes=40), "cm"
    monkeypatch.setattr(time, "time", lambda: r.clock.timestamp())
    r.poll(["a"], r.load_state(), due_only=True)
    assert _meta(raw)["fake:a"]["unit"] == "cm" and series.stat().st_mtime != old


def test_a_failing_feed_does_not_stop_the_others(raw, caplog):
    p = Fake()
    p.fail = {"a"}
    with caplog.at_level(logging.ERROR):
        assert p.run(once=True) == {"a": -1, "b": 1, "raw": 0}
    assert any("a failed" in r.getMessage() for r in caplog.records)
    assert json.loads(p.state_path.read_text())["feeds"]["a"]["last"]      # not hammered: the try counts


def test_state_absent_or_damaged_starts_as_new(raw):
    p = Fake()
    assert p.load_state() == {"feeds": {}}
    p.root.mkdir(parents=True)
    p.state_path.write_text("{ not json", encoding="utf-8")
    assert p.load_state() == {"feeds": {}}
    p.state_path.write_text('["a list"]', encoding="utf-8")
    assert p.load_state() == {"feeds": {}}
    assert p.run(once=True)["a"] == 1


def _poll_at(p, when, value):
    p.clock, p.value = pd.Timestamp(when, tz="UTC"), value
    p.run(["a", "b"], once=True)


def test_day_merge_latest_wins_or_first_wins(raw):
    p = Fake()
    p.parse = lambda feed, payload, fetched: (pd.DataFrame({          # both feeds: the same instant in every poll
        "series_id": [f"fake:{feed}"], "timestamp": [pd.Timestamp("2026-12-20 09:00", tz="UTC")],
        "value": [p.value]}), [])
    _poll_at(p, "2026-12-20 10:00", 1.0)
    _poll_at(p, "2026-12-20 11:00", 2.0)             # a correction of the same instant
    assert not common.out_path("fake", "a_20261220").exists()          # the day is not over
    _poll_at(p, "2026-12-21 00:05", 3.0)             # first poll of the new day merges the old one
    a = pd.read_parquet(common.out_path("fake", "a_20261220"))
    b = pd.read_parquet(common.out_path("fake", "b_20261220"))
    assert list(a["value"]) == [2.0], "keep='last': the correction wins"
    assert list(b["value"]) == [1.0], "keep='first': the first value stays"
    assert not (raw / "fake" / "_polls" / "20261220").exists()
    assert (raw / "fake" / "_polls" / "20261221").exists() and p.state_path.exists()


def test_polls_arriving_late_are_merged_into_the_day_table(raw):
    p = Fake()
    _poll_at(p, "2026-12-20 10:00", 1.0)
    _poll_at(p, "2026-12-21 00:05", 1.0)
    before = pd.read_parquet(common.out_path("fake", "b_20261220"))
    late = raw / "fake" / "_polls" / "20261220"                         # the backup's poll of a hole
    late.mkdir()
    pd.DataFrame({"series_id": ["fake:b"], "timestamp": [pd.Timestamp("2026-12-20 12:00", tz="UTC")], "value": [9.0],
                  "fetched": [pd.Timestamp("2026-12-20 12:00", tz="UTC")]}).to_parquet(late / "b_120000.parquet")
    assert p.compact(dt.date(2026, 12, 21)) == ["b_20261220"]
    after = pd.read_parquet(common.out_path("fake", "b_20261220"))
    assert len(after) == len(before) + 1 and 9.0 in set(after["value"])


def test_backup_machine_keeps_single_polls(raw, monkeypatch):
    monkeypatch.setenv("SOCA_FM_NO_COMPACT", "1")
    p = Fake()
    _poll_at(p, "2026-12-20 10:00", 1.0)
    _poll_at(p, "2026-12-21 00:05", 1.0)
    assert (raw / "fake" / "_polls" / "20261220").exists() and not common.out_path("fake", "a_20261220").exists()


def test_other_folders_under_polls_are_left_alone(raw):
    p = Fake()
    (p.root / "live").mkdir(parents=True)
    (p.root / "live" / "latest.parquet").write_bytes(b"x")
    assert p.compact(dt.date(2030, 1, 1)) == [] and (p.root / "live" / "latest.parquet").exists()


def test_pause_until_the_next_feed_is_due(raw, monkeypatch):
    p = Fake()
    monkeypatch.setattr(time, "time", lambda: 1000.0)
    state = {"feeds": {"a": {"last": 1000.0 - 14 * 60 - 50}, "b": {"last": 1000.0}}}
    assert p._pause(["a", "b"], state) == pytest.approx(10.0)
    assert p._pause(["b"], state) == p.tick
    assert p._pause(["a"], {"feeds": {}}) == 1.0
    with pytest.raises(SystemExit):
        p.run(["nosuch"], once=True)


def test_extra_names_of_a_series_meta_are_not_reported_as_unknown(tmp_path, monkeypatch, caplog):
    """Seen on sentinel after the first start of arso_live on the base: a warning about ``day``, a
    name the connector had put in ``extra`` as asked."""
    import json
    import logging

    import pandas as pd

    from soca_fm.ingest import common, meta, poller
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "_prov")
    monkeypatch.setattr(meta, "_warned", set())

    class One(poller.Poller):
        source = "one"
        feeds = {"a": poller.FeedSpec(every=pd.Timedelta(minutes=15))}

        def fetch(self, feed):
            return b"x"

        def parse(self, feed, payload, fetched):
            df = pd.DataFrame({"series_id": ["one:a"], "timestamp": [fetched.floor("h")], "value": [1.0]})
            return df, [meta.SeriesMeta("one:a", domain="test", variable="v", extra={"day": "calendar day (CET)"})]

    with caplog.at_level(logging.WARNING):
        One().run(once=True)
    assert "outside the fixed set" not in caplog.text
    rec = json.loads((tmp_path / "one" / "series.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert rec["day"] == "calendar day (CET)" and rec["time_source"] == "feed"


class Slow(Poller):
    """Two feeds of a quarter of an hour whose provider takes 20 s for each answer."""
    source = "slow"
    feeds = {k: FeedSpec(every=dt.timedelta(minutes=15), parsed=False) for k in ("a", "b")}

    def __init__(self, monkeypatch, slack):
        self.t, self.slack, self.down, self.asked = 1_000_000.0, slack, set(), []
        monkeypatch.setattr(time, "time", lambda: self.t)

    def now(self):
        return pd.Timestamp(self.t, unit="s", tz="UTC")

    def fetch(self, feed):
        self.asked.append((feed, self.t))
        self.t += 20
        if feed in self.down:
            raise RuntimeError("refused")
        return b"x"

    def at(self, t, state):
        self.t = t
        return self.poll(["a", "b"], state, due_only=True)


def test_feeds_due_seconds_apart_are_one_round(raw, monkeypatch):
    """Seen on sentinel: the first round of nap took 25 s, so every feed was due at its own second
    and each later round became a dozen rounds of one feed."""
    p, state = Slow(monkeypatch, slack=60.0), {"feeds": {}}
    t = p.t
    assert set(p.at(t, state)) == {"a", "b"} and p.asked == [("a", t), ("b", t + 20)]
    p.feeds = {k: p.feeds[k] for k in ("b", "a")}
    assert p.at(t + 899, state) == {}                                # nothing is due: nothing is asked early
    p.t = t + 900
    assert p.poll(["b", "a"], state, due_only=True) == {"b": 0, "a": 0}  # b, due 20 s later, comes along
    assert p.asked[2:] == [("b", t + 900), ("a", t + 920)]
    assert p.at(t + 1200, state) == {}                               # and nothing in between


def test_a_poller_without_the_setting_asks_each_feed_at_its_own_second(raw, monkeypatch):
    from soca_fm.ingest.arso_live import Live
    from soca_fm.ingest.nap import Nap

    assert Poller.slack == Live.slack == 0 and Nap.slack == 60
    p, state = Slow(monkeypatch, slack=Poller.slack), {"feeds": {}}
    t = p.t
    p.at(t, state)
    p.t = t + 900
    assert p.poll(["b", "a"], state, due_only=True) == {"a": 0}      # b has 20 s to go
    assert set(p.at(t + 920, state)) == {"b"}
    p.down = {"a"}
    assert p.at(t + 1800, state) == {"a": -1, "b": 0}                # b came due while a was asked, as before
    assert "failed" not in state["feeds"]["a"]


def test_a_feed_that_failed_is_not_asked_early_with_another(raw, monkeypatch):
    p, state = Slow(monkeypatch, slack=60.0), {"feeds": {}}
    t = p.t
    p.down = {"b"}
    assert p.at(t, state) == {"a": 0, "b": -1}
    state = json.loads(json.dumps(state))                            # known after a restart too
    p.t, p.down = t + 890, set()
    state["feeds"]["a"]["last"] = t - 10                             # a is due now, b in 30 s
    assert p.at(t + 890, state) == {"a": 0}
    assert p.at(t + 919, state) == {}
    assert p.at(t + 920, state) == {"b": 0}                          # at its own second
    assert "failed" not in state["feeds"]["b"]                       # answered: it goes with the others again
    assert set(p.at(t + 1790, state)) == {"a", "b"}
