"""One gate for every request to ARSO (\\*.arso.gov.si), shared by all jobs on this machine.

Why: on 2026-12-18 ARSO's server 193.2.208.24 stopped answering sentinel, while other IJS
machines still reach it. The ARSO modules therefore use ``arso_session()``, which

* sends one request at a time, MIN_GAP_S or more after the previous response, counted over
  all processes (state and lock in ``<DATA_DIR>/_cache/arso_net.*``);
* stops backfills (``wait=True``) after DAILY_MAX requests per UTC day; the small polled
  feeds still run, but count;
* tries ARSO directly first. Only when the connection itself fails does the request go
  through atena: a SOCKS tunnel over ssh that this process opens and closes. Nothing is
  installed on atena, TLS stays end to end, and parsing and storage stay here. The host is
  then routed through atena for ROUTE_H hours before the direct way is tried again;
* never retries an HTTP error through atena: 403 or 429 pauses ALL ARSO traffic for REFUSED_H
  hours (or Retry-After, if longer), and STRIKES dropped connections in a row through atena
  pause it for DROPPED_H hours, so that atena is not blocked as well.

Only one ARSO job works at a time and the others queue. ``backfill()`` is held for a
whole backfill, so backfills run one after another; ``turn()`` is held for one unit of work
(a station-year, a station, a feed snapshot), so the small feeds get in between the units of
a backfill that takes weeks. Long sleeps give the turn back (``long_sleep``).

While paused, ``wait=True`` sessions sleep and the others raise ArsoPaused.
Settings: SOCA_FM_ATENA_HOST (user@host of the second machine; empty or unset = no fallback), SOCA_FM_SSH.

  python -m soca_fm.ingest._arso_net     two test requests and the current state
"""

from __future__ import annotations

import atexit
import contextlib
import datetime as dt
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

import requests

from . import common

HOST = common.config.get_settings().peer_host
SSH = common.config.get_settings().ssh_program
KEY = common.config.get_settings().peer_key


def ssh_options() -> list[str]:
    """Options of every ssh to atena. With ``SOCA_FM_ATENA_KEY`` only that key: a key with a passphrase,
    when the agent cannot give it, makes Windows' ssh wait at a prompt nobody sees, BatchMode or not
    (21 Dec: 33 logins cut off at atena, five weather polls lost)."""
    opts = ["-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20"]
    if KEY:
        opts += ["-i", KEY, "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none"]
    return opts


MIN_GAP_S = 20
DAILY_MAX = 1500
ROUTE_H = 12
REFUSED_H = 24
DROPPED_H = 6
STRIKES = 2
TUNNEL_IDLE_S = 120
TUNNEL_LIFE_S = 7200
log = logging.getLogger("soca_fm.ingest.arso_net")


class ArsoPaused(requests.ConnectionError):
    """No request was sent: ARSO traffic is paused."""


TUNNEL_RETRY_S = (5, 20)  # the waits before the second and the third try of a tunnel


class TunnelError(requests.ConnectionError):
    """atena could not be reached; says nothing about ARSO."""


# --------------------------------------------------------------------------- #
# state shared between processes
# --------------------------------------------------------------------------- #
@contextlib.contextmanager
def _locked(name: str = "arso_net", waiting: str = ""):
    """Exclusive lock over all processes; the OS releases it if the holder dies.
    ``waiting``: logged once if the lock is taken."""
    common.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    reported, job = False, waiting.split(":", 1)[0]
    with open(common.CACHE_DIR / f"{name}.lock", "a+b") as fh:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if waiting:
                    log.info(waiting)
                    common.report_waiting("queued", waiting.split(": ", 1)[-1])
                    waiting, reported = "", True
                time.sleep(1)
        if reported:
            log.info("%s: its turn now, working", job)
            common.report_working()
        try:
            yield
        finally:
            if os.name == "nt":
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


_held = threading.local()  # .turn = (context manager, job) while this thread has the turn
YIELD_S = 3  # others poll every second: gives them the next turn


def _take_turn(job: str) -> None:
    cm = _locked("arso_turn", f"{job}: queued, another ARSO job is working")
    cm.__enter__()
    _held.turn = (cm, job)


def _give_turn() -> None:
    cm, _ = _held.turn
    _held.turn = None
    cm.__exit__(None, None, None)


