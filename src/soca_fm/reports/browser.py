"""A page of the site as PDF, printed when all of it is there.

``--print-to-pdf`` alone prints when it thinks fit: on 22 December it printed a dashboard whose widgets were still
loading. So the browser is led over its debugging port (the DevTools protocol), on this machine only: the page is
printed when every widget is drawn, none of them says that it is loading, and no request has been open for a second.
A request to the API that was refused, or a widget that failed, is a report that is not made.
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

from soca_fm.jobs import common as C

BROWSERS = (
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
)
WAIT_S = 60.0
QUIET_S = 1.0
WIDTH, HEIGHT = (
    716,
    12_000,
)  # as wide as the paper between its margins, so that charts fill it; higher than any dashboard: all is in view
# what the page says of itself: widgets drawn, still loading, failed
STATE = """(() => {
  const all = [...document.querySelectorAll('section[data-type]')];
  const says = (el) => /(Loading|Nalagam) \\u2026/.test(el.innerText);
  return JSON.stringify({
    drawn: all.filter((el) => el.innerText.trim() !== '').length,
    loading: all.filter(says).length,
    failed: all.filter((el) => el.querySelector('[role=alert]')).length,
  });
})()"""


class Failed(Exception):
    """The report could not be made; nothing is sent."""


def find() -> str:
    for path in (C.setting("SOCA_FM_BROWSER"), *BROWSERS):
        if path and Path(path).is_file():
            return path
    for name in ("msedge", "google-chrome", "chromium"):
        if found := shutil.which(name):
            return found
    raise Failed("no Edge or Chrome on this machine; set SOCA_FM_BROWSER")


class Tab:
    """One tab over its web socket: calls, and what the network does meanwhile."""

    def __init__(self, socket: Any) -> None:
        self.socket, self.last, self.n = socket, time.monotonic(), 0
        self.open: set[str] = set()
        self.refused: list[str] = []

    def _event(self, m: dict[str, Any]) -> None:
        method, p = m.get("method", ""), m.get("params", {})
        if method == "Network.requestWillBeSent":
            self.open.add(p["requestId"])
        elif method in ("Network.loadingFinished", "Network.loadingFailed"):
            self.open.discard(p["requestId"])
        elif method == "Network.responseReceived":
            answer = p["response"]
            if answer["status"] >= 400 and "/api/" in answer["url"]:
                self.refused.append(f"{answer['status']} {answer['url'].split('/api/', 1)[1]}")
        else:
            return
        self.last = time.monotonic()

    def call(self, method: str, **params: Any) -> dict[str, Any]:
        self.n += 1
        number = self.n
        self.socket.send(json.dumps({"id": number, "method": method, "params": params}))
        while True:
            m = json.loads(self.socket.recv(timeout=WAIT_S))
            if m.get("id") == number:
                if "error" in m:
                    raise Failed(f"{method}: {m['error'].get('message')}")
                return dict(m["result"])
            self._event(m)

    def state(self) -> dict[str, int]:
        value = self.call("Runtime.evaluate", expression=STATE, returnByValue=True)["result"].get("value")
        return dict(json.loads(value)) if value else {"drawn": 0, "loading": 0, "failed": 0}


def _address(folder: Path, process: subprocess.Popen[bytes], until: float) -> str:
    """The web socket of the first tab. The browser writes the port it took into its profile."""
    note = folder / "DevToolsActivePort"
    while time.monotonic() < until:
        try:
            port = int(note.read_text(encoding="ascii").split()[0])
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as r:
                for t in json.load(r):
                    if t["type"] == "page":
                        return str(t["webSocketDebuggerUrl"])
        except (OSError, ValueError, IndexError):
            pass
        if process.poll() is not None and not note.exists():
            raise Failed(f"the browser ended at once, exit code {process.returncode}")
        time.sleep(0.2)
    raise Failed("the browser did not start")


def printed(url: str, lang: str, widgets: int, wait_s: float = WAIT_S) -> bytes:
    """The page at ``url`` once its ``widgets`` widgets are drawn."""
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect

    until = time.monotonic() + wait_s
    with tempfile.TemporaryDirectory(prefix="soca_report_", ignore_cleanup_errors=True) as name:
        folder = Path(name)
        command = [find(), "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder}", f"--lang={lang}",
                   f"--accept-lang={lang}", "--remote-debugging-port=0", "about:blank"]  # fmt: skip
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with connect(_address(folder, process, until), max_size=None, proxy=None) as socket:
                tab = Tab(socket)
                for domain in ("Network", "Page", "Runtime"):
                    tab.call(f"{domain}.enable")
                tab.call(
                    "Emulation.setDeviceMetricsOverride", width=WIDTH, height=HEIGHT, deviceScaleFactor=2, mobile=False
                )
                tab.call("Page.navigate", url=url)
                while True:
                    s = tab.state()
                    if tab.refused or s["failed"]:
                        raise Failed(f"{s['failed']} widgets failed; refused: {', '.join(tab.refused) or 'nothing'}")
                    quiet = not tab.open and time.monotonic() - tab.last > QUIET_S
                    if quiet and s["drawn"] == widgets and not s["loading"]:
                        break
                    if time.monotonic() > until:
                        raise Failed(
                            f"after {wait_s:.0f} s {s['drawn']} of {widgets} widgets were drawn, {s['loading']} still loading"
                        )
                    time.sleep(0.2)
                pdf = tab.call(
                    "Page.printToPDF",
                    printBackground=True,
                    displayHeaderFooter=True,
                    paperWidth=8.27,
                    paperHeight=11.69,
                )
                tab.socket.send(json.dumps({"id": 0, "method": "Browser.close"}))
        except (WebSocketException, OSError, TimeoutError) as e:
            raise Failed(f"the browser stopped answering: {type(e).__name__}") from e
        finally:
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(10)
    return base64.b64decode(pdf["data"])
