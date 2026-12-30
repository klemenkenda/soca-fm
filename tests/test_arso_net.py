"""The shared ARSO gate: pacing, atena fallback, stopping when refused (no network)."""
import pytest
import requests

from soca_fm.ingest import _arso_net as net, common

URL = "https://meteo.arso.gov.si/x"


@pytest.fixture
def gate(tmp_path, monkeypatch):
    """Fake clock, tunnel and transport; ``direct``/``atena`` = status code or exception."""
    class G:
        now, direct, atena, calls, slept = 1_800_000_000.0, 200, 200, [], []
    g = G()
    g.calls, g.slept = [], []
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(net, "HOST", "u@atena.ijs.si")
    monkeypatch.setattr(net.time, "time", lambda: g.now)

    def sleep(s):
        g.slept.append(s)
        g.now += s
    monkeypatch.setattr(net.time, "sleep", sleep)
    monkeypatch.setattr(net, "_today", lambda: str(int(g.now // 86400)))
    monkeypatch.setattr(net._tunnel, "open", lambda: {"https": "socks5h://x"})
    monkeypatch.setattr(net._tunnel, "idle", lambda: None)

    def raw(self, method, url, **kw):
        way = "atena" if "proxies" in kw else "direct"
        g.calls.append(way)
        out = getattr(g, way)
        if isinstance(out, Exception):
            raise out
        r = requests.Response()
        r.status_code = out
        return r
    monkeypatch.setattr(net.ArsoSession, "_raw", raw)
    return g


def test_direct_first_and_paced_across_sessions(gate):
    net.arso_session().get(URL)
    net.arso_session().get(URL)
    assert gate.calls == ["direct", "direct"] and sum(gate.slept) == net.MIN_GAP_S


def test_falls_back_and_remembers_route(gate):
    gate.direct = requests.ConnectionError("dropped")
    s = net.arso_session()
    assert s.get(URL).status_code == 200 and s.get(URL).status_code == 200
    assert gate.calls == ["direct", "atena", "atena"]
    gate.now += net.ROUTE_H * 3600
    s.get(URL)
    assert gate.calls[3:] == ["direct", "atena"]


@pytest.mark.parametrize("code", [403, 429])
def test_refusal_is_not_retried_through_atena_and_pauses_all(gate, code):
    gate.direct = code
    net.arso_session().get(URL)
    with pytest.raises(net.ArsoPaused):
        net.arso_session().get("https://potresi.arso.gov.si/y")
    assert gate.calls == ["direct"]


def test_server_error_is_not_sent_through_atena(gate):
    gate.direct = 502
    assert net.arso_session().get(URL).status_code == 502 and gate.calls == ["direct"]


def test_drops_through_atena_pause_everything(gate):
    gate.direct = gate.atena = requests.ConnectionError("dropped")
    s = net.arso_session()
    for _ in range(net.STRIKES):
        with pytest.raises(requests.ConnectionError):
            s.get(URL)
    n = len(gate.calls)
    with pytest.raises(net.ArsoPaused):
        s.get(URL)
    assert len(gate.calls) == n


def test_unreachable_atena_is_not_a_strike(gate, monkeypatch):
    gate.direct = requests.ConnectionError("dropped")

    def no_tunnel():
        raise net.TunnelError("down")
    monkeypatch.setattr(net._tunnel, "open", no_tunnel)
    with pytest.raises(net.TunnelError):
        net.arso_session().get(URL)
    st = net.load_state()
    assert st["strikes"] == 0 and not st["via"]


def test_daily_limit_holds_backfills_but_not_feeds(gate, monkeypatch):
    monkeypatch.setattr(net, "DAILY_MAX", 1)
    net.arso_session(wait=True).get(URL)
    net.arso_session().get(URL)          # polled feed: still allowed
    t0 = gate.now
    net.arso_session(wait=True).get(URL)  # backfill: sleeps into the next day
    assert gate.now // 86400 == t0 // 86400 + 1 and len(gate.calls) == 3


def test_other_hosts_bypass_the_gate(gate):
    net.arso_session().get("https://download.geonames.org/export/dump/SI.zip")
    net.arso_session().get("https://evil-arso.gov.si/")
    assert not gate.slept and not (common.CACHE_DIR / "arso_net.json").exists()


# --- one job at a time (real locks, real clock) ---------------------------- #
def _in_thread(fn):
    import threading
    t = threading.Thread(target=fn, daemon=True)
    t.start()
    return t


def test_only_one_job_has_the_turn(tmp_path, monkeypatch):
    import time
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path)
    seen = []

    def feed():
        with net.turn("feed"):
            seen.append("feed")
    with net.turn("backfill", yield_after=True):
        t = _in_thread(feed)
        time.sleep(1.5)
        assert seen == []            # queued while the backfill works
    with net.turn("backfill"):       # yield_after let the feed in first
        assert seen == ["feed"]
    t.join(5)


def test_long_sleep_gives_the_turn_back_and_retakes_it(tmp_path, monkeypatch):
    import time
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path)
    seen = []

    def feed():
        with net.turn("feed"):
            seen.append("feed")
    with net.turn("backfill"):
        t = _in_thread(feed)
        time.sleep(0.2)
        net.long_sleep(2.5)
        assert seen == ["feed"]
        t2 = _in_thread(feed)
        time.sleep(1.5)
        assert seen == ["feed"]      # the turn is ours again
    t.join(5)
    t2.join(5)
    assert seen == ["feed", "feed"]


def test_second_backfill_waits_for_the_first(tmp_path, monkeypatch):
    import time
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path)
    seen = []

    def second():
        with net.backfill("b"):
            seen.append("b")
    with net.backfill("a"):
        t = _in_thread(second)
        time.sleep(1.5)
        assert seen == []
    t.join(5)
    assert seen == ["b"]


