"""The shared helpers of the connectors (plan 09 A): time, text, HTTP, chunks, metadata."""
import datetime as dt
import json
import logging
import os
import socket
import time

import pandas as pd
import pytest
import requests
from urllib3.exceptions import MaxRetryError, ProtocolError

from soca_fm.ingest import chunks, common, http, meta, textutil, timeutil
from soca_fm.ingest.chunks import SAVED, Chunk, StopRun
from soca_fm.ingest.contract import Options


# ------------------------------------------------------------------ time
def test_local_to_utc_summer_and_winter():
    t = pd.Series(pd.to_datetime(["2024-01-15 12:00", "2024-07-15 12:00"]))
    out = timeutil.local_to_utc(t)
    assert list(out.dt.strftime("%H:%M")) == ["11:00", "10:00"]
    assert str(out.dt.tz) == "UTC"


def test_repeated_autumn_hour_has_three_explicit_answers():
    amb = pd.Timestamp("2024-10-27 02:30")            # happens twice
    assert pd.isna(timeutil.local_to_utc(amb))        # default: unknown, never a guess
    assert timeutil.local_to_utc(amb, ambiguous="first") == pd.Timestamp("2024-10-27 00:30", tz="UTC")
    assert timeutil.local_to_utc(amb, ambiguous="second") == pd.Timestamp("2024-10-27 01:30", tz="UTC")
    with pytest.raises(ValueError):
        timeutil.local_to_utc(amb, ambiguous="infer")
    s = pd.Series(pd.to_datetime(["2024-10-27 01:59", "2024-10-27 02:00", "2024-10-27 02:59", "2024-10-27 03:00"]))
    assert list(timeutil.is_ambiguous(s)) == [False, True, True, False]
    assert timeutil.is_ambiguous(amb) is True


def test_skipped_spring_hour():
    gone = pd.Timestamp("2024-03-31 02:30")
    assert timeutil.local_to_utc(gone) == pd.Timestamp("2024-03-31 01:00", tz="UTC")       # shifted to 03:00 local
    assert pd.isna(timeutil.local_to_utc(gone, nonexistent="NaT"))


def test_shapes_are_kept():
    idx = pd.DatetimeIndex(["2024-05-01 10:00"])
    assert isinstance(timeutil.local_to_utc(idx), pd.DatetimeIndex)
    s = pd.Series(idx, index=[7], name="t")
    out = timeutil.local_to_utc(s)
    assert list(out.index) == [7] and out.name == "t"
    assert isinstance(timeutil.local_to_utc(pd.Timestamp("2024-05-01 10:00")), pd.Timestamp)
    with pytest.raises(ValueError):
        timeutil.local_to_utc(pd.Timestamp("2024-05-01 10:00", tz="UTC"))


def test_cet_is_fixed_all_year():
    t = pd.Series(pd.to_datetime(["2024-01-15 12:00", "2024-07-15 12:00", "2024-10-27 02:30"]))
    assert list(timeutil.cet_to_utc(t).dt.strftime("%H:%M")) == ["11:00", "11:00", "01:30"]


def test_as_utc_and_day_label():
    assert timeutil.as_utc(pd.Timestamp("2024-07-01 12:00")) == pd.Timestamp("2024-07-01 12:00", tz="UTC")
    assert timeutil.as_utc(pd.Timestamp("2024-07-01 12:00", tz="Europe/Ljubljana")).hour == 10
    # the local day of an instant shortly after local midnight is the new day, stamped 00:00 UTC
    late = pd.Timestamp("2024-07-01 22:30", tz="UTC")           # 00:30 on 2 July in Slovenia
    assert timeutil.local_day_label(late) == pd.Timestamp("2024-07-02", tz="UTC")
    assert timeutil.local_day_label(pd.Timestamp("2024-07-01 15:00")) == pd.Timestamp("2024-07-01", tz="UTC")
    assert timeutil.utc_to_local(late) == pd.Timestamp("2024-07-02 00:30")


