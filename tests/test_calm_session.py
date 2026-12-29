"""The session for web pages whose owner promises nothing (``ingest/http.py``), against a server of our own."""

import ast
import http.server
import threading
import time
from pathlib import Path

import pytest

from soca_fm.ingest import common, http as net, lpt_parking, styria_hydro

INGEST = Path(net.__file__).parent
CALM = ("borzen celje_cuts eles eles_slovenija goriva_si lpt_parking nib_buoy plants_live police_accidents power_cuts "
        "radioaktivnost sos112 styria_hydro zzzs_rizddz").split()  # fmt: skip


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr(net, "CALM_PAUSE_S", 0.2)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            server.asked.append(self.command)
            status = server.answers.pop(0) if server.answers else 200
            if status == "closed":  # the connection ends without an answer
                self.close_connection = True
                return
            if status == "slow":
                time.sleep(1)
                status = 200
            self.send_response(status)
            self.send_header("Retry-After", "60")  # not waited for
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        do_POST = do_GET

        def log_message(self, *a):
            pass

    with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.asked, server.answers = [], []
        server.url = f"http://127.0.0.1:{server.server_port}/"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


def test_a_429_is_not_repeated_and_ends_the_run_for_that_host(site):
    site.answers = [429]
    s = net.calm_session()
    assert s.get(site.url, timeout=5).status_code == 429 and len(site.asked) == 1
    for ask in (s.get, s.post):  # the next chunk of the run
        with pytest.raises(net.Refused, match="429"):
            ask(site.url + "more", timeout=5)
    assert len(site.asked) == 1
    assert net.calm_session().get(site.url, timeout=5).status_code == 200  # the next run asks again


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_a_fault_is_repeated_once_after_a_pause(site, status, monkeypatch):
    pauses = []
    monkeypatch.setattr("urllib3.util.retry.time.sleep", pauses.append)
    site.answers = [status]
    assert net.calm_session().get(site.url, timeout=5).status_code == 200
    assert len(site.asked) == 2 and pauses == [0.2]
    site.asked.clear()
    site.answers = [status] * 5
    assert net.calm_session().post(site.url, timeout=5).status_code == status and len(site.asked) == 2


def test_other_refusals_are_not_repeated(site):
    site.answers = [403]
    assert net.calm_session().get(site.url, timeout=5).status_code == 403 and len(site.asked) == 1


def test_the_car_parks_ask_twice_at_most_and_again_in_the_next_round(site, monkeypatch):
    monkeypatch.setattr(lpt_parking, "URL", site.url)
    p = lpt_parking.Parks()
    for status, requests in ((502, 2), (429, 1), (429, 1)):  # a round after a refusal asks once more
        site.asked.clear()
        site.answers = [status] * 9
        with pytest.raises(OSError, match=str(status)):
            p.fetch("parks")
        assert len(site.asked) == requests


def test_the_wells_of_styria_ask_again_only_after_a_broken_connection_or_a_fault(site, monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)  # where a refusal is noted
    monkeypatch.setattr(styria_hydro, "API", site.url)
    p = styria_hydro.Wells()
    for first in ("closed", 503):
        site.asked.clear()
        site.answers = [first]
        assert p.fetch("level") == b"ok" and len(site.asked) == 2
    site.asked.clear()
    site.answers = ["closed"] * 5
    with pytest.raises(net.FetchError, match="RemoteDisconnected"):
        p.fetch("level")
    assert len(site.asked) == 2 and not p.rests()  # no refusal: the next round is in three hours
    for status in (302, 403, 429):
        (p.root / "notes.json").unlink(missing_ok=True)
        site.asked.clear()
        site.answers = [status] * 5
        with pytest.raises(RuntimeError, match=f"HTTP {status}"):
            p.fetch("level")
        assert len(site.asked) == 1 and p.rests()


def test_a_timeout_is_repeated_unless_only_a_broken_connection_is(site):
    site.answers = ["slow"]
    with pytest.raises(net.FetchError, match="ReadTimeoutError|TimeoutError"):
        net.fetch(net.calm_session(only_dropped=True), site.url, attempts=1, timeout=0.3)
    assert len(site.asked) == 1


def test_requests_are_still_recorded(site):
    s = net.calm_session()
    assert s.headers["User-Agent"] == net.USER_AGENT and len(s.hooks["response"]) == len(net.RESPONSE_HOOKS) > 0
    assert common  # it brings the hook


@pytest.mark.parametrize("name", CALM)
def test_these_connectors_use_it(name):
    names = {n.id for n in ast.walk(ast.parse((INGEST / f"{name}.py").read_text("utf-8"))) if isinstance(n, ast.Name)}
    assert "calm_session" in names and "get_session" not in names