def test_waiting_jobs_are_not_reported_as_running(tmp_path, monkeypatch):
    import json
    import os
    import time
    from soca_fm.dashboard import collect
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path / "_cache")
    monkeypatch.setattr(collect, "DATA_DIR", tmp_path)
    seen = {}
    with net.turn("a"):
        t = _in_thread(lambda: net._locked("arso_turn", "b: queued, another ARSO job is working").__enter__())
        until = time.monotonic() + 30  # a busy machine may start the thread late
        while os.getpid() not in (found := collect._waiting()) and time.monotonic() < until:
            time.sleep(0.05)
        seen["queued"] = found[os.getpid()]
    t.join(30)
    assert seen["queued"]["state"] == "queued" and "another ARSO job" in seen["queued"]["why"]
    assert collect._waiting() == {}                      # it got the turn: working again
    monkeypatch.setattr(net.time, "sleep", lambda s: seen.update(asleep=collect._waiting()[os.getpid()]))
    net.long_sleep(3600, "GIS down")
    w = seen["asleep"]
    assert w["state"] == "waiting" and w["why"] == "GIS down" and 3500 < w["until"] - w["since"] <= 3601
    assert collect._waiting() == {} and json.dumps(w)


def test_meteo_blocks_newest_first_one_file_per_year(tmp_path, monkeypatch):
    import argparse
    import json
    import pandas as pd
    from soca_fm.ingest import arso_meteo as am
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "DATA_DIR", tmp_path)
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path / "_cache")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    monkeypatch.setattr(net, "YIELD_S", 0)
    monkeypatch.setattr(am, "stations", lambda *a, **k: pd.DataFrame([{"id": "1", "type": 3}, {"id": "2", "type": 2}]))
    asked = []

    def fake(sess, lim, dataset, vars_, sid, a, b):
        asked.append((sid, a.year, b.year))
        common.note_request({"url": f"u/{sid}/{a}"})
        days = pd.date_range(a, b, freq="D", tz="UTC")
        days = days[days.year != 2012]                       # a year without data
        return ({"params": {"p": {"name": "t", "unit": "C"}}},
                pd.DataFrame({"series_id": f"arso:meteo:daily:{sid}:t", "timestamp": days, "value": 1.0}))
    monkeypatch.setattr(am, "fetch", fake)
    from soca_fm.ingest import cli
    (product,), opts = cli.parse_command(am, ["--dataset", "daily", "--start", "2008-01-01", "--end", "2019-12-31",
                                              "--pause", "0"])
    assert product == "daily"
    am.run(product, opts)
    parts = [(2015, 2016), (2017, 2018), (2019, 2019), (2010, 2011), (2012, 2013), (2014, 2014), (2008, 2009)]
    assert asked == [(i, *p) for block in (parts[:3], parts[3:6], parts[6:]) for i in "12" for p in block]
    files = sorted(f.name.split(".")[0] for f in (tmp_path / "raw/arso_meteo").glob("daily_1_*"))
    assert files == [f"daily_1_{y}" for y in range(2008, 2020) if y != 2012]
    assert (tmp_path / "raw/arso_meteo/_empty/daily_1_2012").exists()
    recs = [json.loads(x) for f in (tmp_path / "provenance").rglob("*.jsonl") for x in f.read_text().splitlines()]
    assert len(recs) == 24 and all(len(r["requests"]) in (1, 3) for r in recs)   # those of its block
    assert am.run(product, opts) == []
    assert len(asked) == 14                                  # nothing is asked twice


