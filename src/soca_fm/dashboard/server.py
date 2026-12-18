"""SOČA-FM data collection dashboard: `python -m soca_fm.dashboard --port 80`.

Standard library only (http.server). Serves static/ and a small JSON API:
  /api/status     inventory snapshot + live status (processes, logs, disk, credentials)
  /api/history    inventory totals over time
  /api/rescan     start an inventory rescan in the background
"""
from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STATIC = Path(__file__).with_name("static")
log = logging.getLogger("soca_fm.dashboard")


class State:
    inventory = None            # collect.Inventory, created lazily (imports pandas)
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

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, default=str).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        try:
            if path == "/api/status":
                inv = State.inventory
                self._json({"inventory": inv.snapshot if inv else None,
                            "scanning": bool(inv and inv.scanning), "scan_progress": inv.progress if inv else "",
                            "live": live_status(), "server_time": time.strftime("%Y-%m-%dT%H:%M:%S")})
            elif path == "/api/history":
                from . import collect
                self._json(collect.history())
            elif path == "/api/rescan":
                if State.inventory and not State.inventory.scanning:
                    threading.Thread(target=State.inventory.scan, daemon=True).start()
                self._json({"started": True})
            else:
                rel = "index.html" if path in ("/", "") else path.lstrip("/")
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


def scanner(interval_min: float):
    from .collect import Inventory
    State.inventory = Inventory()
    while True:
        try:
            State.inventory.scan()
        except Exception:
            log.exception("inventory scan failed")
        time.sleep(interval_min * 60)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=80)
    p.add_argument("--scan-minutes", type=float, default=15, help="inventory rescan interval")
    p.add_argument("--no-scan", action="store_true", help="serve only (no inventory scanning)")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    if not a.no_scan:
        threading.Thread(target=scanner, args=(a.scan_minutes,), daemon=True).start()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    log.info("dashboard on http://%s:%d/", a.host, a.port)
    srv.serve_forever()
