"""The web site of SOCA-DT: `python -m soca_fm.dashboard` (HTTP 80 + HTTPS 443).

It serves the web application (plan 15) and nothing of its own making:

  /api/v1/...   passed on to the API on this machine (plan 08), until an edge does it (plan 18)
  /tiles/...    the background map of GURS, fetched once and kept (tiles.py)
  /api/jobs     how old the supervisor's record is: the backup machine asks this to know that we live
  /api/alerts   how many problems are open and the worst level: the supervisor asks this of itself
  a file of web/dist, and for every other address the application's page

HTTPS uses data/dashboard/tls/cert.pem + key.pem; a self-signed pair is created on first start, and
a certificate from a CA is renewed here (acme_cert.py). While HTTPS is on, HTTP only redirects to it,
except for certificate challenges and requests from the machine itself (the supervisor asks
http://127.0.0.1, for which no certificate is valid).

The old pages (sensor map, heatmaps, catalogue, jobs) and what fed them were removed on 2026-12-20
(D-050); the application under web/ replaces them.
"""

from __future__ import annotations

import argparse
import gzip
import ipaddress
import json
import logging
import mimetypes
import re
import ssl
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import admins_only

log = logging.getLogger("soca_fm.dashboard")


class State:
    https_port = 0  # set while HTTPS is served: HTTP then redirects to it
    hsts = False  # the certificate is from a CA: browsers may insist on HTTPS


