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