def test_meteo_closed_station_is_not_asked_again_for_the_open_year(tmp_path, monkeypatch):
    import argparse
    import os
    import time
    import pandas as pd
    from soca_fm.ingest import arso_meteo as am
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path / "_cache")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    monkeypatch.setattr(net, "YIELD_S", 0)
    monkeypatch.setattr(am, "stations", lambda *a, **k: pd.DataFrame([{"id": "1", "type": 3}]))
    monkeypatch.setattr(am, "station_ids_cached", lambda *a, **k: ["1"])
    asked = []
    monkeypatch.setattr(am, "fetch", lambda *a: asked.append(a[4:]) or ({}, pd.DataFrame()))
    import datetime as dt
    from soca_fm.ingest import chunks, cli
    year = (dt.date.today() - dt.timedelta(days=1)).year
    command = ["daily", "--start", f"{year}-01-01", "--pause", "0"]
    (product,), opts = cli.parse_command(am, command)
    am.run(product, opts)
    am.run(product, opts)
    name = f"daily_1_{year}"
    assert len(asked) == 1 and cli.progress_of("arso_meteo " + " ".join(command)) == (1, 1, 0)
    marker = tmp_path / "raw/arso_meteo/_empty_open" / name
    old = time.time() - (am.RECHECK_DAYS + 1) * 86400
    os.utime(marker, (old, old))      # a month later: ask again
    am.run(product, opts)
    assert len(asked) == 2


def test_a_tunnel_that_ends_at_once_is_tried_again(monkeypatch):
    t, tries, slept = net.Tunnel(), [], []

    def start():
        tries.append(1)
        if len(tries) < 3:
            raise net.TunnelError("no ssh tunnel to atena (ssh exit 255)")
        t.proc = type("P", (), {"poll": lambda self: None})()

    monkeypatch.setattr(t, "_start", start)
    monkeypatch.setattr(net.time, "sleep", slept.append)
    assert t.open()["https"].startswith("socks5h://")
    assert len(tries) == 3 and slept == list(net.TUNNEL_RETRY_S)
    t.proc, tries[:] = None, []
    monkeypatch.setattr(t, "_start", lambda: (tries.append(1), (_ for _ in ()).throw(net.TunnelError("down"))))
    with pytest.raises(net.TunnelError):
        t.open()
    assert len(tries) == 3                                       # three tries, then the poll fails as before


def test_the_operators_see_how_sentinel_reaches_arso(gate, monkeypatch):
    from soca_fm.jobs import supervisor

    assert supervisor.arso_route(gate.now) == {}                       # nothing known: nothing to say
    gate.direct = requests.ConnectionError("dropped")
    net.arso_session().get(URL)                                        # through atena
    got = supervisor.arso_route(gate.now)
    assert set(got) == {"arso_direct"} and got["arso_direct"]["level"] == "warning"
    gate.now += 60

    def no_tunnel():
        raise net.TunnelError("no ssh tunnel to atena.ijs.si (ssh exit 255)")
    monkeypatch.setattr(net._tunnel, "open", no_tunnel)
    with pytest.raises(net.TunnelError):
        net.arso_session().get(URL)
    got = supervisor.arso_route(gate.now)
    assert got["arso_tunnel"]["level"] == "critical" and "ssh exit 255" in got["arso_tunnel"]["text"]
    monkeypatch.setattr(net._tunnel, "open", lambda: {"https": "socks5h://x"})
    gate.now += 60
    net.arso_session().get(URL)                                        # the tunnel is back: the alert goes
    assert "arso_tunnel" not in supervisor.arso_route(gate.now)


def test_a_key_of_its_own_keeps_ssh_away_from_the_agent(monkeypatch):
    monkeypatch.setattr(net, "KEY", "")
    assert "-i" not in net.ssh_options() and "BatchMode=yes" in net.ssh_options()
    monkeypatch.setattr(net, "KEY", "C:/keys/atena")
    o = net.ssh_options()
    assert o[o.index("-i") + 1] == "C:/keys/atena" and "IdentityAgent=none" in o and "IdentitiesOnly=yes" in o


