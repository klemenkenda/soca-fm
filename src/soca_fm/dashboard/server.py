"""SOČA-FM data collection dashboard: `python -m soca_fm.dashboard` (HTTP 80 + HTTPS 443).

HTTPS uses data/dashboard/tls/cert.pem + key.pem; a self-signed pair is created on first
start. Replace both files with a CA-issued certificate and restart to drop the warning.

Standard library only (http.server). Serves static/ and a small JSON API:
  /api/status     inventory snapshot + live status (processes, logs, disk, credentials)
  /api/history    inventory totals over time
  /api/rescan     start an inventory rescan in the background
  /api/jobs       every job the supervisor runs; /api/alerts open problems; /api/jobs/log?job= log tail
  /api/heatmaps   heatmaps of the sensor map; /api/heatmaps/grid?id=&period= one of them (see heatmaps.py)
  /api/catalogue/ data catalogue: sources, metadata, profiles, series (see catalogue.py)
"""
from __future__ import annotations

import argparse
import gzip
import json
import logging
import mimetypes
import ssl
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STATIC = Path(__file__).with_name("static")
log = logging.getLogger("soca_fm.dashboard")


class State:
    inventory = None            # collect.Inventory, created lazily (imports pandas)
    planner = None              # progress.Planner (what is still to download)
    sensors = None              # sensors.SensorIndex (sensor explorer)
    live: dict = {}
    live_at = 0.0
    lock = threading.Lock()


def live_status() -> dict:
    from . import collect
    with State.lock:
        if time.time() - State.live_at > 30:
            State.live = {"processes": collect.processes(), "logs": collect.recent_logs(),
                          "credentials": collect.credentials(), "disk": collect.disk(),
                          "version": collect.git_version(), "pollers": collect.POLLERS}
            State.live_at = time.time()
        return State.live


class Handler(BaseHTTPRequestHandler):
    server_version = "soca-fm-dashboard"

    def log_message(self, fmt, *args):  # quieter access log
        log.debug("%s %s", self.address_string(), fmt % args)

    def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-store", packed: bool = False):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if packed:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        body, packed = json.dumps(obj, default=str).encode("utf-8"), False
        if len(body) > 100_000 and "gzip" in self.headers.get("Accept-Encoding", ""):
            body, packed = gzip.compress(body, 4), True
        self._send(code, body, "application/json; charset=utf-8", packed=packed)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        try:
            if path == "/api/status":
                inv = State.inventory
                self._json({"inventory": inv.snapshot if inv else None,
                            "scanning": bool(inv and inv.scanning), "scan_progress": inv.progress if inv else "",
                            "live": live_status(),
                            "progress": State.planner.refresh_schedules() if State.planner else None, "server_time": time.strftime("%Y-%m-%dT%H:%M:%S")})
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
                    q = dict(urllib.parse.parse_qsl(self.path.partition("?")[2]))
                    self._json(jobs.log_tail(q.get("job", "")))
                else:
                    self._json(jobs.snapshot() if path == "/api/jobs" else jobs.alerts())
            elif path == "/api/progress":
                self._json(State.planner.refresh_schedules() if State.planner else None)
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
                if State.inventory and not State.inventory.scanning:
                    threading.Thread(target=State.inventory.scan, daemon=True).start()
                self._json({"started": True})
            else:
                rel = "index.html" if path in ("/", "") else path.lstrip("/")
                if rel.endswith("/"):
                    rel += "index.html"
                elif (STATIC / rel).is_dir():   # /sensors -> /sensors/ (relative asset paths)
                    self.send_response(301)
                    self.send_header("Location", path + "/")
                    self.end_headers()
                    return
                f = (STATIC / rel).resolve()
                if STATIC.resolve() not in f.parents or not f.is_file():
                    return self._send(404, b"not found", "text/plain")
                ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                if ctype.startswith("text/") or ctype.endswith("javascript"):
                    ctype += "; charset=utf-8"
                self._send(200, f.read_bytes(), ctype)
        except Exception as e:  # never kill the server on one bad request
            log.exception("request failed")
            self._json({"error": str(e)}, 500)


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


def scanner(interval_min: float):
    from .collect import Inventory
    State.inventory = Inventory()
    while True:
        try:
            State.inventory.scan()
        except Exception:
            log.exception("inventory scan failed")
        time.sleep(interval_min * 60)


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
        s = ThreadingHTTPServer((a.host, a.https_port), Handler)
        s.socket = ctx.wrap_socket(s.socket, server_side=True, do_handshake_on_connect=False)
        servers.append(s)
        threading.Thread(target=cert_watcher, args=(ctx, cert, key), daemon=True).start()
        log.info("dashboard on https://%s:%d/", a.host, a.https_port)
    if a.port:
        servers.append(ThreadingHTTPServer((a.host, a.port), Handler))
        log.info("dashboard on http://%s:%d/", a.host, a.port)
    for s in servers[1:]:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    servers[0].serve_forever()