# ------------------------------------------------------------------ text
def test_slug_variants_reproduce_the_keys_on_disk():
    assert textutil.slug("Šentjur  pri Celju") == "sentjur_pri_celju"
    assert textutil.slug("Šentjur  pri Celju", letters="sl") == "šentjur_pri_celju"
    # energy_charts: every other character one underscore, nothing collapsed
    old = lambda s: "".join(c.lower() if c.isalnum() else "_" for c in s).strip("_")      # noqa: E731
    for name in ("Fossil brown coal / lignite", "Hydro Run-of-River", "Cross border  electricity trading", " Load "):
        assert textutil.slug(name, letters="unicode", collapse=False) == old(name)


def test_to_number():
    assert textutil.to_number("2,5", decimal=",") == 2.5
    assert textutil.to_number("25.724", decimal=",", thousands=".") == 25724
    assert textutil.to_number("<2", strip="<") == 2
    assert textutil.to_number("-") is None and textutil.to_number("") is None and textutil.to_number(None) is None
    assert textutil.to_number("-999", missing=("-999",)) is None
    assert textutil.to_number("abc") is None and textutil.to_number(float("nan")) is None
    s = textutil.to_number(pd.Series(["1,5", "-", "x", None]), decimal=",")
    assert s[0] == 1.5 and s[1:].isna().all()


def test_norm_name_and_tags():
    assert textutil.norm_name("Škofja Loka - Suha") == "skofjalokasuha"
    assert textutil.norm_name("Črni  Vrh", keep_spaces=True) == "crni vrh"
    assert textutil.strip_tags("<b>HE&nbsp;Fala</b>\n <i>x</i>") == "HE\xa0Fala x".replace("\xa0", " ")


# ------------------------------------------------------------------ http
def test_redaction_is_exact_not_greedy():
    u = "https://x.y/api?securityToken=abc&keyword=flow&userType=3&apikey=k&monkey=1&client_secret=s&sig=zz&key=1"
    r = http.redact_url(u)
    assert "keyword=flow" in r and "userType=3" in r and "monkey=1" in r          # harmless names stay
    for secret in ("abc", "apikey=k", "client_secret=s", "sig=zz", "&key=1"):
        assert secret not in r
    assert http.redact_obj({"X-Key": "a", "station_key": "b", "myToken": "c", "user": "u"}) == \
        {"X-Key": "REDACTED", "station_key": "b", "myToken": "REDACTED", "user": "REDACTED"}
    assert common.redact_url is http.redact_url and common.get_session is http.get_session


class _Resp:
    def __init__(self, status, body=""):
        self.status_code, self.text = status, body


class _Sess:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), 0

    def request(self, method, url, **kw):
        self.calls += 1
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def test_fetch_retries_transient_and_returns_the_rest():
    naps = []
    s = _Sess([_Resp(503), requests.ConnectionError("x"), _Resp(200)])
    assert http.fetch(s, "https://a/b?token=T", attempts=4, backoff=5, sleep=naps.append).status_code == 200
    assert s.calls == 3 and naps == [5, 10]
    s = _Sess([_Resp(404)])
    assert http.fetch(s, "https://a/b", sleep=naps.append).status_code == 404 and s.calls == 1
    s = _Sess([_Resp(500), _Resp(500)])
    assert http.fetch(s, "https://a/b", attempts=2, sleep=lambda x: None).status_code == 500
    s = _Sess([requests.Timeout("t"), requests.Timeout("t")])
    with pytest.raises(http.FetchError) as e:
        http.fetch(s, "https://a/b?token=SECRET", attempts=2, sleep=lambda x: None)
    assert "SECRET" not in str(e.value) and "a/b" in str(e.value)