def test_meteo_year_that_went_on_after_it_was_fetched_gets_only_the_missing_days(tmp_path, monkeypatch):
    """D-135: a 2026 file of 18 December is completed in February 2027, once, and not fetched again whole."""
    import datetime as dt
    import os
    import pandas as pd
    from soca_fm.ingest import arso_meteo as am
    from soca_fm.ingest import chunks
    from soca_fm.ingest.contract import default_options
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path / "_cache")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    monkeypatch.setattr(net, "YIELD_S", 0)
    monkeypatch.setattr(am, "stations", lambda *a, **k: pd.DataFrame([{"id": "1", "type": 3}]))
    monkeypatch.setattr(am, "station_ids_cached", lambda *a, **k: ["1"])
    asked = []

    def fake(sess, lim, dataset, vars_, sid, a, b):
        asked.append((a, b))
        days = pd.date_range(a, b, freq="D", tz="UTC")
        return {}, pd.DataFrame({"series_id": "arso:meteo:daily:1:t", "timestamp": days, "value": float(len(asked))})
    monkeypatch.setattr(am, "fetch", fake)

    def run(day):
        asked.clear()
        opts = default_options(am.SPEC, today=day, start=dt.date(2026, 1, 1), extra={"pause": 0})
        am.run("daily", opts)
        for y in {b.year for _, b in asked}:
            t = dt.datetime.combine(day, dt.time(12)).timestamp()
            os.utime(common.out_path("arso_meteo", f"daily_1_{y}"), (t, t))
        d, t, o = chunks.progress("arso_meteo", am.plan("daily", opts), today=day)
        assert t - d - o == 0
        return list(asked)

    assert run(dt.date(2026, 12, 18)) == [(dt.date(2026, 1, 1), dt.date(2026, 12, 17))]
    assert dt.date(2026, 12, 31) not in [b for _, b in run(dt.date(2027, 1, 15))]          # still open
    assert run(dt.date(2027, 2, 15)) == [(dt.date(2026, 12, 10), dt.date(2026, 12, 31))]
    df = pd.read_parquet(common.out_path("arso_meteo", "daily_1_2026"))
    assert len(df) == 365 and not df["timestamp"].duplicated().any()
    assert set(df.loc[df["timestamp"] < "2026-12-10", "value"]) == {1.0}                   # what we had is kept
    assert run(dt.date(2027, 2, 16)) == []