@contextlib.contextmanager
def turn(job: str, yield_after: bool = False):
    """Hold the single ARSO turn for one unit of work. ``yield_after``: backfills, which
    would otherwise take the next turn before anyone waiting gets it."""
    _take_turn(job)
    try:
        yield
    finally:
        _give_turn()
        if yield_after:
            time.sleep(YIELD_S)


def backfill(job: str):
    """Hold for a whole backfill: the next one starts when this one ends."""
    return _locked("arso_backfill", f"{job}: queued behind another ARSO backfill")


def long_sleep(seconds: float, why: str = "ARSO does not answer") -> None:
    """Sleep without keeping the turn (outage and limit pauses); shown as waiting."""
    held = getattr(_held, "turn", None)
    if held:
        _give_turn()
    common.report_waiting("waiting", why, seconds)
    try:
        time.sleep(seconds)
    finally:
        common.report_working()
        if held:
            _take_turn(held[1])


def _today() -> str:
    return dt.datetime.now(dt.timezone.utc).date().isoformat()


def load_state() -> dict:
    st = {"last": 0.0, "day": _today(), "count": 0, "via": {}, "strikes": 0, "paused_until": 0.0, "reason": ""}
    with contextlib.suppress(FileNotFoundError):
        st.update(json.loads((common.CACHE_DIR / "arso_net.json").read_text(encoding="utf-8")))
    if st["day"] != _today():
        st.update(day=_today(), count=0)
    return st


def _save_state(st: dict) -> None:
    p = common.CACHE_DIR / "arso_net.json"
    tmp = p.with_name(p.name + ".part")
    tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
    tmp.replace(p)


def _pause(st: dict, hours: float, reason: str) -> None:
    st.update(paused_until=time.time() + hours * 3600, reason=reason, strikes=0)
    log.error("all ARSO requests paused for %.1f h: %s", hours, reason)


def _hold(st: dict, budget: bool) -> tuple[float, str]:
    """(seconds to wait, why); 0 = a request may be sent."""
    now = time.time()
    if st["paused_until"] > now:
        return st["paused_until"] - now, st["reason"]
    if budget and st["count"] >= DAILY_MAX:
        return 86400 - now % 86400 + 1, f"daily limit of {DAILY_MAX} requests reached"
    return 0.0, ""


# --------------------------------------------------------------------------- #
# tunnel
# --------------------------------------------------------------------------- #
class Tunnel:
    """``ssh -D`` to atena, opened on demand, closed when idle. The remote command is a
    ``sleep``, so a tunnel orphaned by a killed process ends by itself. (Not ``cat`` on a
    stdin pipe: Windows' ssh blocks on reading it and forwards nothing.)"""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.port = 0
        self.born = 0.0
        self.timer: threading.Timer | None = None
        self.lock = threading.RLock()

    def open(self) -> dict:
        with self.lock:
            if self.timer:
                self.timer.cancel()
                self.timer = None
            if self.proc and time.monotonic() - self.born > TUNNEL_LIFE_S / 2:
                self.close()
            if self.proc is None or self.proc.poll() is not None:
                self._start_again()
            url = f"socks5h://127.0.0.1:{self.port}"  # h: names are resolved on atena
            return {"http": url, "https": url}

    def _start_again(self) -> None:
        """``_start``, tried again after a few seconds: ssh to atena now and then ends at once with 255
        (21 Dec: five weather polls lost that way), and is through on the next try."""
        for wait in TUNNEL_RETRY_S:
            try:
                return self._start()
            except TunnelError as e:
                log.warning("%s; trying again in %d s", e, wait)
                time.sleep(wait)
        self._start()

    def _start(self) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        cmd = [
            SSH,
            *ssh_options(),
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ExitOnForwardFailure=yes",
            "-o",
            "ServerAliveInterval=30",
            "-o",
            "ServerAliveCountMax=3",
            "-D",
            f"127.0.0.1:{self.port}",
            HOST,
            f"sleep {TUNNEL_LIFE_S}",
        ]
        try:
            self.proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as e:
            raise TunnelError(f"cannot run {SSH}: {e}") from e
        self.born = time.monotonic()
        end = self.born + 30
        while time.monotonic() < end and self.proc.poll() is None:
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
                log.info("tunnel to %s open", HOST.split("@")[-1])
                return
            except OSError:
                time.sleep(0.3)
        code = self.proc.poll()
        self.close()
        raise TunnelError(f"no ssh tunnel to {HOST.split('@')[-1]} (ssh exit {code})")

    def idle(self) -> None:
        with self.lock:
            if self.timer:
                self.timer.cancel()
            self.timer = threading.Timer(TUNNEL_IDLE_S, self.close)
            self.timer.daemon = True
            self.timer.start()

    def close(self) -> None:
        with self.lock:
            if self.proc is not None:
                if self.proc.poll() is None:
                    self.proc.terminate()
                self.proc = None