def test_fetch_names_the_error_at_the_root_but_no_text():
    reset = ConnectionResetError(104, "reset at /b?token=SECRET")
    lost = MaxRetryError(None, "/b?token=SECRET", ProtocolError("aborted", reset))
    with pytest.raises(http.FetchError) as e:
        try:
            raise KeyError("what the caller was busy with")          # no reason of ours
        except KeyError:
            http.fetch(_Sess([requests.ConnectionError(lost)]), "https://a/b?token=SECRET", attempts=1)
    assert str(e.value) == "a/b: ConnectionError (ConnectionResetError) after 1 tries"
    with pytest.raises(http.FetchError, match=r": Timeout after 1 tries$"):
        http.fetch(_Sess([requests.Timeout("t")]), "https://a/b", attempts=1)


def test_fetch_names_a_refused_port():
    """With the real session: requests and urllib3 wrap the error in their own way."""
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    with pytest.raises(http.FetchError, match=r": ConnectionError \(ConnectionRefusedError\) after 1 tries$"):
        http.fetch(http.get_session(retries=0), f"http://127.0.0.1:{port}/x?token=SECRET", attempts=1, timeout=10)


def test_fetch_retry_if_and_quota():
    naps = []
    s = _Sess([_Resp(200, "busy"), _Resp(200, "ok")])
    r = http.fetch(s, "https://a/b", retry_if=lambda r: r.text == "busy" and "server busy", backoff=1, sleep=naps.append)
    assert r.text == "ok" and naps == [1]
    s = _Sess([_Resp(429), _Resp(429), _Resp(200)])
    r = http.fetch(s, "https://a/b", attempts=1, quota_wait=lambda r: 60 if r.status_code == 429 else None,
                   sleep=naps.append)
    assert r.status_code == 200 and naps[-2:] == [60, 60]          # quota waits are not attempts


# ------------------------------------------------------------------ chunks
def _name(prefix):
    return lambda a, b, is_open: f"{prefix}_{a:%Y}" + ("" if not is_open else "_open")


def test_plan_years_months_days():
    today = dt.date(2026, 12, 20)
    y = chunks.plan_years(dt.date(2024, 3, 1), dt.date(2026, 12, 19), name=_name("y"), today=today)
    assert [c.name for c in y] == ["y_2024", "y_2025", "y_2026_open"]
    assert (y[0].start, y[0].end, y[0].open) == (dt.date(2024, 3, 1), dt.date(2024, 12, 31), False)
    assert y[-1].end == dt.date(2026, 12, 19) and y[-1].open
    # a plan that ends in the past has no open chunk
    assert not any(c.open for c in chunks.plan_years(dt.date(2020, 1, 1), dt.date(2021, 12, 31), name=_name("y"),
                                                      today=today))
    m = chunks.plan_months(dt.date(2026, 10, 15), dt.date(2026, 12, 19), today=today, open_last=2,
                           name=lambda a, b, o: f"{a:%Y%m}")
    assert [(c.name, c.open) for c in m] == [("202610", False), ("202611", True), ("202612", True)]
    assert m[0].start == dt.date(2026, 10, 15) and m[0].end == dt.date(2026, 10, 31)
    d = chunks.plan_days(dt.date(2026, 11, 1), dt.date(2026, 12, 19), 31, today=today,
                         name=lambda a, b, o: f"{a:%m%d}_{b:%m%d}")
    assert [c.name for c in d] == ["1101_1201", "1202_1219"] and d[-1].open and not d[0].open


