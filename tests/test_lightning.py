import datetime as dt
import logging

import pandas as pd
import pytest

from soca_fm.ingest import geo, lightning as L

T0 = pd.Timestamp("2025-07-01 16:30", tz="UTC")
SQUARE = {"SI041": {"name": "A", "polygons": [[[[14, 46], [15, 46], [15, 47], [14, 47], [14, 46]],
                                              [[14.4, 46.4], [14.6, 46.4], [14.6, 46.6], [14.4, 46.6], [14.4, 46.4]]]]},
          "SI044": {"name": "B", "polygons": [[[[13, 45], [14, 45], [14, 46], [13, 46], [13, 45]]]]}}


@pytest.fixture(autouse=True)
def regions(monkeypatch):
    monkeypatch.setattr(geo, "nuts3_regions", lambda: SQUARE)


def flashes(*rows):
    return pd.DataFrame([{"slot": s, "time": s, "lat": a, "lon": o, "duration_ms": 100.0, "footprint_px": 3.0,
                          "groups": 5.0, "events": 20.0} for s, a, o in rows], columns=L.COLS)


def test_regions_and_holes():
    assert list(L.regions_of([46.2, 46.5, 45.5, 48], [14.2, 14.5, 13.5, 14.2])) == ["SI041", "", "SI044", ""]


def test_counts_keep_zeros_and_gaps():
    slots = {T0: False, T0 + 3 * L.STEP: True}
    c = L.counts(flashes((T0, 46.2, 14.2), (T0, 45.5, 13.5), (T0, 48, 14.2)), slots)
    si = c[c.series_id == "lightning:SI:flash_count"]
    assert list(si.value) == [2, 0] and list(si.quality_flag.eq("suspect")) == [False, True]
    assert c[c.series_id == "lightning:SI044:flash_count"].value.sum() == 1
    none = L.counts(flashes(), {T0: False})
    assert len(none) == 3 and not none.value.any()


def test_second_run_fetches_only_what_is_missing(monkeypatch, tmp_path):
    from soca_fm.ingest import common
    if not common.HAS_PARQUET:
        monkeypatch.setattr(L.pd, "read_parquet", None)
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    day = dt.date(2025, 7, 1)
    have = [T0]
    asked = []
    monkeypatch.setattr(L, "list_day", lambda s, d: {t: "u" for t in have} if d == day else {})
    monkeypatch.setattr(L, "fetch", lambda s, t, u: asked.append(t) or (t, flashes((t, 46.2, 14.2)), False))
    assert L.run_month(None, day, L.START, 2) == 1
    have.append(T0 + L.STEP)
    assert L.run_month(None, day, L.START, 2) == 1
    assert asked == have
    ev, slots = L.load_month("2025-07")
    assert len(ev) == 2 and sorted(slots) == have and not any(slots.values())
    assert L.run_month(None, day, L.START, 2) == 0


class _Answers:
    """A session that gives the same status and content to every request."""

    def __init__(self, status, content=b""):
        self.status, self.content, self.asked = status, content, 0

    def request(self, method, url, **kw):
        self.asked += 1
        return type("R", (), {"status_code": self.status, "content": self.content})()


def test_only_a_file_that_came_counts_as_unreadable(monkeypatch):
    def parse(content, slot):
        raise ValueError("not a flash file")

    monkeypatch.setattr(L, "parse", parse)
    monkeypatch.setattr(L, "_headers", dict)
    real = L.http_fetch
    monkeypatch.setattr(L, "http_fetch", lambda *a, **kw: real(*a, sleep=lambda s: None, **kw))
    assert L.fetch(_Answers(200, b"broken"), T0, "http://x/u") == L.UNREADABLE
    assert L.fetch(_Answers(503), T0, "http://x/u") is None
    assert L.fetch(_Answers(404), T0, "http://x/u") is None

    def refused(*a, **kw):
        raise L.FetchError("no connection")

    monkeypatch.setattr(L, "http_fetch", refused)
    assert L.fetch(None, T0, "http://x/u") is None


def test_an_unreadable_file_is_given_up_and_stays_a_gap(monkeypatch, tmp_path, caplog):
    from soca_fm.ingest import common

    if not common.HAS_PARQUET:
        monkeypatch.setattr(L.pd, "read_parquet", None)
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    day, bad, down = T0.date(), T0 + L.STEP, T0 + 2 * L.STEP
    urls = {T0: "a", bad: "b", down: "c"}
    answers = {"a": (T0, flashes(), False), "b": L.UNREADABLE, "c": None, "b2": (bad, flashes(), False)}
    asked = []
    monkeypatch.setattr(L, "list_day", lambda s, d: urls if d == day else {})
    monkeypatch.setattr(L, "fetch", lambda s, t, u: asked.append(u) or answers[u])
    caplog.set_level(logging.WARNING, logger=L.log.name)
    for _ in range(L.GIVE_UP - 1):
        assert L._month(None, day.replace(day=1), L.START, 2)[2] == 2
    assert "stays missing" not in caplog.text
    for _ in range(3):  # given up in the first of these; the one that could not be had is asked for on and on
        assert L._month(None, day.replace(day=1), L.START, 2)[2] == 1
    assert (asked.count("a"), asked.count("b"), asked.count("c")) == (1, L.GIVE_UP, L.GIVE_UP + 2)
    assert caplog.text.count("stays missing") == 1
    assert sorted(L.load_month("2025-07")[1]) == [T0]  # a gap, not a zero
    urls[bad] = "b2"  # a newer file of the same interval
    assert L.run_month(None, day.replace(day=1), L.START, 2) == 1
    assert sorted(L.load_month("2025-07")[1]) == [T0, bad] and L.load_unreadable("2025-07") == {}
