"""The old web site passes ``/api/v1`` on to the API on the same machine (until Caddy does, plan 18)."""

import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from soca_fm.dashboard import server


class Upstream(BaseHTTPRequestHandler):
    """Plays the API: answers with what it was asked, two cookies and a header of its own."""

    seen: list[dict] = []

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else ""
        Upstream.seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
        out = json.dumps({"path": self.path, "body": body}).encode()
        self.send_response(303 if "redirect" in self.path else 200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Set-Cookie", "__Host-sid=abc; Path=/; Secure; HttpOnly")
        self.send_header("Set-Cookie", "__Host-login=; Max-Age=0; Path=/; Secure")
        self.send_header("Referrer-Policy", "no-referrer")
        if "redirect" in self.path:
            self.send_header("Location", "/somewhere")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _answer

    def log_message(self, *args):
        pass


def _serve(handler):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


@pytest.fixture
def site(monkeypatch):
    Upstream.seen = []
    upstream, front = _serve(Upstream), server.Server(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=front.serve_forever, daemon=True).start()
    monkeypatch.setenv("SOCA_FM_API_UPSTREAM", f"127.0.0.1:{upstream.server_address[1]}")
    monkeypatch.setattr(server.State, "https_port", 0)
    try:
        yield front.server_address[1], upstream
    finally:
        front.shutdown()
        upstream.shutdown()
        front.server_close()
        upstream.server_close()


def ask(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request(method, path, body=body, headers=headers or {})
    r = conn.getresponse()
    out = r.status, r.getheaders(), r.read()
    conn.close()
    return out


def test_the_site_passes_api_requests_on_and_the_answer_back(site):
    port, _ = site
    status, headers, body = ask(
        port,
        "POST",
        "/api/v1/auth/tokens?x=1",
        body=b'{"label": "a"}',
        headers={
            "Content-Type": "application/json",
            "X-Requested-With": "soca",
            "Cookie": "__Host-sid=abc",
            "X-Forwarded-For": "203.0.113.9",
            "Host": "twin.example",
        },
    )
    assert status == 200 and json.loads(body) == {"path": "/api/v1/auth/tokens?x=1", "body": '{"label": "a"}'}
    assert [v for k, v in headers if k == "Set-Cookie"] == [
        "__Host-sid=abc; Path=/; Secure; HttpOnly",
        "__Host-login=; Max-Age=0; Path=/; Secure",
    ]
    # the API's own headers stand; the site adds none of its own to them
    assert [v for k, v in headers if k == "Referrer-Policy"] == ["no-referrer"]
    got = {k.lower(): v for k, v in Upstream.seen[0]["headers"].items()}
    assert got["x-forwarded-for"] == "127.0.0.1"  # the true address, not what the visitor claimed
    assert got["x-forwarded-proto"] == "http" and got["host"] == "twin.example"
    assert got["x-requested-with"] == "soca" and got["cookie"] == "__Host-sid=abc"

    status, headers, _ = ask(port, "GET", "/api/v1/redirect")
    assert status == 303 and dict(headers)["Location"] == "/somewhere"
    for method in ("PUT", "PATCH", "DELETE"):
        assert ask(port, method, "/api/v1/auth/grants", body=b"{}")[0] == 200
    assert [s["method"] for s in Upstream.seen] == ["POST", "GET", "PUT", "PATCH", "DELETE"]


def test_what_is_not_the_api_stays_with_the_site(site):
    port, _ = site
    assert ask(port, "POST", "/api/v2/x")[0] == 404 and ask(port, "DELETE", "/api/status")[0] == 404
    assert ask(port, "GET", "/api/v10/x")[0] != 200 and Upstream.seen == []
    # a body over the limit is refused by its announced length, before a byte of it is read
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.putrequest("POST", "/api/v1/auth/tokens")
    conn.putheader("Content-Length", str((1 << 20) + 1))
    conn.endheaders()
    assert conn.getresponse().status == 413 and Upstream.seen == []
    conn.close()


def test_without_the_api_the_site_says_so(site, monkeypatch):
    port, upstream = site
    monkeypatch.setenv("SOCA_FM_API_UPSTREAM", "127.0.0.1:9")  # nothing listens there
    status, _, body = ask(port, "GET", "/api/v1/health")
    assert status == 502 and b"does not answer" in body
    monkeypatch.setenv("SOCA_FM_API_UPSTREAM", "")  # switched off: as before this change
    assert ask(port, "GET", "/api/v1/health")[0] == 404


# ---------------------------------------------------------------- the web application on its own port
def _ask(port, method, path, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request(method, path, headers=headers or {})
    r = conn.getresponse()
    body = r.read()
    conn.close()
    return r, body


@pytest.fixture
def app(monkeypatch, tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>SOCA-DT</title>", encoding="utf-8")
    (dist / "assets" / "index-abc.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("not for visitors", encoding="utf-8")
    monkeypatch.setattr(server.AppHandler, "dist", dist)
    Upstream.seen = []
    upstream, front = _serve(Upstream), server.Server(("127.0.0.1", 0), server.AppHandler)
    threading.Thread(target=front.serve_forever, daemon=True).start()
    monkeypatch.setenv("SOCA_FM_API_UPSTREAM", f"127.0.0.1:{upstream.server_address[1]}")
    try:
        yield front.server_address[1], dist
    finally:
        front.shutdown()
        upstream.shutdown()
        front.server_close()
        upstream.server_close()


def test_the_application_gets_its_files_and_its_page_for_every_other_address(app):
    port, _ = app
    for path in ("/", "/catalogue", "/entities/12?tab=series"):
        r, body = _ask(port, "GET", path)
        assert r.status == 200 and b"SOCA-DT" in body, path
        assert r.getheader("Cache-Control") == "no-cache"
        assert "frame-ancestors 'none'" in r.getheader("Content-Security-Policy")
    r, body = _ask(port, "GET", "/assets/index-abc.js")
    assert r.status == 200 and body == b"console.log(1)"
    assert "immutable" in r.getheader("Cache-Control")
    r, _ = _ask(port, "GET", "/assets/index-abc.js", headers={"If-None-Match": r.getheader("ETag")})
    assert r.status == 304


def test_the_application_port_serves_nothing_else(app):
    port, _ = app
    assert _ask(port, "GET", "/assets/gone.js")[0].status == 404  # a file was meant: not the page
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
        r, body = _ask(port, "GET", path)
        assert b"not for visitors" not in body, path
    # nothing of the old site: its own endpoints are the application's page here, not data
    r, body = _ask(port, "GET", "/api/status")
    assert r.status == 200 and b"SOCA-DT" in body
    assert _ask(port, "POST", "/api/rescan")[0].status == 404
    # the API is passed on, with its own headers
    r, body = _ask(port, "GET", "/api/v1/latest?quantity=discharge")
    assert r.status == 200 and json.loads(body)["path"] == "/api/v1/latest?quantity=discharge"
    assert r.getheader("Content-Security-Policy") is None


def test_an_application_that_is_not_built_says_so(app):
    port, dist = app
    (dist / "index.html").unlink()
    r, body = _ask(port, "GET", "/")
    assert r.status == 503 and b"not built" in body


def test_a_login_comes_back_to_the_application_through_the_old_site(site, monkeypatch):
    port, _ = site
    assert _ask(port, "GET", "/to-app/catalogue")[0].status == 404  # no application port: no such path
    monkeypatch.setattr(server.State, "app_port", 8443)
    r, _ = _ask(port, "GET", "/to-app/ops?x=1", headers={"Host": "twin.example"})
    assert r.status == 302 and r.getheader("Location") == "https://twin.example:8443/ops?x=1"
    assert _ask(port, "GET", "/to-app", headers={"Host": "twin.example"})[0].getheader("Location") == (
        "https://twin.example:8443/"
    )
    r, _ = _ask(port, "GET", "/to-app//evil.example", headers={"Host": "twin.example"})
    assert r.getheader("Location") == "https://twin.example:8443/"
    assert _ask(port, "GET", "/to-app/x", headers={"Host": "evil.example/@x"})[0].status == 404
