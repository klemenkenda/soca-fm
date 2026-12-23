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


def test_a_picture_says_what_it_is(site, tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "scene.webp").write_bytes(b"RIFF")
    monkeypatch.setattr(server.Handler, "dist", tmp_path)
    status, headers, body = ask(site[0], "GET", "/assets/scene.webp")
    assert (status, dict(headers)["Content-Type"], body) == (200, "image/webp", b"RIFF")


def test_a_question_of_an_assistant_is_passed_on_and_nothing_else_there(site, caplog):
    port, _ = site
    headers = {
        "Authorization": "Bearer soca_SECRET",
        "Content-Type": "application/json",
        "X-Forwarded-For": "203.0.113.9",
    }
    with caplog.at_level("DEBUG"):
        status, _, body = ask(port, "POST", "/mcp", body=b'{"a": 1}', headers=headers)
        assert status == 200 and json.loads(body) == {"path": "/mcp", "body": '{"a": 1}'}
        got = {k.lower(): v for k, v in Upstream.seen[0]["headers"].items()}
        assert got["authorization"] == "Bearer soca_SECRET" and got["x-forwarded-for"] == "127.0.0.1"
        for method in ("GET", "PUT", "PATCH", "DELETE"):
            status, answered, _ = ask(port, method, "/mcp", headers=headers)
            assert status == 405 and dict(answered)["Allow"] == "POST"
        for path in ("/mcp/", "/mcp/x", "/mcpx"):
            assert ask(port, "POST", path, body=b"{}", headers=headers)[0] == 404
    assert len(Upstream.seen) == 1 and "SECRET" not in caplog.text
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.putrequest("POST", "/mcp")
    conn.putheader("Content-Length", str(server.Handler.MCP_BODY_MAX + 1))
    conn.endheaders()
    assert conn.getresponse().status == 413 and len(Upstream.seen) == 1
    conn.close()


def test_the_certificate_is_renewed_and_nothing_else_is_known_there(site, tmp_path, monkeypatch):
    """Let's Encrypt asks for its challenge over plain HTTP; an assistant's program that looks for a login gets a 404
    and not the page of the application."""
    from soca_fm.dashboard import acme_cert

    monkeypatch.setattr(acme_cert, "CHALLENGES", tmp_path)
    monkeypatch.setattr(server.State, "https_port", 443)
    monkeypatch.setattr(server, "is_loopback", lambda address: False)  # as a visitor from outside
    (tmp_path / "a-b_1").write_bytes(b"a-b_1.key")
    status, headers, body = ask(site[0], "GET", "/.well-known/acme-challenge/a-b_1")
    assert (status, dict(headers)["Content-Type"], body) == (200, "text/plain", b"a-b_1.key")
    for missing in ("other", "", "..%2fx"):
        assert ask(site[0], "GET", f"/.well-known/acme-challenge/{missing}")[0] == 404
    monkeypatch.setattr(server.State, "https_port", 0)
    (tmp_path / "index.html").write_text("the page")
    monkeypatch.setattr(server.Handler, "dist", tmp_path)
    assert ask(site[0], "GET", "/map")[2] == b"the page"
    for path in (
        "oauth-protected-resource",
        "oauth-protected-resource/mcp",
        "oauth-authorization-server",
        "openid-configuration",
    ):
        status, headers, _ = ask(site[0], "GET", f"/.well-known/{path}")
        assert status == 404 and dict(headers)["Content-Type"].startswith("application/json")