def test_todo_rule(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    df = pd.DataFrame({"series_id": ["a"], "timestamp": [pd.Timestamp("2024-01-01", tz="UTC")], "value": [1.0]})
    closed, closed_empty, missing = Chunk("c1"), Chunk("c2"), Chunk("c3")
    fresh, stale, open_empty = Chunk("o1", open=True), Chunk("o2", open=True), Chunk("o3", open=True)
    for c in (closed, fresh, stale):
        common.save_frame(df, "s", c.name)
    common.mark_empty("s", "c2")
    common.mark_empty("s", "o3")
    old = time.time() - 3 * 86400
    os.utime(common.out_path("s", "o2"), (old, old))
    allc = [closed, closed_empty, missing, fresh, stale, open_empty]
    left = chunks.todo("s", allc, refresh_open_after=dt.timedelta(days=1))
    assert [c.name for c in left] == ["c3", "o2", "o3"]
    assert chunks.todo("s", allc, force=True, refresh_open_after=dt.timedelta(days=1)) == allc
    with pytest.raises(ValueError):
        chunks.todo("s", [closed, Chunk("c1")])
    assert chunks.progress("s", allc) == (4, 6, 1)        # o3 had nothing and was never asked as an open chunk
    # an open chunk that had nothing is asked again only after recheck_empty_after
    chunks.mark_open_empty("s", "o3")
    assert [c.name for c in chunks.todo("s", allc, refresh_open_after=dt.timedelta(days=1))] == ["c3", "o2"]
    os.utime(tmp_path / "s" / "_empty_open" / "o3", (old, old))
    assert "o3" in [c.name for c in chunks.todo("s", allc, refresh_open_after=dt.timedelta(days=1))]
    assert "o3" not in [c.name for c in chunks.todo("s", allc, refresh_open_after=dt.timedelta(days=1),
                                                    recheck_empty_after=dt.timedelta(days=30))]
    # NEVER: an open chunk on disk is left alone however old
    assert "o2" not in [c.name for c in chunks.todo("s", allc, refresh_open_after=chunks.NEVER)]


def test_run_chunks(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "prov")
    df = pd.DataFrame({"series_id": ["a"], "timestamp": [pd.Timestamp("2024-01-01", tz="UTC")], "value": [1.0]})
    common.save_frame(df, "s", "old_name")          # what the open chunk replaces
    plan = [Chunk("ok"), Chunk("empty"), Chunk("boom"), Chunk("open_empty", open=True),
            Chunk("new_name", open=True, supersedes=("old_name",)), Chunk("self")]
    seen = []

    def fetch_one(c):
        if c.name == "boom":
            raise RuntimeError("provider down")
        if c.name == "self":
            common.save_frame(df, "s", "self")
            return SAVED
        return pd.DataFrame() if "empty" in c.name else df

    assert chunks.run_chunks("s", plan, fetch_one, Options(dry_run=True)) == [c.name for c in plan]
    assert not common.out_path("s", "ok").exists()            # a dry run writes nothing
    with caplog.at_level(logging.ERROR):
        written = chunks.run_chunks("s", plan, fetch_one, Options(), after=lambda c, f: seen.append(c.name))
    assert written == ["ok", "new_name", "self"] and seen == written
    assert any("boom failed" in r.getMessage() for r in caplog.records)
    assert (tmp_path / "s" / "_empty" / "empty").exists()                 # closed and empty: not asked again
    assert not (tmp_path / "s" / "_empty" / "open_empty").exists()        # open and empty: asked again later
    assert (tmp_path / "s" / "_empty_open" / "open_empty").exists()
    assert not common.out_path("s", "old_name").exists() and common.out_path("s", "new_name").exists()
    # second run: only the failed and the open-and-empty chunk are left (the open one on disk is fresh)
    assert chunks.run_chunks("s", plan, fetch_one, Options(dry_run=True)) == ["boom"]
    # a failure with nothing written fails the run; StopRun ends it quietly
    with pytest.raises(RuntimeError):
        chunks.run_chunks("s", [Chunk("boom")], fetch_one, Options())

    def stop(c):
        raise StopRun("quota")
    assert chunks.run_chunks("s", [Chunk("x1"), Chunk("x2")], stop, Options()) == []


def test_superseded_file_survives_a_failed_fetch(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "prov")
    df = pd.DataFrame({"series_id": ["a"], "timestamp": [pd.Timestamp("2024-01-01", tz="UTC")], "value": [1.0]})
    common.save_frame(df, "s", "old_name")

    def boom(c):
        raise RuntimeError("x")
    with pytest.raises(RuntimeError):
        chunks.run_chunks("s", [Chunk("new_name", open=True, supersedes=("old_name",))], boom, Options())
    assert common.out_path("s", "old_name").exists()


# ------------------------------------------------------------------ metadata
def test_period_spellings():
    for old, new in [("1D", "1 day"), ("1d", "1 day"), ("1h", "1 hour"), ("15min", "15 minutes"), ("P10D", "10 days"),
                     ("PT15M", "15 minutes"), ("1M", "1 month"), ("1Y", "1 year"), ("1W", "1 week"),
                     ("10min", "10 minutes"), ("1 days", "1 day"), ("30 minute", "30 minutes")]:
        assert meta.period(old) == new, old
    for irregular in ("~5min", "1-2min", "10-30min", "irregular", None, "10min (2021→) / 30min"):
        assert meta.period(irregular) is None


def test_series_meta_validates():
    m = meta.SeriesMeta("a:b", station_id=12, lat=46.1, lon=14.5, period="1 day", time_label="local_day",
                        time_source="feed", unit="m3/s", extra={"region": "SI"}, aliases={"station": "station_id"})
    assert m.record() == {"series_id": "a:b", "station_id": "12", "unit": "m3/s", "period": "1 day",
                          "time_label": "local_day", "time_source": "feed", "lat": 46.1, "lon": 14.5,
                          "station": "12", "region": "SI"}
    assert meta.SeriesMeta("x", lat=float("nan")).lat is None
    for bad in (dict(lat="46.1"), dict(lon=True), dict(lat=95.0), dict(period="1D"), dict(time_label="end"),
                dict(time_source="machine"), dict(extra={"unit": "m"}), dict(aliases={"st": "station"})):
        with pytest.raises((TypeError, ValueError)):
            meta.SeriesMeta("x", **bad)
    with pytest.raises(ValueError):
        meta.SeriesMeta("")
    assert meta.validate_record(m.record()).station_id == "12"


def test_write_series_meta_takes_both_forms(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    meta._warned.clear()
    with caplog.at_level(logging.WARNING):
        p = meta.write_series_meta("s", [
            meta.SeriesMeta("new", unit="m", lat=46.0, lon=14.0),
            {"series_id": "old", "lat": "46,5", "lon": "14.5", "station": "x", "odd_name": 1},
            {"series_id": "old2", "other_odd": 2}])
    recs = {r["series_id"]: r for r in map(json.loads, p.read_text(encoding="utf-8").splitlines())}
    assert recs["new"] == {"source": "s", "series_id": "new", "unit": "m", "lat": 46.0, "lon": 14.0}
    assert recs["old"]["lat"] == 46.5 and recs["old"]["lon"] == 14.5          # numeric text becomes a number
    warnings = [r.getMessage() for r in caplog.records if "names outside the fixed set" in r.getMessage()]
    assert len(warnings) == 1 and "odd_name" in warnings[0]                   # once per source
    assert common.write_series_meta("s", [meta.SeriesMeta("new", unit="m", lat=46.0, lon=14.0)]) == p


def test_superseded_by_pattern(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "prov")
    df = pd.DataFrame({"series_id": ["a"], "timestamp": [pd.Timestamp("2024-01-01", tz="UTC")], "value": [1.0]})
    for n in ("daily_p1_19810101_20261201", "daily_p1_19810101_20261218", "daily_p2_19810101_20261218"):
        common.save_frame(df, "s", n)
    c = Chunk("daily_p1_19810101", open=True, supersedes=("daily_p1_19810101_????????", "daily_p1_19810101*"))
    assert chunks.run_chunks("s", [c], lambda c: df, Options()) == ["daily_p1_19810101"]
    left = sorted(f.name.split(".")[0] for f in (tmp_path / "s").glob("daily_*"))
    assert left == ["daily_p1_19810101", "daily_p2_19810101_20261218"]       # its own file and the other point stay


def test_local_time_of_a_live_reading_in_the_repeated_hour():
    from soca_fm.ingest import timeutil as tu
    t = pd.Timestamp("2026-10-25 02:15")                      # twice that night: 00:15 and 01:15 UTC
    utc = lambda x: pd.Timestamp(x, tz="UTC")
    assert tu.local_to_utc_near(t, utc("2026-10-25 00:20")) == utc("2026-10-25 00:15")     # first pass
    assert tu.local_to_utc_near(t, utc("2026-10-25 01:20")) == utc("2026-10-25 01:15")     # second pass
    assert tu.local_to_utc_near(t, utc("2026-10-25 01:13")) == utc("2026-10-25 01:15")     # our clock a little behind
    assert tu.local_to_utc_near(pd.Timestamp("2026-07-01 12:00"), utc("2026-07-01 10:05")) == utc("2026-07-01 10:00")
    s = pd.Series(pd.to_datetime(["2026-10-25 02:15", "2026-10-25 01:59", None]))
    got = tu.local_to_utc_near(s, utc("2026-10-25 00:20"))
    assert list(got[:2]) == [utc("2026-10-25 00:15"), utc("2026-10-24 23:59")] and pd.isna(got[2])


def test_run_chunks_in_parallel_and_skipped(tmp_path, monkeypatch):
    """Several chunks at a time give what one at a time gives, in the order of the plan; a chunk
    answered with SKIPPED is neither stored nor marked nor counted as a failure."""
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "prov")
    df = pd.DataFrame({"series_id": ["a"], "timestamp": [pd.Timestamp("2024-01-01", tz="UTC")], "value": [1.0]})
    plan = [Chunk(f"c{i}") for i in range(8)] + [Chunk("later"), Chunk("empty"), Chunk("boom")]
    seen = []

    def fetch_one(c):
        if c.name == "boom":
            raise RuntimeError("provider down")
        if c.name == "later":
            return chunks.SKIPPED
        return pd.DataFrame() if c.name == "empty" else df

    written = chunks.run_chunks("s", plan, fetch_one, Options(), after=lambda c, f: seen.append(c.name), workers=4)
    assert written == [f"c{i}" for i in range(8)] and seen == written
    assert (tmp_path / "s" / "_empty" / "empty").exists() and not (tmp_path / "s" / "_empty" / "later").exists()
    assert [c.name for c in chunks.todo("s", plan)] == ["later", "boom"]          # both are asked again
    with pytest.raises(RuntimeError, match=r"1 chunk\(s\) failed and nothing was written: 1 x RuntimeError. The first: provider down"):
        chunks.run_chunks("s", [Chunk("boom")], fetch_one, Options(), workers=4)
    assert chunks.run_chunks("s", [Chunk("later")], fetch_one, Options(), workers=4) == []   # skipped: no failure


# ------------------------------------------------------------------ closed means complete (D-135)
DEC18, JAN3 = dt.date(2026, 12, 18), dt.date(2027, 1, 3)


@pytest.fixture
def parts(tmp_path, monkeypatch):
    """A provider of one file per year, and a way to run it on a day: ``run(day)`` -> the years it was asked for."""
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "prov")

    class Parts:
        settle = dt.timedelta(days=1)
        answer = staticmethod(lambda c: pd.DataFrame(
            {"series_id": ["a"], "timestamp": [pd.Timestamp("2026-06-30", tz="UTC")], "value": [1.0]}))

        def plan(self, day):
            return chunks.plan_years(dt.date(2025, 1, 1), day - dt.timedelta(days=1), today=day, settle=self.settle,
                                     name=lambda a, b, is_open: str(a.year))

        def run(self, day, fail=False):
            asked = []

            def fetch_one(c):
                asked.append(c.name)
                if fail:
                    raise RuntimeError("provider down")
                return self.answer(c)
            try:
                chunks.run_chunks("s", self.plan(day), fetch_one, Options(today=day), refresh_open_after=chunks.NEVER)
            except RuntimeError:
                assert fail
            for name in asked:
                if common.out_path("s", name).exists() and not fail:
                    self.time_of(name, day)
            return asked

        def time_of(self, name, day):
            t = dt.datetime.combine(day, dt.time(12)).timestamp()
            os.utime(common.out_path("s", name), (t, t))

        def left(self, day):
            d, t, o = chunks.progress("s", self.plan(day), today=day)
            return t - d - o
    return Parts()


