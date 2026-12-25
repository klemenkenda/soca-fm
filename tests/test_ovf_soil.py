"""Soil at Vasszentmihály (``ingest/ovf_soil.py``). All values are made up: the source is restricted."""

import csv
import json
import re

import pandas as pd
import pytest

from soca_fm import completeness, semantics
from soca_fm.ingest import common, ovf_soil
from soca_fm.jobs import backup
from soca_fm.registry import normalise
from soca_fm.registry.series_names import slovenian
from soca_fm.registry.sources import ACCESS

NOW = pd.Timestamp("2026-12-25T16:00:00Z")


def answer(*pairs, nested=True):
    entries = [{"value": v, "date": f"{t}:00.000"} for t, v in pairs]
    return json.dumps({"entries": [entries] if nested else entries}).encode()


def parse(payload, feed="moisture10", at=NOW):
    df, metas = ovf_soil.Soil(session=object()).parse(feed, payload, at)
    return [(f"{t:%m-%d %H:%M}", v) for t, v in zip(df["timestamp"], df["value"], strict=True)], metas


def test_moisture_is_a_share_and_the_time_is_utc():
    got, (m,) = parse(answer(("2026-12-25 07:00", "20.5"), ("2026-12-25 08:00", None), ("2026-12-25 09:00", "")))
    assert got == [("12-25 06:00", 0.205)] and (m.series_id, m.unit) == ("ovf_soil:soil_moisture_10cm", "m3/m3")
    assert parse(answer(("2026-07-01 07:00", "20.5")), "temp75")[0] == [("07-01 05:00", 20.5)]
    assert parse(answer(("2026-12-25 07:00", "-1"), nested=False), "temp10")[0] == [("12-25 06:00", -1.0)]
    assert parse(answer())[0] == [] and parse(b'{"entries": []}')[0] == []
    # with an hour missing between, the rows come as an object with numbers
    (one, two), day = json.loads(answer(("2026-03-29 01:00", "20"), ("2026-03-29 03:00", "30")))["entries"][0], "03-29"
    gap = json.dumps({"entries": [{"49": one, "51": two}]}).encode()
    assert parse(gap)[0] == [(f"{day} 00:00", 0.2), (f"{day} 01:00", 0.3)]
    with pytest.raises(ValueError, match="no list"):
        parse(b'{"error": "x"}')


def test_the_double_hour_and_the_future_are_left_out():
    night = [(f"2026-10-25 {h:02d}:00", "10") for h in (1, 2, 3)]
    assert [t for t, _ in parse(answer(*night))[0]] == ["10-24 23:00", "10-25 02:00"]
    assert parse(answer(("2026-12-25 17:00", "10"), ("2026-12-25 18:00", "10")))[0] == [("12-25 16:00", 0.1)]


@pytest.fixture
def site(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())

    class Site:
        status, now, body = 200, NOW, answer(("2026-12-25 07:00", "20"))

        def __init__(self):
            self.asked = []

        def later(self, **kw):
            self.now += pd.Timedelta(**kw)

    s = Site()

    def fetch(session, url, *, params, **kw):
        assert url == ovf_soil.API and kw["attempts"] == 1 and kw["allow_redirects"] is False
        s.asked.append((params["varid"], params["fromdate"]))

        class Answer:
            status_code, content = s.status, s.body

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise OSError(self.status_code)

        return Answer()

    monkeypatch.setattr(ovf_soil, "fetch", fetch)
    monkeypatch.setattr(ovf_soil.Soil, "now", lambda self: s.now)
    monkeypatch.setattr("soca_fm.ingest.poller.time.time", lambda: s.now.timestamp())
    return s


def turn(due_only=True):
    p = ovf_soil.Soil(session=object())  # a new one each time, as after a restart
    state = p.load_state()
    return p.poll(list(p.feeds), state, due_only=due_only), p._pause(list(p.feeds), state)


def test_never_two_requests_within_15_minutes(site):
    asked_at = []
    for _ in range(9 * 60):  # nine hours, minute by minute
        before = len(site.asked)
        _, pause = turn()
        assert pause >= 1
        asked_at += [site.now] * (len(site.asked) - before)
        site.later(minutes=1)
    gaps = {b - a for a, b in zip(asked_at, asked_at[1:], strict=False)}
    assert min(gaps) >= pd.Timedelta(minutes=15)
    assert [v for v, _ in site.asked[:12]] == [
        8,
        9,
        10,
        11,
        12,
        13,
        2,
        3,
        4,
        5,
        6,
        7,
    ]  # a round, then six hours after it
    assert [v for v, _ in site.asked[12:]] == [8, 9, 10, 11, 12, 13, 2, 3, 4, 5, 6, 7]
    assert asked_at[12] - asked_at[0] == pd.Timedelta(hours=6)


def test_it_waits_and_does_not_spin(site):
    assert turn()[0] == {"moisture10": 1}
    assert turn(due_only=False) == ({}, 60) and len(site.asked) == 1


def test_only_what_is_new_is_asked_for(site):
    turn()
    assert site.asked == [(8, "2026-12-24")]  # the first time: from yesterday
    site.later(days=3)
    for _ in range(12):
        turn()
        site.later(minutes=15)
    assert (8, "2026-12-25") in site.asked  # from the newest value that we have
    site.later(days=90)
    for _ in range(12):
        turn()
        site.later(minutes=15)
    assert site.asked[-1][1] == "2027-02-25"  # no more than 31 days


@pytest.mark.parametrize("status", [302, 401, 403, 404, 429])
def test_a_refusal_ends_a_day_of_asking(site, status):
    site.status = status
    assert turn()[0] == {"moisture10": -1}
    site.later(hours=23)
    assert turn()[0] == {} and len(site.asked) == 1
    site.later(hours=2)
    site.status = 200
    assert list(turn()[0].values()) == [1]


def test_every_series_has_its_words_and_the_place_is_closed():
    with semantics.TABLE.open(encoding="utf-8", newline="") as f:
        known = {r["variable"]: r["long_name"] for r in csv.DictReader(f) if r["source"] == ovf_soil.NAME}
    assert known == {q.variable: q.label for q in ovf_soil.FEEDS.values()} and len(known) == 12
    assert all(slovenian(n) for n in known.values())
    assert ACCESS[ovf_soil.NAME][0] == "restricted" and f"raw/{ovf_soil.NAME}" in backup.PRECIOUS
    # the site shows a licence only up to the first of these signs: "own terms" must be what is left (D-225)
    assert re.split(r"[;:(]|\. |, ", ovf_soil.PROVENANCE["licence"])[0] == "own terms"
    assert ";" not in ovf_soil.PROVENANCE["licence"] and "CC" not in ovf_soil.PROVENANCE["licence"]
    for q in ovf_soil.FEEDS.values():
        m = ovf_soil.described(q)
        n = normalise.normalise(ovf_soil.NAME, {"source": ovf_soil.NAME, **m.record()}, semantics.rows())
        assert not n.needs_review, (n.key, n.review)
        assert (n.statistic, n.time_label) == ("instant", "instant")
        assert completeness.feed_of(ovf_soil.NAME, m.series_id) is not None
