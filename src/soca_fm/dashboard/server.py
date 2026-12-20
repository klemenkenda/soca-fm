"""SOČA-FM data collection dashboard: `python -m soca_fm.dashboard` (HTTP 80 + HTTPS 443).

HTTPS uses data/dashboard/tls/cert.pem + key.pem; a self-signed pair is created on first
start. Replace both files with a CA-issued certificate and restart to drop the warning.

Standard library only (http.server). Serves static/ and a small JSON API:
  /api/status     inventory snapshot + live status (processes, logs, disk, credentials)
  /api/history    inventory totals over time
  /api/rescan     (POST) start an inventory rescan in the background
  /api/jobs       every job the supervisor runs; /api/alerts open problems; /api/jobs/log?job= log tail
  /api/heatmaps   heatmaps of the sensor map; /api/heatmaps/grid?id=&period= one of them (see heatmaps.py)
  /api/catalogue/ data catalogue: sources, metadata, profiles, series (see catalogue.py)

What tells about the machine (running processes, log lines, which credentials are set, jobs, the text
of alerts) and /api/rescan can be kept for operators: set SOCA_FM_OPS_TOKEN (sent as header X-Ops-Token,
or once to /ops-login?token=, which leaves a cookie) and/or SOCA_FM_OPS_NETWORKS (e.g. "192.0.2.0/24,
2001:db8::/32"). With neither set, everybody gets everything, as before.

While HTTPS is on, HTTP only redirects to it, except for certificate challenges and requests from the
machine itself (the supervisor asks http://127.0.0.1, for which no certificate is valid).
"""
from __future__ import annotations

import argparse
import gzip
import hmac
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

STATIC = Path(__file__).with_name("static")
log = logging.getLogger("soca_fm.dashboard")


class State:
    inventory = None            # collect.Inventory, created lazily (imports pandas)
    planner = None              # progress.Planner (what is still to download)
    sensors = None              # sensors.SensorIndex (sensor explorer)
    https_port = 0              # set while HTTPS is served: HTTP then redirects to it
    app_port = 0                # set while the web application is served on a port of its own
    hsts = False                # the certificate is from a CA: browsers may insist on HTTPS
    live: dict = {}
    live_at = 0.0
    lock = threading.Lock()


def _live_now() -> None:
    from . import collect
    State.live = {"processes": collect.processes(), "logs": collect.recent_logs(),
                  "credentials": collect.credentials(), "disk": collect.disk(),
                  "version": collect.git_version(), "pollers": collect.POLLERS}
    State.live_at = time.time()


def live_status() -> dict:
    """The machine's state, at most 30 s old; an older one is returned at once and renewed behind
    the request (listing processes takes a second on Windows, and nobody should wait in a queue for it)."""
    if State.live and time.time() - State.live_at <= 30:
        return State.live
    if not State.live:
        with State.lock:
            if not State.live:
                _live_now()
        return State.live
    if State.lock.acquire(blocking=False):
        def work():
            try:
                _live_now()
            except Exception:
                log.exception("live status not renewed")
            finally:
                State.lock.release()
        threading.Thread(target=work, daemon=True, name="live-status").start()
    return State.live


def ops_allowed(ip: str, given: str, token: str, networks: str) -> bool:
    """May this request see operators' data? Yes if nothing is configured (as before), if it comes
    from one of the networks, or if it carries the token."""
    if not token and not networks.strip():
        return True
    if token and given and hmac.compare_digest(given.encode(), token.encode()):
        return True
    try:
        addr = ipaddress.ip_address(ip.split("%")[0])
        if getattr(addr, "ipv4_mapped", None):
            addr = addr.ipv4_mapped
    except ValueError:
        return False
    for n in networks.replace(";", ",").split(","):
        try:
            if n.strip() and addr in ipaddress.ip_network(n.strip(), strict=False):
                return True
        except (ValueError, TypeError):      # a wrong entry, or IPv4 asked of an IPv6 network
            continue
    return False