def test_a_year_fetched_before_its_end_is_asked_once_more(parts):
    assert parts.run(DEC18) == ["2025", "2026"]
    assert parts.left(DEC18) == 0 and parts.run(dt.date(2026, 12, 30)) == []       # open: as before
    assert parts.left(JAN3) == 1                                                  # the scheduler starts it again
    assert parts.run(JAN3) == ["2026", "2027"]
    # the answer ends on 30 June, as the police's does: that is all there is, and nobody asks again
    for day in (JAN3, dt.date(2027, 1, 4), dt.date(2027, 6, 1), dt.date(2028, 6, 1)):
        assert "2026" not in [c.name for c in chunks.todo("s", parts.plan(day), today=day)]


def test_a_year_is_not_asked_before_its_last_day_can_be_had(parts):
    parts.settle = dt.timedelta(days=60)
    parts.run(DEC18)
    assert parts.left(JAN3) == 0 and "2026" not in parts.run(JAN3)
    assert parts.run(dt.date(2027, 3, 1)) == []                                     # 31 December + 60 days
    assert parts.run(dt.date(2027, 3, 2)) == ["2026"] and parts.run(dt.date(2027, 3, 3)) == []


def test_a_year_fetched_after_its_end_is_done(parts):
    parts.run(JAN3)
    assert parts.left(JAN3) == 0 and parts.run(dt.date(2027, 1, 4)) == []