def is_loopback(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    return (getattr(addr, "ipv4_mapped", None) or addr).is_loopback


def public_alerts(a: dict) -> dict:
    levels = [p.get("level") for p in a["open"]]
    return {
        "restricted": True,
        "count": len(levels),
        "worst": "critical" if "critical" in levels else levels[0] if levels else None,
    }


# Python 3.12 does not know it, and with nosniff a picture has to say what it is
mimetypes.add_type("image/webp", ".webp")
PACKED = ("text/", "application/json", "application/javascript", "image/svg", "application/geo+json")
_packed: dict = {}  # static file -> (mtime_ns, size, gzip bytes)


def _static_body(f: Path, st, ctype: str, accepts_gzip: bool) -> tuple[bytes, bool]:
    if not accepts_gzip or st.st_size < 1000 or not ctype.startswith(PACKED):
        return f.read_bytes(), False
    hit = _packed.get(str(f))
    if hit is None or hit[:2] != (st.st_mtime_ns, st.st_size):
        hit = _packed[str(f)] = (st.st_mtime_ns, st.st_size, gzip.compress(f.read_bytes(), 6))
    return hit[2], True


APP_DIST = Path(__file__).resolve().parents[3] / "web" / "dist"
# the map page's background tiles come from Esri and OpenStreetMap; nothing else is loaded from elsewhere
TILE_HOSTS = "https://server.arcgisonline.com https://tile.openstreetmap.org"
APP_POLICY = (
    f"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: {TILE_HOSTS}; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


class Server(ThreadingHTTPServer):
    """A visitor (mostly a scanner) that drops the connection or fails the TLS handshake is not an
    error of ours: one debug line, no traceback in the log."""

    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys

        e = sys.exc_info()[1]
        if isinstance(e, (ConnectionError, TimeoutError, ssl.SSLError, OSError)):
            log.debug("connection from %s ended: %s", client_address[0], type(e).__name__)
        else:
            log.error("request from %s failed", client_address[0], exc_info=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "soca-fm-dashboard"
    protocol_version = "HTTP/1.1"  # connections are kept: a page's 20 requests are not 20 TLS handshakes
    timeout = 30  # ... but an idle one does not hold its thread for ever
    dist = APP_DIST  # the built web application (plan 15)

    def _tls(self) -> bool:
        return isinstance(self.connection, ssl.SSLSocket)

    forwarded = False  # this answer is the API's: its own headers stand

    def end_headers(self):  # on every answer, whichever branch wrote it
        if not self.forwarded:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", APP_POLICY)
            self.send_header("Referrer-Policy", "same-origin")
        if self.close_connection:  # tell the visitor, who would else reuse it and fail
            self.send_header("Connection", "close")
        if State.hsts and self._tls():
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        super().end_headers()

    def _to_https(self, path: str) -> bool:
        """Answer a plain HTTP request with a redirect; False if it is to be served as it is."""
        if (
            not State.https_port
            or self._tls()
            or path.startswith("/.well-known/acme-challenge/")
            or is_loopback(self.client_address[0])
        ):
            return False
        host = re.sub(r":\d+$", "", self.headers.get("Host", ""))
        if not re.fullmatch(r"[A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\]", host):
            self._send(400, b"bad host", "text/plain")
            return True
        port = "" if State.https_port == 443 else f":{State.https_port}"
        self._moved(308 if self.command == "POST" else 301, f"https://{host}{port}{self.path}")
        return True

    def _moved(self, code: int, where: str):
        self.send_response(code)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, fmt, *args):  # quieter access log
        log.debug("%s %s", self.address_string(), fmt % args)

    def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-store", packed: bool = False, etag: str = ""):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if packed:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        if etag:
            self.send_header("ETag", etag)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        body, packed = json.dumps(obj, default=str).encode("utf-8"), False
        if len(body) > 1000 and "gzip" in self.headers.get("Accept-Encoding", ""):
            body, packed = gzip.compress(body, 4), True
        self._send(code, body, "application/json; charset=utf-8", packed=packed)

    # ------------------------------------------------------------------ /api/v1: the API of the digital twin
    API_PREFIX = "/api/v1"
    API_BODY_MAX = 1 << 20  # bytes of a request body passed on; the API takes small JSON only
    MCP_PATH = "/mcp"  # the API for assistants (D-185): POST only, a question is small
    MCP_BODY_MAX = 256 * 1024
    HOP = frozenset(
        {
            "connection",
            "keep-alive",
            "proxy-authenticate",
            "proxy-authorization",
            "te",
            "trailer",
            "transfer-encoding",
            "upgrade",
            "content-length",
            "host",
        }
    )

    def _is_api(self, path: str) -> bool:
        return path == self.API_PREFIX or path.startswith(self.API_PREFIX + "/")

    def _mcp(self, path: str):
        """``/mcp``: a POST is passed on, everything else is refused here. The token is in a header,
        and no header is ever written to a log."""
        if self._to_https(path):
            return
        if self.command == "POST":
            return self._forward(self.MCP_BODY_MAX)
        self.close_connection = True  # a body, if any, is not read
        self.send_response(405)
        self.send_header("Allow", "POST")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _forward(self, body_max: int = API_BODY_MAX):
        """Pass the request to the API on this machine (plan 08) and its answer back, unchanged.

        Stands in for the edge (Caddy, plan 18) while this process holds ports 80 and 443. The API
        listens on the loopback address only and believes ``X-Forwarded-For`` from there, so the
        visitor's own header of that name is dropped and the true address is written instead.
        Off (404) unless ``SOCA_FM_API_UPSTREAM`` names the API, e.g. ``127.0.0.1:8001``."""
        import http.client

        from ..jobs.common import setting

        upstream = setting("SOCA_FM_API_UPSTREAM")
        if not upstream:
            return self._json({"error": "unknown endpoint"}, 404)
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            self.close_connection = True
            return self._json({"error": "send the body with its length"}, 411)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= body_max:
            self.close_connection = True
            return self._json({"error": "request body too large"}, 413)
        body = self.rfile.read(length) if length else None
        headers = {
            k: v
            for k, v in self.headers.items()
            if k.lower() not in self.HOP and not k.lower().startswith(("x-forwarded-", "forwarded"))
        }
        headers["X-Forwarded-For"] = self.client_address[0]
        headers["X-Forwarded-Proto"] = "https" if self._tls() else "http"
        if self.headers.get("Host"):
            headers["Host"] = self.headers["Host"]
        host, _, port = upstream.rpartition(":")
        conn = http.client.HTTPConnection(host or "127.0.0.1", int(port), timeout=65)
        try:
            conn.request(self.command, self.path, body=body, headers=headers)
            answer = conn.getresponse()
            data = answer.read()
        except (OSError, http.client.HTTPException, ValueError) as e:
            log.warning("the API at %s does not answer: %s", upstream, type(e).__name__)
            return self._json({"error": "the API does not answer"}, 502)
        finally:
            conn.close()
        self.forwarded = True
        try:
            self.send_response(answer.status)
            for k, v in answer.getheaders():  # a list: several Set-Cookie lines stay several
                if k.lower() not in self.HOP and k.lower() not in ("server", "date"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        finally:
            self.forwarded = False

    def _api_only(self):
        """POST, PUT, PATCH, DELETE: only the API has such endpoints."""
        path = self.path.split("?", 1)[0]
        if path == self.MCP_PATH:
            return self._mcp(path)
        if self._is_api(path):
            if not self._to_https(path):
                self._forward()
            return
        self.close_connection = True  # a body, if any, is not read: the connection cannot be kept
        if not self._to_https(path):
            self._json({"error": "unknown endpoint"}, 404)

    do_POST = do_PUT = do_PATCH = do_DELETE = _api_only

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        try:
            if path == self.MCP_PATH:
                return self._mcp(path)
            if self._to_https(path):
                return
            if self._is_api(path):
                return self._forward()
            if path == "/api/jobs":  # atena watches the supervisor through age_s
                from ..jobs import report

                s = report.snapshot()
                self._json({"restricted": True, "age_s": s["age_s"], "now": s["now"]})
            elif path == "/api/alerts":  # the supervisor asks this of its own site
                from ..jobs import report

                self._json(public_alerts(admins_only.without(report.alerts())))
            elif path.startswith("/tiles/"):  # /tiles/<map>/<z>/<x>/<y>.jpg: GURS background, cached
                from . import tiles

                parts = path[len("/tiles/") :].split("/")
                try:
                    name, z, x, y = parts[0], int(parts[1]), int(parts[2]), int(parts[3].split(".")[0])
                except (IndexError, ValueError):
                    return self._send(404, b"", "text/plain")
                body = tiles.tile(name, z, x, y)
                if body is None:
                    self._send(404, b"", "text/plain")
                else:
                    self._send(200, body, "image/jpeg", "public, max-age=2592000")
            elif path.startswith("/.well-known/acme-challenge/"):
                from .acme_cert import CHALLENGES

                token = path.rsplit("/", 1)[-1]
                f = CHALLENGES / token
                if not token.replace("-", "").replace("_", "").isalnum() or not f.is_file():
                    return self._send(404, b"not found", "text/plain")
                self._send(200, f.read_bytes(), "text/plain")
            elif path.startswith("/.well-known/"):  # a client that looks for a login there must not get a page
                self._json({"error": "not found"}, 404)
            elif path.startswith("/api/"):  # no page of the application lives there: an old or wrong address
                self._json({"error": "unknown endpoint"}, 404)
            else:
                self._app_file(path)
        except (BrokenPipeError, ConnectionError, TimeoutError):  # the visitor left
            self.close_connection = True
        except Exception:  # never kill the server on one bad request
            ref = uuid.uuid4().hex[:8]
            log.exception("request failed (ref %s): %s", ref, self.path.split("?", 1)[0])
            try:  # what went wrong is in the log, not in the answer
                self._json({"error": "internal error", "ref": ref}, 500)
            except OSError:
                self.close_connection = True

    def _app_file(self, path: str):
        """A file of the built application; for an address that is no file, its page: the
        application reads the address itself."""
        root = self.dist.resolve()
        rel = urllib.parse.unquote(path).lstrip("/")
        f = (root / rel).resolve()
        if not rel or root not in f.parents or not f.is_file():
            if "." in rel.rsplit("/", 1)[-1]:  # a file was meant, and there is none
                return self._send(404, b"not found", "text/plain")
            f = root / "index.html"
            if not f.is_file():
                return self._send(
                    503, b"the web application is not built: npm ci && npm run build in web/", "text/plain"
                )
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        st = f.stat()
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        # the build names a file under assets/ after its content: such a file never changes
        cache = "public, max-age=31536000, immutable" if f.parent.name == "assets" else "no-cache"
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", cache)
            self.end_headers()
            return
        body, packed = _static_body(f, st, ctype, "gzip" in self.headers.get("Accept-Encoding", ""))
        self._send(200, body, ctype, cache, packed=packed, etag=etag)


def cert_watcher(ctx: ssl.SSLContext, cert: Path, key: Path):
    """Reload the certificate when the files change; renew Let's Encrypt certs < 30 days."""
    from . import acme_cert

    mtime, last_renew_try = cert.stat().st_mtime, 0.0
    while True:
        time.sleep(600)
        try:
            if acme_cert.is_acme_cert() and time.time() - last_renew_try > 86400:
                left = acme_cert.days_left(cert)
                if left is not None and left < 30:
                    last_renew_try = time.time()
                    log.info("certificate expires in %.0f days, renewing", left)
                    acme_cert.issue(json.loads((cert.parent / "issuer.json").read_text())["domain"])
            if cert.stat().st_mtime != mtime:
                ctx.load_cert_chain(cert, key)
                mtime = cert.stat().st_mtime
                log.info("reloaded certificate %s", cert)
        except Exception:
            log.exception("certificate check failed")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=80, help="HTTP port (0 = off)")
    p.add_argument("--https-port", type=int, default=443, help="HTTPS port (0 = off)")
    p.add_argument("--cert", default=None, help="PEM certificate (default data/dashboard/tls/cert.pem)")
    p.add_argument("--key", default=None, help="PEM private key (default data/dashboard/tls/key.pem)")
    a = p.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S"
    )
    servers = []
    if a.https_port:
        from ..ingest.common import DATA_DIR
        from .tls import default_hostnames, ensure_self_signed

        cert = Path(a.cert) if a.cert else DATA_DIR / "dashboard" / "tls" / "cert.pem"
        key = Path(a.key) if a.key else DATA_DIR / "dashboard" / "tls" / "key.pem"
        if ensure_self_signed(cert, key, default_hostnames()):
            log.info("created self-signed certificate %s", cert)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
        s = Server((a.host, a.https_port), Handler)
        s.socket = ctx.wrap_socket(s.socket, server_side=True, do_handshake_on_connect=False)
        servers.append(s)
        from .acme_cert import is_acme_cert

        State.https_port, State.hsts = a.https_port, not a.cert and is_acme_cert()
        threading.Thread(target=cert_watcher, args=(ctx, cert, key), daemon=True).start()
        log.info("web site on https://%s:%d/", a.host, a.https_port)
    if a.port:
        servers.append(Server((a.host, a.port), Handler))
        log.info("web site on http://%s:%d/", a.host, a.port)
    for s in servers[1:]:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    servers[0].serve_forever()