def test_the_main_stations_are_asked_once_a_day_for_the_days_not_yet_whole(tmp_path, monkeypatch):
    """D-151: the job arso_meteo_main."""
    import contextlib
    import datetime as dt
    import pandas as pd
    from soca_fm.ingest import arso_meteo as am
    from soca_fm.ingest import cli
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path / "_cache")
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "provenance")
    monkeypatch.setattr(net, "YIELD_S", 0)

    def never(*a, **k):
        raise AssertionError("the daily job neither waits for the archive nor asks for the station list")
    monkeypatch.setattr(am, "backfill", never)
    monkeypatch.setattr(am, "stations", never)
    monkeypatch.setattr(am, "MAIN", ("1", "2", "3", "4", "5"))
    clock = ["11:00"]
    monkeypatch.setattr(am, "_within", lambda span, now=None: span is None or span[:5] <= clock[0] < span[6:])

    def frame(sid, first, last, snow_to=None):
        out = [pd.DataFrame({"series_id": f"arso:meteo:daily:{sid}:{v}", "value": 1.0,
                             "timestamp": pd.date_range(first, b, freq="D", tz="UTC")})
               for v, b in (("t2m_klima", last), ("sneg_skupni", snow_to or last))]
        return pd.concat(out, ignore_index=True)

    for sid in "1234":                                                     # 5 has no file yet
        common.save_frame(frame(sid, "2026-12-01", "2026-12-16", "2026-12-17"), "arso_meteo", f"daily_{sid}_2026")
    old = frame("2", "2026-12-01", "2026-12-16")
    old.loc[(old.series_id.str.endswith("sneg_skupni")) & (old.timestamp > "2026-12-03"), "value"] = None
    common.save_frame(old, "arso_meteo", "daily_2_2026")                   # a variable that ended holds nothing back
    asked, broken = [], {"3"}

    def fake(sess, lim, dataset, vars_, sid, a, b):
        asked.append((sid, a, b))
        assert dataset == "daily"
        if sid in broken:
            raise TimeoutError("502")
        if sid == "4":
            return {}, pd.DataFrame()
        df = frame(sid, a, b - dt.timedelta(days=1), b)                    # the temperature of the last day is not there yet
        df["value"] = "7.5"                                                # as text, like WebMet
        return {"params": {}}, df
    monkeypatch.setattr(am, "fetch", fake)

    def run(day):
        asked.clear()
        _, opts = cli.parse_command(am, ["--dataset", "main", "--between", "10:00-20:00", "--pause", "0"])
        opts.today = dt.date.fromisoformat(day)
        am.run("main", opts)
        return list(asked)

    d = dt.date
    clock[0] = "07:00"
    assert run("2026-12-23") == []                                         # the wells are read then
    clock[0] = "11:00"
    assert run("2026-12-23") == [(s, d(2026, 12, 17), d(2026, 12, 22)) for s in "1234"]
    assert run("2026-12-23") == []                                         # also the one that failed: tomorrow
    got = pd.read_parquet(common.out_path("arso_meteo", "daily_1_2026"))
    assert not got.duplicated(["series_id", "timestamp"]).any() and len(got) == 21 + 22
    assert got.groupby("value").size().to_dict() == {1.0: 32, 7.5: 11}     # what we had stays, the half day is made whole
    broken.clear()
    assert [(s, a) for s, a, _ in run("2026-12-24")] == \
        [("1", d(2026, 12, 22)), ("2", d(2026, 12, 22)), ("3", d(2026, 12, 17)), ("4", d(2026, 12, 17))]

    assert run("2027-01-02")[0] == ("1", d(2026, 12, 23), d(2027, 1, 1))   # over the turn of the year: two files
    a, b = (pd.read_parquet(common.out_path("arso_meteo", f"daily_1_{y}")) for y in (2026, 2027))
    assert a["timestamp"].max() == pd.Timestamp("2026-12-31", tz="UTC") and set(b["timestamp"].dt.year) == {2027}
    broken.update("1234")
    with pytest.raises(RuntimeError, match="nothing was written"):
        run("2027-01-03")
    assert [s for s, *_ in asked] == ["1", "2", "3"]                       # three in a row: the rest is not asked
    assert run("2027-01-03") == []                                         # nor again on the same day
    for day in ("2027-01-04", "2027-01-05"):
        with contextlib.suppress(RuntimeError):
            run(day)
    with pytest.raises(RuntimeError, match="since 2027-01-02"):            # a silent ARSO does not pass for a good run
        run("2027-01-05")
    (tmp_path / "raw/arso_meteo/_asked/main.json").unlink()                # nor one that was silent from the first round on
    for day in ("2027-01-10", "2027-01-11", "2027-01-12", "2027-01-13"):
        with contextlib.suppress(RuntimeError):
            run(day)
    with pytest.raises(RuntimeError, match="since 2027-01-10"):
        run("2027-01-13")


@pytest.fixture
def webmet(tmp_path, monkeypatch):
    """ARSO's archive as it answers: stations by period, and data of the first two stations asked for, no more."""
    import datetime as dt
    import pandas as pd
    from soca_fm.ingest import _arso_calm as calm, arso_meteo as am
    for name, folder in (("RAW_DIR", "raw"), ("DATA_DIR", ""), ("CACHE_DIR", "_cache"), ("PROVENANCE_DIR", "provenance")):
        monkeypatch.setattr(common, name, tmp_path / folder)
    monkeypatch.setattr(net, "YIELD_S", 0)

    class W:
        # id: (type, first and last year listed, years with values)
        there = {"11": (1, 1990, 2004, range(1992, 2003)), "12": (1, 1990, 2004, range(1990, 2005)),
                 "13": (1, 2000, 2004, range(2000, 2005)), "21": (2, 1995, 2004, range(1995, 2005)),
                 "14": (1, 1990, 1994, ())}
        lists, asked, down, rests, slow = [], [], set(), [], {}

        def stations(self, sess, a, b, types, timeout=120):
            self.lists.append(a.year)
            return pd.DataFrame([{"id": i, "type": t, "name": i} for i, (t, y0, y1, _) in self.there.items()
                                 if y0 <= b.year and y1 >= a.year])

        def fetch(self, sess, lim, dataset, vars_, ids, a, b):
            self.asked.append((ids, a.year, b.year))
            common.note_request({"url": f"u/{ids}/{a}"})
            lim.took = self.slow.get((ids, b.year - a.year + 1), 1.0)
            if ids in self.down:
                raise TimeoutError("502")
            days = pd.date_range(a, b, freq="MS" if dataset == "monthly" else "D", tz="UTC")
            parts = [pd.DataFrame({"series_id": f"arso:meteo:{dataset}:{i}:t", "value": float(i),
                                   "timestamp": days[days.year.isin(list(self.there[i][3]))]}) for i in ids.split(",")[:2]]
            return {"params": {"p": {"name": "t", "unit": "C"}}}, pd.concat(parts, ignore_index=True)

        def run(self, product):
            from soca_fm.ingest.contract import default_options
            opts = default_options(am.SPEC, today=dt.date(2026, 12, 24), start=dt.date(1990, 1, 1),
                                   end=dt.date(2004, 12, 31), extra={"pause": 0})
            self.asked.clear()
            return am.run(product, opts)

        def years(self, name, where=""):
            return sorted(int(f.name.split(".")[0][-4:]) for f in (tmp_path / "raw/arso_meteo" / where).glob(name + "_*"))
    w = W()
    w.lists, w.asked, w.down, w.root, w.rests, w.slow = [], [], set(), tmp_path, [], {}
    monkeypatch.setattr(am, "stations", w.stations)
    monkeypatch.setattr(am, "fetch", w.fetch)
    monkeypatch.setattr(am, "PAIR_YEARS", 5)          # two stations with a whole block, for the tests of joint answers

    def rested(seconds, why=""):
        w.rests.append(why)
        c = calm.Calm("")
        c._save({**c.load(), "rest": {}, "stopped": None})
    monkeypatch.setattr(calm, "long_sleep", rested)
    return w