def is_loopback(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    return (getattr(addr, "ipv4_mapped", None) or addr).is_loopback


def public_progress(snap: dict | None) -> dict | None:
    """The download plan for everybody: how far each download is, nothing from logs, processes or
    error texts. A list of what may be shown, so that a field added later stays inside."""
    if not snap:
        return snap

    def limit(x):
        return {k: x.get(k) for k in ("kind", "reason", "at", "resume_at")}

    items = []
    for i in snap.get("items", []):
        it = {k: i[k] for k in ("command", "source", "profile", "lane", "done", "total", "open", "rate_per_h",
                                "eta_hours", "state", "schedule") if k in i}
        it["pid"] = bool(i.get("pid"))             # runs or not
        if i.get("limit"):
            it["limit"] = limit(i["limit"])
        if i.get("wait"):
            it["wait"] = {k: i["wait"].get(k) for k in ("state", "until")}
        items.append(it)
    return {**{k: snap.get(k) for k in ("generated", "done", "total", "seconds")}, "restricted": True, "items": items,
            "limits": {s: limit(x) for s, x in (snap.get("limits") or {}).items()}}


def public_alerts(a: dict) -> dict:
    levels = [p.get("level") for p in a["open"]]
    return {"restricted": True, "count": len(levels),
            "worst": "critical" if "critical" in levels else levels[0] if levels else None}


PACKED = ("text/", "application/json", "application/javascript", "image/svg", "application/geo+json")
_packed: dict = {}        # static file -> (mtime_ns, size, gzip bytes)


def _static_body(f: Path, st, ctype: str, accepts_gzip: bool) -> tuple[bytes, bool]:
    if not accepts_gzip or st.st_size < 1000 or not ctype.startswith(PACKED):
        return f.read_bytes(), False
    hit = _packed.get(str(f))
    if hit is None or hit[:2] != (st.st_mtime_ns, st.st_size):
        hit = _packed[str(f)] = (st.st_mtime_ns, st.st_size, gzip.compress(f.read_bytes(), 6))
    return hit[2], True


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
    protocol_version = "HTTP/1.1"     # connections are kept: a page's 20 requests are not 20 TLS handshakes
    timeout = 30                      # ... but an idle one does not hold its thread for ever
    cookie = None

    def ops(self) -> bool:
        from ..jobs.common import setting
        token, nets = setting("SOCA_FM_OPS_TOKEN"), setting("SOCA_FM_OPS_NETWORKS")
        if not token and not nets:
            return True
        q = dict(urllib.parse.parse_qsl(self.path.partition("?")[2]))
        jar = dict(p.strip().partition("=")[::2] for p in self.headers.get("Cookie", "").split(";") if "=" in p)
        given = self.headers.get("X-Ops-Token") or q.get("token") or jar.get("ops") or ""
        ok = ops_allowed(self.client_address[0], given, token, nets)
        if ok and q.get("token") and token and hmac.compare_digest(q["token"].encode(), token.encode()):
            self.cookie = f"ops={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000" + (
                "; Secure" if self._tls() else "")
        return ok

    def _tls(self) -> bool:
        return isinstance(self.connection, ssl.SSLSocket)

    forwarded = False                 # this answer is the API's: its own headers stand

    def end_headers(self):              # on every answer, whichever branch wrote it
        if not self.forwarded:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "same-origin")
        if self.close_connection:       # tell the visitor, who would else reuse it and fail
            self.send_header("Connection", "close")
        if State.hsts and self._tls():
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        super().end_headers()

    def _to_https(self, path: str) -> bool:
        """Answer a plain HTTP request with a redirect; False if it is to be served as it is."""
        if (not State.https_port or self._tls() or path.startswith("/.well-known/acme-challenge/")
                or is_loopback(self.client_address[0])):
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
        if self.cookie:
            self.send_header("Set-Cookie", self.cookie)
            self.cookie = None
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, fmt, *args):  # quieter access log
        log.debug("%s %s", self.address_string(), fmt % args)

    def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-store", packed: bool = False,
              etag: str = ""):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if packed:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        if etag:
            self.send_header("ETag", etag)
        if self.cookie:
            self.send_header("Set-Cookie", self.cookie)
            self.cookie = None
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        body, packed = json.dumps(obj, default=str).encode("utf-8"), False
        if len(body) > 1000 and "gzip" in self.headers.get("Accept-Encoding", ""):
            body, packed = gzip.compress(body, 4), True
        self._send(code, body, "application/json; charset=utf-8", packed=packed)

    def _refused(self):
        self._json({"error": "for operators: send the token, or ask from the operators' network"}, 403)

    # ------------------------------------------------------------------ /api/v1: the API of the digital twin
    API_PREFIX = "/api/v1"
    API_BODY_MAX = 1 << 20            # bytes of a request body passed on; the API takes small JSON only
    HOP = frozenset({"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
                     "transfer-encoding", "upgrade", "content-length", "host"})

    def _is_api(self, path: str) -> bool:
        return path == self.API_PREFIX or path.startswith(self.API_PREFIX + "/")

    def _forward(self):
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
        if not 0 <= length <= self.API_BODY_MAX:
            self.close_connection = True
            return self._json({"error": "request body too large"}, 413)
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() not in self.HOP and not k.lower().startswith(("x-forwarded-", "forwarded"))}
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
            for k, v in answer.getheaders():      # a list: several Set-Cookie lines stay several
                if k.lower() not in self.HOP and k.lower() not in ("server", "date"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        finally:
            self.forwarded = False

    def _to_app(self):
        """``/to-app/<path>``: on to ``<path>`` of the web application on its own port.

        A login ends at this site's address, wherever it began: the provider knows one address to
        return to. The application names this path as the place to come back to."""
        host = re.sub(r":\d+$", "", self.headers.get("Host", ""))
        if not State.app_port or not re.fullmatch(r"[A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\]", host):
            return self._send(404, b"not found", "text/plain")
        rest = self.path[len("/to-app"):]
        if not rest.startswith("/") or rest.startswith("//") or "\\" in rest:
            rest = "/"
        self._moved(302, f"https://{host}:{State.app_port}{rest}")

    def _api_only(self):
        """PUT, PATCH, DELETE: only the API has such endpoints."""
        path = self.path.split("?", 1)[0]
        if self._is_api(path):
            if not self._to_https(path):
                self._forward()
            return
        self.close_connection = True
        self._json({"error": "unknown endpoint"}, 404)

    do_PUT = do_PATCH = do_DELETE = _api_only

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if self._is_api(path):
            if not self._to_https(path):
                self._forward()
            return
        self.close_connection = True          # a body, if any, is not read: the connection cannot be kept
        if self._to_https(path):
            return
        if path != "/api/rescan":
            return self._json({"error": "unknown endpoint"}, 404)
        if not self.ops():
            return self._refused()
        if State.inventory and not State.inventory.scanning:
            threading.Thread(target=State.inventory.scan, daemon=True).start()
        self._json({"started": True})

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        try:
            if self._to_https(path):
                return
            if self._is_api(path):
                return self._forward()
            if path == "/to-app" or path.startswith("/to-app/"):
                return self._to_app()
            if path == "/ops-login":          # /ops-login?token=...: leaves the cookie, then shows the jobs
                if not self.ops():
                    return self._refused()
                self._moved(302, "/jobs/")
            elif path == "/api/status":
                inv = State.inventory
                live, ops = live_status(), self.ops()
                plan = State.planner.refresh_schedules() if State.planner else None
                if not ops:      # the public part only: nothing about processes, logs, credentials
                    live = {"processes": [], "logs": [], "credentials": [], "restricted": True,
                            **{k: live.get(k) for k in ("disk", "version", "pollers")}}
                    live["disk"] = {k: v for k, v in (live["disk"] or {}).items() if k != "path"}
                self._json({"inventory": inv.snapshot if inv else None,
                            "scanning": bool(inv and inv.scanning), "scan_progress": inv.progress if inv else "",
                            "live": live,
                            "progress": plan if ops else public_progress(plan), "server_time": time.strftime("%Y-%m-%dT%H:%M:%S")})
            elif path.startswith("/tiles/"):   # /tiles/<map>/<z>/<x>/<y>.jpg — GURS background, cached
                from . import tiles
                parts = path[len("/tiles/"):].split("/")
                try:
                    name, z, x, y = parts[0], int(parts[1]), int(parts[2]), int(parts[3].split(".")[0])
                except (IndexError, ValueError):
                    self._send(404, b"", "text/plain"); return
                body = tiles.tile(name, z, x, y)
                if body is None:
                    self._send(404, b"", "text/plain")
                else:
                    self._send(200, body, "image/jpeg", "public, max-age=2592000")
            elif path.startswith("/api/sensors/"):
                from urllib.parse import parse_qs, urlparse
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                if State.sensors is None:
                    from .sensors import SensorIndex
                    State.sensors = SensorIndex(State.inventory)
                State.sensors.inventory = State.inventory
                what = path[len("/api/sensors/"):]
                if what == "sites":
                    self._json(State.sensors.site_list())
                elif what == "site":
                    r = State.sensors.site(q.get("id", ""))
                    self._json(r) if r else self._json({"error": "unknown site"}, 404)
                elif what == "warnings":  # sites above a warning or alarm threshold now
                    self._json(State.sensors.warnings())
                elif what == "outline":   # border + rounded bands for the fading veil
                    from ..ingest.geo import outline_bands
                    State.outline = State.outline if getattr(State, "outline", None) else outline_bands()
                    self._json(State.outline)
                elif what == "series":
                    r = State.sensors.readings(q.get("id", ""), q.get("start"), q.get("end"),
                                               min(5000, int(q.get("max", 2000))))
                    self._json(r) if r else self._json({"error": "unknown series"}, 404)
                else:
                    self._json({"error": "unknown endpoint"}, 404)
            elif path == "/api/heatmaps":
                from . import heatmaps
                self._json(heatmaps.listing())
            elif path == "/api/heatmaps/grid":
                from . import heatmaps
                q = dict(urllib.parse.parse_qsl(self.path.partition("?")[2]))
                r = heatmaps.grid(q.get("id", ""), q.get("period"))
                self._json(r) if r else self._json({"error": "unknown heatmap or period"}, 404)
            elif path.startswith("/api/catalogue/"):
                from urllib.parse import parse_qs, urlparse
                from . import catalogue
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                snap = State.inventory.snapshot if State.inventory else None
                what = path[len("/api/catalogue/"):]
                if what == "sources":
                    self._json(catalogue.sources(snap))
                elif what == "browse":
                    self._json(catalogue.browse(q.get("q", ""), {k: q.get(k) for k in catalogue.DIMS},
                                                max(0, int(q.get("offset", 0))), min(200, max(1, int(q.get("limit", 25))))))
                elif what == "coverage":
                    name = q.get("name", "")
                    if not catalogue.source(name, snap):
                        return self._json({"error": "unknown source"}, 404)
                    self._json(catalogue.coverage(name))
                elif what == "source":
                    r = catalogue.source(q.get("name", ""), snap)
                    self._json(r) if r else self._json({"error": "unknown source"}, 404)
                elif what == "series":
                    name = q.get("source", "")
                    if not catalogue.source(name, snap):
                        return self._json({"error": "unknown source"}, 404)
                    if q.get("format") == "csv":
                        body = catalogue.series_csv(name, q.get("q", ""), q.get("variable", ""))
                        self.send_response(200)
                        self.send_header("Content-Type", "text/csv; charset=utf-8")
                        self.send_header("Content-Disposition", f'attachment; filename="{name}_series.csv"')
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    self._json(catalogue.series(name, q.get("q", ""), q.get("variable", ""), q.get("sort", "series_id"),
                                                q.get("desc") == "1", max(0, int(q.get("offset", 0))),
                                                min(500, max(1, int(q.get("limit", 50))))))
                else:
                    self._json({"error": "unknown endpoint"}, 404)
            elif path in ("/api/jobs", "/api/alerts", "/api/jobs/log"):
                from . import jobs
                if path == "/api/jobs/log":
                    if not self.ops():
                        return self._refused()
                    q = dict(urllib.parse.parse_qsl(self.path.partition("?")[2]))
                    self._json(jobs.log_tail(q.get("job", "")))
                elif path == "/api/alerts":
                    self._json(jobs.alerts() if self.ops() else public_alerts(jobs.alerts()))
                elif self.ops():
                    self._json(jobs.snapshot())
                else:                         # atena watches the supervisor through age_s
                    s = jobs.snapshot()
                    self._json({"restricted": True, "age_s": s["age_s"], "now": s["now"]})
            elif path == "/api/progress":
                plan = State.planner.refresh_schedules() if State.planner else None
                self._json(plan if self.ops() else public_progress(plan))
            elif path == "/api/history":
                from . import collect
                self._json(collect.history())
            elif path.startswith("/.well-known/acme-challenge/"):
                from .acme_cert import CHALLENGES
                token = path.rsplit("/", 1)[-1]
                f = CHALLENGES / token
                if not token.replace("-", "").replace("_", "").isalnum() or not f.is_file():
                    return self._send(404, b"not found", "text/plain")
                self._send(200, f.read_bytes(), "text/plain")
            elif path == "/api/rescan":
                self._json({"error": "use POST"}, 405)
            else:
                rel = "index.html" if path in ("/", "") else path.lstrip("/")
                if rel.endswith("/"):
                    rel += "index.html"
                elif (STATIC / rel).is_dir():   # /sensors -> /sensors/ (relative asset paths)
                    return self._moved(301, path + "/")
                f = (STATIC / rel).resolve()
                if STATIC.resolve() not in f.parents or not f.is_file():
                    return self._send(404, b"not found", "text/plain")
                ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                if ctype.startswith("text/") or ctype.endswith("javascript"):
                    ctype += "; charset=utf-8"
                st = f.stat()
                etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
                # libraries of a fixed version never change; our own files are asked about every time,
                # and answered with "not modified" unless they are
                cache = "public, max-age=31536000, immutable" if rel.startswith("vendor/") else "no-cache"
                if self.headers.get("If-None-Match") == etag:
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", cache)
                    self.end_headers()
                    return
                body, packed = _static_body(f, st, ctype, "gzip" in self.headers.get("Accept-Encoding", ""))
                self._send(200, body, ctype, cache, packed=packed, etag=etag)
        except (BrokenPipeError, ConnectionError, TimeoutError):   # the visitor left
            self.close_connection = True
        except Exception:  # never kill the server on one bad request
            ref = uuid.uuid4().hex[:8]
            log.exception("request failed (ref %s): %s", ref, self.path.split("?", 1)[0])
            try:                 # what went wrong is in the log, not in the answer
                self._json({"error": "internal error", "ref": ref}, 500)
            except OSError:
                self.close_connection = True


def store_keeper(interval_min: float = 10):
    """Keep the sensor explorer's series store fresh: one low-priority build process at a time."""
    import subprocess
    import sys
    from ..ingest.common import DATA_DIR
    from . import series_store
    proc = None
    while True:
        try:
            if (proc is None or proc.poll() is not None) and not series_store.building():
                store = series_store.Store()
                todo = [s for s in series_store.sources() if series_store.needs_build(s, store)]
                if todo:
                    logf = open(DATA_DIR / "logs" / "series_store.log", "a", encoding="utf-8")
                    proc = subprocess.Popen(
                        [sys.executable, "-X", "utf8", "-m", "soca_fm.dashboard.series_store", "--sources", ",".join(todo)],
                        stdout=logf, stderr=subprocess.STDOUT, cwd=str(DATA_DIR.parent),
                        creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
                    logf.close()
                    log.info("series store: building %s (pid %d)", ",".join(todo), proc.pid)
        except Exception:
            log.exception("series store keeper failed")
        time.sleep(interval_min * 60)


def profile_keeper(interval_min: float = 10):
    """Keep the catalogue's exploratory profiles in step with the series store builds."""
    import subprocess
    import sys
    from ..ingest.common import DATA_DIR
    from . import profile, series_store
    proc = None
    time.sleep(60)   # let the store keeper start first
    while True:
        try:
            if (proc is None or proc.poll() is not None) and not profile.building() and not series_store.building():
                store = series_store.Store()
                todo = [s for s in series_store.sources() if profile.needs_build(s, store)]
                if todo:
                    logf = open(DATA_DIR / "logs" / "profile.log", "a", encoding="utf-8")
                    proc = subprocess.Popen(
                        [sys.executable, "-X", "utf8", "-m", "soca_fm.dashboard.profile", "--sources", ",".join(todo)],
                        stdout=logf, stderr=subprocess.STDOUT, cwd=str(DATA_DIR.parent),
                        creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
                    logf.close()
                    log.info("profiles: building %s (pid %d)", ",".join(todo), proc.pid)
        except Exception:
            log.exception("profile keeper failed")
        time.sleep(interval_min * 60)


def planner(interval_min: float = 2):
    from . import collect
    from .progress import Planner
    State.planner = Planner()
    while True:
        try:
            snap = State.planner.run(collect.processes())
            log.debug("download plan: %d/%d chunks done in %d commands (%.0f s)", snap["done"], snap["total"],
                     len(snap["items"]), snap["seconds"])
        except Exception:
            log.exception("download plan failed")
        time.sleep(interval_min * 60)


def warmer(interval_s: float = 120):
    """Keep the sensor index and the warnings ready, so that no visitor waits for them."""
    for _ in range(300):                 # the first inventory scan tells where the readings are
        if State.inventory is not None and State.inventory.snapshot:
            break
        time.sleep(1)
    from .sensors import SensorIndex
    if State.sensors is None:
        State.sensors = SensorIndex(State.inventory)
    while True:
        try:
            State.sensors.inventory = State.inventory
            State.sensors.refresh()
            State.sensors.warnings()
        except Exception:
            log.exception("sensor index not warmed")
        time.sleep(interval_s)


def scanner(interval_min: float):
    from .collect import Inventory
    State.inventory = Inventory()
    while True:
        try:
            State.inventory.scan()
        except Exception:
            log.exception("inventory scan failed")
        time.sleep(interval_min * 60)


APP_DIST = Path(__file__).resolve().parents[3] / "web" / "dist"
APP_POLICY = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
              "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


class AppHandler(Handler):
    """The web application (plan 15) on a port of its own, until an edge serves it (plan 18).

    It answers three things and nothing else of the old site: ``/api/v1`` is passed on to the API,
    a file of ``web/dist`` is sent as it is, and any other address gets ``index.html``, because the
    application reads the address itself."""
    dist = APP_DIST

    def end_headers(self):
        if not self.forwarded:
            self.send_header("Content-Security-Policy", APP_POLICY)
        super().end_headers()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        try:
            if self._is_api(path):
                return self._forward()
            self._app_file(path)
        except (BrokenPipeError, ConnectionError, TimeoutError):   # the visitor left
            self.close_connection = True

    def do_POST(self):
        if self._is_api(self.path.split("?", 1)[0]):
            return self._forward()
        self.close_connection = True          # a body, if any, is not read
        self._json({"error": "unknown endpoint"}, 404)

    do_PUT = do_PATCH = do_DELETE = do_POST

    def _app_file(self, path: str):
        root = self.dist.resolve()
        rel = urllib.parse.unquote(path).lstrip("/")
        f = (root / rel).resolve()
        if not rel or root not in f.parents or not f.is_file():
            if "." in rel.rsplit("/", 1)[-1]:              # a file was meant, and there is none
                return self._send(404, b"not found", "text/plain")
            f = root / "index.html"
            if not f.is_file():
                return self._send(503, b"the web application is not built: npm ci && npm run build in web/",
                                  "text/plain")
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
    p.add_argument("--app-port", type=int, default=0,
                   help="HTTPS port of the web application (plan 15); 0 = off. Needs --https-port")
    p.add_argument("--cert", default=None, help="PEM certificate (default data/dashboard/tls/cert.pem)")
    p.add_argument("--key", default=None, help="PEM private key (default data/dashboard/tls/key.pem)")
    p.add_argument("--scan-minutes", type=float, default=15, help="inventory rescan interval")
    p.add_argument("--no-scan", action="store_true", help="serve only (no inventory scanning)")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    if not a.no_scan:
        threading.Thread(target=scanner, args=(a.scan_minutes,), daemon=True).start()
        threading.Thread(target=planner, daemon=True).start()
        threading.Thread(target=store_keeper, daemon=True).start()
        threading.Thread(target=profile_keeper, daemon=True).start()
        threading.Thread(target=warmer, daemon=True, name="warmer").start()
        from . import catalogue, tiles
        threading.Thread(target=catalogue.browse, daemon=True).start()   # first build takes ~10 s: do it before a visitor
        threading.Thread(target=tiles.prefetch, daemon=True).start()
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
        log.info("dashboard on https://%s:%d/", a.host, a.https_port)
        if a.app_port:                # the same certificate: a renewal reaches both
            s = Server((a.host, a.app_port), AppHandler)
            s.socket = ctx.wrap_socket(s.socket, server_side=True, do_handshake_on_connect=False)
            servers.append(s)
            State.app_port = a.app_port
            log.info("web application on https://%s:%d/", a.host, a.app_port)
    if a.port:
        servers.append(Server((a.host, a.port), Handler))
        log.info("dashboard on http://%s:%d/", a.host, a.port)
    for s in servers[1:]:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    servers[0].serve_forever()
