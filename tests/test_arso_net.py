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
        time.sleep(0.5)
        seen["queued"] = collect._waiting()[os.getpid()]
    t.join(5)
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
    monkeypatch.setattr(am, "stations", lambda *a, **k: pd.DataFrame([{"id": "1"}, {"id": "2"}]))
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
    assert asked == [("1", 2015, 2019), ("2", 2015, 2019), ("1", 2010, 2014), ("2", 2010, 2014),
                     ("1", 2008, 2009), ("2", 2008, 2009)]   # one request per block
    files = sorted(f.name.split(".")[0] for f in (tmp_path / "raw/arso_meteo").glob("daily_1_*"))
    assert files == [f"daily_1_{y}" for y in range(2008, 2020) if y != 2012]
    assert (tmp_path / "raw/arso_meteo/_empty/daily_1_2012").exists()
    recs = [json.loads(x) for f in (tmp_path / "provenance").rglob("*.jsonl") for x in f.read_text().splitlines()]
    assert len(recs) == 24 and all(len(r["requests"]) == 1 for r in recs)
    assert am.run(product, opts) == []
    assert len(asked) == 6                                   # nothing is asked twice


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
    monkeypatch.setattr(am, "stations", lambda *a, **k: pd.DataFrame([{"id": "1"}]))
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
    monkeypatch.setattr(am, "stations", lambda *a, **k: pd.DataFrame([{"id": "1"}]))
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