def test_meteo_asks_a_station_only_when_it_was_listed_and_small_ones_in_pairs(webmet):
    import json
    import pandas as pd
    webmet.run("daily")
    assert webmet.lists == [2000, 1995, 1990]
    assert webmet.asked == [("11,12", 2000, 2004), ("13", 2000, 2004), ("21", 2000, 2001), ("21", 2002, 2003),
                            ("21", 2004, 2004), ("11,12", 1995, 1999), ("21", 1995, 1996), ("21", 1997, 1998),
                            ("21", 1999, 1999), ("11,12", 1990, 1994), ("14", 1990, 1994)]
    assert webmet.years("daily_11") == list(range(1992, 2003)) and webmet.years("daily_12") == list(range(1990, 2005))
    assert webmet.years("daily_11", "_empty") == [1990, 1991, 2003, 2004]
    assert webmet.years("daily_13", "_empty") == []                       # not listed: neither asked nor marked
    df = pd.read_parquet(common.out_path("arso_meteo", "daily_12_1996"))
    assert set(df["value"]) == {12.0} and len(df) == 366                  # its own values, not those of the other
    recs = [json.loads(x) for f in (webmet.root / "provenance").rglob("retrievals*") for x in f.read_text().splitlines()]
    assert all(r["requests"] and r["kind"] != "derived" for r in recs)
    assert webmet.run("daily") == [] and webmet.asked == [] and len(webmet.lists) == 3   # nothing twice, no list either


def test_meteo_one_missing_in_a_joint_answer_is_asked_alone_before_it_is_marked_empty(webmet):
    webmet.there = {"11": (1, 2000, 2004, ()), "12": (1, 2000, 2004, range(2000, 2005))}
    webmet.run("daily")
    assert webmet.asked == [("11,12", 2000, 2004), ("11", 2000, 2004)]
    assert webmet.years("daily_11", "_empty") == list(range(2000, 2005)) and len(webmet.years("daily_12")) == 5


def test_meteo_a_joint_request_that_fails_is_tried_one_by_one(webmet):
    webmet.there = {"11": (1, 2000, 2004, range(2000, 2005)), "12": (1, 2000, 2004, range(2000, 2005))}
    webmet.down = {"11,12", "11"}
    webmet.run("daily")
    assert webmet.asked == [("11,12", 2000, 2004), ("11", 2000, 2004), ("11", 2000, 2004), ("12", 2000, 2004)]
    assert webmet.rests == ["3 server errors or timeouts within 20 requests"]    # before the last one
    assert webmet.years("daily_11") == [] == webmet.years("daily_11", "_empty") and len(webmet.years("daily_12")) == 5


def test_meteo_monthly_has_all_years_of_two_stations_in_a_request(webmet):
    webmet.run("monthly")
    assert len(webmet.asked) == 3 and max(len(i.split(",")) for i, _, _ in webmet.asked) == 2   # 3 for five, 14 alone
    assert webmet.years("monthly_11") == list(range(1992, 2003)) and webmet.years("monthly_21") == list(range(1995, 2005))
    assert webmet.years("monthly_14", "_empty") == list(range(1990, 1995))