_tunnel = Tunnel()
atexit.register(_tunnel.close)


# --------------------------------------------------------------------------- #
# session
# --------------------------------------------------------------------------- #
class ArsoSession(requests.Session):
    def __init__(self, wait: bool = False, pause: float = 0):
        super().__init__()
        self.wait, self.pause = wait, pause
        self.headers["User-Agent"] = common.USER_AGENT
        self.hooks["response"].append(common._provenance_hook)

    def _raw(self, method, url, **kw) -> requests.Response:
        return super().request(method, url, **kw)

    def request(self, method, url, **kw) -> requests.Response:
        host = (urlsplit(url).hostname or "").lower()
        if not (host == "arso.gov.si" or host.endswith(".arso.gov.si")):
            return self._raw(method, url, **kw)
        while True:
            with _locked():
                st = load_state()
                hold, why = _hold(st, budget=self.wait)
                if not hold:
                    gap = max(self.pause, MIN_GAP_S)
                    time.sleep(min(gap, max(0.0, st["last"] + gap - time.time())))
                    try:
                        return self._send(st, host, method, url, kw)
                    finally:
                        st["last"] = time.time()
                        _save_state(st)
            if not self.wait:
                raise ArsoPaused(f"ARSO requests paused for another {hold / 3600:.1f} h: {why}")
            log.warning("ARSO requests on hold for %.1f h: %s", hold / 3600, why)
            long_sleep(min(hold, 3600), why)

    def _send(self, st, host, method, url, kw) -> requests.Response:
        via = bool(HOST) and st["via"].get(host, 0) > time.time()
        if not via:
            st["count"] += 1
            try:
                r = self._raw(method, url, **kw)
            except requests.ConnectionError as e:
                if not HOST:
                    raise
                log.warning(
                    "%s does not answer directly (%s): going through %s for %d h",
                    host,
                    type(e).__name__,
                    HOST.split("@")[-1],
                    ROUTE_H,
                )
                st["direct_failed"] = time.time()  # for the operators (jobs/supervisor.py)
                via = True
        if via:
            try:
                proxies = _tunnel.open()
            except TunnelError as e:
                st["via"].pop(host, None)
                st.update(tunnel_failed=time.time(), tunnel_error=str(e))
                raise
            st["tunnel_ok"] = time.time()
            st["via"].setdefault(host, 0)
            if st["via"][host] <= time.time():
                st["via"][host] = time.time() + ROUTE_H * 3600
            st["count"] += 1
            try:
                r = self._raw(method, url, **{**kw, "proxies": proxies})
            except requests.ConnectionError as e:
                st["strikes"] += 1
                if st["strikes"] >= STRIKES:
                    _pause(st, DROPPED_H, f"{host} drops connections from atena too ({type(e).__name__})")
                raise
            finally:
                _tunnel.idle()
            st["strikes"] = 0
            common.annotate_request(via=HOST.split("@")[-1])
        if r.status_code in (403, 429):
            after = r.headers.get("Retry-After", "")
            hours = max(REFUSED_H, int(after) / 3600 if after.isdigit() else 0)
            _pause(st, hours, f"HTTP {r.status_code} from {host}" + (" through atena" if via else ""))
        return r


def arso_session(wait: bool = False, pause: float = 0) -> ArsoSession:
    """Session for ARSO. ``wait``: backfills, which obey the daily limit and sleep through pauses.
    ``pause``: seconds after the previous response, if more than MIN_GAP_S."""
    return ArsoSession(wait=wait, pause=pause)


def main() -> int:
    common.setup_logging()
    s, ok = arso_session(), True
    for url in (
        "https://potresi.arso.gov.si/sc/potresi/public",
        "https://meteo.arso.gov.si/webmet/archive/locations.xml?d1=2024-01-01&d2=2024-01-02&type=3&lang=si",
    ):
        try:
            with turn("access check"):
                code = s.get(url, timeout=90).status_code
        except requests.RequestException as e:
            code = f"{type(e).__name__}: {e}"
        host = urlsplit(url).hostname
        print(f"{code}  {host}  {'via atena' if load_state()['via'].get(host, 0) > time.time() else 'direct'}")
        ok &= code == 200
    print(json.dumps(load_state()))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
