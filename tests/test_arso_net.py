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