def test_meteo_years_of_a_station_that_is_listed_later_are_asked_then(webmet, monkeypatch):
    """No mark is left for years in which a station was not listed; nothing we have is asked again."""
    from soca_fm.ingest import arso_meteo as am
    import datetime as dt
    webmet.there = {"11": (1, 2000, 2004, range(1995, 2005)), "12": (1, 1995, 2004, range(1995, 2005))}
    webmet.run("daily")
    assert webmet.years("daily_11", "_empty") == webmet.years("daily_11", "_empty_open") == []
    webmet.there["11"] = (1, 1995, 2004, range(1995, 2005))
    assert webmet.run("daily") == [] and webmet.asked == []               # the lists are kept for a while
    monkeypatch.setattr(am, "LIST_AGE", {True: dt.timedelta(-1), False: dt.timedelta(-1)})
    webmet.run("daily")
    assert webmet.asked == [("11", 1995, 1999)] and webmet.years("daily_11") == list(range(1995, 2005))


def test_meteo_two_stations_in_a_daily_request_only_for_two_years(webmet, monkeypatch):
    from soca_fm.ingest import arso_meteo as am
    monkeypatch.setattr(am, "PAIR_YEARS", 2)
    webmet.there = {"11": (1, 2000, 2004, range(2000, 2005)), "12": (1, 2000, 2004, range(2000, 2005))}
    webmet.run("daily")
    assert webmet.asked == [("11", 2000, 2004), ("12", 2000, 2004)]
    a, b = ([[am.Chunk(f"{i}_{y}", None, None, False, (i, y)) for y in (2025, 2026)]] for i in ("11", "12"))
    assert am._pairs("daily", a + b, {"11", "12"}) == [a + b]


def test_meteo_slow_answers_make_the_next_requests_smaller_also_after_a_restart(webmet):
    ids = [str(i) for i in range(11, 16)]
    webmet.there = {i: (1, 2000, 2004, range(2000, 2005)) for i in ids[:4]}
    webmet.slow = {(i, 5): 9.0 for i in ids} | {("11,12", 5): 9.0, ("13,14", 5): 9.0}
    webmet.run("daily")
    assert webmet.asked == [("11,12", 2000, 2004), ("13,14", 2000, 2004)] and not webmet.rests
    webmet.there = {"15": (1, 2000, 2004, range(2000, 2005))}
    (webmet.root / "_cache").joinpath("arso_meteo_listed_1+2+3_2000.json").unlink()
    webmet.run("daily")
    assert webmet.asked == [("15", 2000, 2001), ("15", 2002, 2003), ("15", 2004, 2004)]
    assert webmet.years("daily_15") == list(range(2000, 2005))


def test_meteo_one_slow_pair_ends_the_pairs_of_monthly(webmet):
    webmet.there = {i: (1, 1990, 2004, range(1990, 2005)) for i in ("11", "12", "13", "14")}
    webmet.slow = {("11,12", 15): 9.0}
    webmet.run("monthly")
    assert [i for i, _, _ in webmet.asked] == ["11,12", "13", "14"] and len(webmet.years("monthly_14")) == 15


@pytest.fixture
def archive(tmp_path, monkeypatch):
    """The archive's own brake with a clock; ``answer`` is what ARSO says next."""
    from soca_fm.ingest import _arso_calm as calm
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path)

    class A:
        now, slept, sent, Calm = 1_800_000_000.0, 0.0, 0, calm.Calm

        def ask(self, answer=None, product="daily", took=1.0, kind=""):
            def call():
                self.sent += 1
                if isinstance(answer, Exception):
                    raise answer
            try:
                calm.Calm(product).ask(call, lambda: took, kind)        # each time a new one, as after a restart
            except Exception as e:
                assert e is answer

        def held(self, product="daily"):
            return calm.Calm(product).hold()[0] > 0
    a = A()

    def sleep(seconds, why=""):
        a.now, a.slept = a.now + seconds, a.slept + seconds
        if a.slept > 100 * 3600:
            raise TimeoutError("still waiting")
    monkeypatch.setattr(calm.time, "time", lambda: a.now)
    monkeypatch.setattr(calm, "long_sleep", sleep)
    return a


def _http(code):
    r = requests.Response()
    r.status_code = code
    return requests.HTTPError(str(code), response=r)