def test_nothing_new_or_nothing_at_all_ends_the_asking_and_a_failure_does_not(parts):
    parts.run(DEC18)
    assert parts.run(JAN3, fail=True) == ["2026", "2027"] and parts.run(JAN3, fail=True) == ["2026", "2027"]
    parts.answer = lambda c: None                                                 # the provider has nothing (any more)
    assert "2026" in parts.run(JAN3) and "2026" not in parts.run(dt.date(2027, 1, 4))
    assert common.out_path("s", "2026").exists()                                  # what we had stays
    assert parts.left(dt.date(2027, 1, 4)) == 0


def test_nothing_yet_is_not_nothing_for_good(parts):
    parts.settle, parts.answer = dt.timedelta(days=60), lambda c: None
    parts.run(JAN3)
    assert not (common.source_dir("s") / "_empty" / "2026").exists() and parts.left(JAN3) == 0
    parts.run(dt.date(2027, 3, 5))
    marker = common.source_dir("s") / "_empty" / "2026"
    assert marker.exists()
    made = dt.datetime(2027, 3, 5).timestamp()                                     # the day of the run, not of the test
    os.utime(marker, (made, made))
    assert "2026" not in [c.name for c in chunks.todo("s", parts.plan(dt.date(2027, 9, 1)), today=dt.date(2027, 9, 1))]


def test_the_record_and_not_the_time_of_a_copied_file_says_when_it_was_fetched(parts):
    parts.run(DEC18)
    parts.time_of("2026", dt.date(2027, 1, 2))                                     # copied without its time: looks newer
    assert parts.left(JAN3) == 1
    parts.run(JAN3)
    parts.time_of("2026", dt.date(2027, 5, 1))
    assert parts.left(dt.date(2027, 5, 2)) == 0
    parts.time_of("2026", DEC18)                                                  # the copy of December put back
    assert parts.left(dt.date(2027, 5, 2)) == 1


def test_files_from_before_the_records_are_judged_by_their_time_and_old_years_not_at_all(parts):
    parts.run(DEC18)
    assert {p.name for p in (common.source_dir("s") / "_written").iterdir()} == {"2026"}       # none for 2025
    (common.source_dir("s") / "_written" / "2026").unlink()
    parts.time_of("2025", dt.date(2025, 3, 1))                                     # whatever the file says
    assert [c.name for c in chunks.todo("s", parts.plan(JAN3), today=JAN3)] == ["2026", "2027"]