def test_meteo_scattered_errors_rest_only_the_product_they_concern(archive):
    from soca_fm.ingest import _arso_calm as calm
    for i in range(19):
        archive.ask(_http(500) if i in (0, 9) else None, "halfhourly")
    assert not archive.held("halfhourly")
    archive.ask(TimeoutError("502"), "halfhourly")                       # the third within 20
    assert archive.held("halfhourly") and not archive.held("daily") and not archive.held("monthly") and not archive.held("main")
    archive.ask(None, "daily")
    assert archive.slept == 0
    archive.ask(_http(500), "halfhourly")                                # waits a day; still so: the next rest at once
    assert archive.slept == calm.REST_H * 3600 and archive.held("halfhourly")


@pytest.mark.parametrize("answer", [_http(401), _http(403), _http(429), _http(302), ValueError("unexpected WebMet payload")])
def test_meteo_a_refusal_stops_the_whole_archive_until_a_person_lets_it_go_on(archive, answer, capsys):
    from soca_fm.ingest import _arso_calm as calm
    from soca_fm.jobs import supervisor
    assert "arso_archive" not in supervisor.arso_route(archive.now)
    archive.ask(answer)
    archive.now += 30 * 86400                                            # it does not pass by itself
    assert all(archive.held(p) for p in ("daily", "monthly", "halfhourly", "main"))
    with pytest.raises(TimeoutError):
        calm.Calm("monthly").ask(lambda: pytest.fail("a request was sent"))
    got = supervisor.arso_route(archive.now)["arso_archive"]
    why = "a page in place of data" if isinstance(answer, ValueError) else str(answer)
    assert why in got["text"] and "resume" in got["text"]
    assert calm.main([]) == 0 and why in capsys.readouterr().out
    assert calm.main(["resume"]) == 0 and not archive.held() and "arso_archive" not in supervisor.arso_route(archive.now)


def test_meteo_two_dropped_connections_in_a_row_are_a_refusal_one_is_an_error(archive):
    drop = requests.ConnectionError("dropped")
    for answer in (drop, None, requests.ConnectTimeout("no way"), requests.ReadTimeout("slow")):
        archive.ask(answer)
    assert archive.held("daily") and not archive.held("monthly")          # three errors: a rest, by product
    archive.ask(drop, "monthly")
    archive.ask(net.TunnelError("atena"), "monthly")                      # not ARSO's: neither counted nor an answer
    assert not archive.held("main")
    archive.ask(drop, "halfhourly")                                       # another product, the same firewall
    assert archive.held("main") and archive.held("monthly")


def test_meteo_a_redirect_is_not_followed_and_a_page_is_no_data(archive):
    import datetime as dt
    from soca_fm.ingest import arso_meteo as am
    for code, text in ((302, b""), (200, b"<html>are you a robot?")):
        r = requests.Response()
        r.status_code, r._content = code, text

        class S:
            def get(self, url, allow_redirects=True, **kw):
                assert allow_redirects is False
                return r
        c = archive.Calm("daily")
        c.resume()
        with pytest.raises((requests.HTTPError, ValueError)):
            c.ask(lambda: am.fetch(S(), am.Pacer(0), "daily", "35", "1", dt.date(2000, 1, 1), dt.date(2000, 12, 31)))
        assert archive.held("monthly")
        c.resume()
        with pytest.raises((requests.HTTPError, ValueError)):
            c.ask(lambda: am.stations(S(), dt.date(2000, 1, 1), dt.date(2000, 12, 31), "3"))
        assert archive.held("monthly")


def test_meteo_the_smallest_requests_that_are_slow_end_in_a_rest(archive):
    for n in range(4):
        assert not archive.held()
        archive.ask(None, took=9.0, kind="daily:2")
    assert archive.held() and not archive.held("monthly")


def test_the_main_stations_are_not_asked_while_the_archive_is_stopped(archive, tmp_path, monkeypatch):
    import datetime as dt
    from soca_fm.ingest import arso_meteo as am
    from soca_fm.ingest.contract import default_options
    monkeypatch.setattr(common, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(am, "fetch", lambda *a: pytest.fail("a request was sent"))
    archive.ask(_http(403))
    assert am.run("main", default_options(am.SPEC, today=dt.date(2026, 12, 24))) == []
    assert not list((tmp_path / "raw").rglob("main.json"))                # no station is noted as asked


def test_meteo_the_short_archives_come_first():
    from soca_fm.ingest import arso_meteo as am
    kinds = [d.args.split()[1] for d in am.SPEC.downloads]
    assert kinds == sorted(kinds, key="halfhourly".__eq__) and kinds.count("halfhourly") == 2
