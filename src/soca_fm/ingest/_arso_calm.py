"""How much the archive of ARSO is asked for at once, and when it is left in peace.

ARSO's backend gives up after about 15 s (HTTP 502), and its work is then lost. Counted in the night of 24 December
2026: precipitation stations took 6 to 14 s for five years in one request, and some requests ended at the limit. So:

* an answer should take under GUIDE_S. After SLOW answers in a row over it, all later requests of that kind are
  smaller (SIZES); a joint request of two stations is given up after a single slow one;
* FAILS server errors or timeouts among the last WINDOW requests, or SLOW slow answers to the smallest requests, give
  ARSO REST_H hours without a request of the archive. After it a single failure is enough for the next rest;
* an answer that is no data, or a refusal, gives the same rest at once. (HTTP 403 and 429 also pause the live
  feeds, in ``_arso_net``.)

The sizes and the rest are kept in ``<DATA_DIR>/_cache/arso_meteo_calm.json``, so a job that starts again goes on with
them. Without the file it begins with the largest sizes.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import threading
import time

from . import common
from ._arso_net import long_sleep

GUIDE_S = 8.0
SLOW = 2
WINDOW, FAILS = 20, 3
REST_H = 24
PAIR = "pair"  # two stations with all their years
ALL = 200
# calendar years in one request (half-hourly: days), by kind: the product, and for daily the type of the station
SIZES: dict[str, tuple] = {
    "daily:1": (5, 2, 1),
    "daily:2": (2, 1),
    "daily:3": (2, 1),
    "monthly": (PAIR, ALL, 30, 10),
    "halfhourly": (31, 16, 8),
}
log = logging.getLogger("soca_fm.ingest.arso_meteo")


class Calm:
    def __init__(self):
        self.path = common.CACHE_DIR / "arso_meteo_calm.json"
        self.lock = threading.Lock()
        self.st: dict = {"level": {}, "slow": {}, "last": [], "rest_until": 0.0, "why": ""}
        with contextlib.suppress(OSError, ValueError):
            self.st.update(json.loads(self.path.read_text("utf-8")))

    @staticmethod
    def kind(product: str, station_type: str) -> str:
        return f"daily:{station_type}" if product == "daily" else product

    def _size(self, kind: str):
        sizes = SIZES.get(kind) or SIZES["daily:3"]
        return sizes[min(self.st["level"].get(kind, 0), len(sizes) - 1)]

    def pairs(self, kind: str) -> bool:
        """Whether two stations may go into one request with all that is wanted of them."""
        return not kind.startswith("monthly") or self._size(kind) == PAIR

    def until(self, kind: str, first: dt.date) -> dt.date:
        """The last day of a request that begins with ``first``."""
        size = self._size(kind)
        if kind == "halfhourly":
            return first + dt.timedelta(days=size - 1)
        return dt.date(first.year + (ALL if size == PAIR else size) - 1, 12, 31)

    def wait(self) -> None:
        """Before each request."""
        while (left := self.st["rest_until"] - time.time()) > 0:
            log.warning("ARSO is left in peace for %.1f h: %s", left / 3600, self.st["why"])
            long_sleep(min(left, 3600), self.st["why"])

    def note(self, kind: str, took: float, failed: bool = False, pair: bool = False) -> None:
        """After each request: ``took`` seconds; ``failed``: a server error or a timeout."""
        with self.lock:
            st = self.st
            st["last"] = [*st["last"], int(failed)][-WINDOW:]
            slow = st["slow"][kind] = st["slow"].get(kind, 0) + 1 if took > GUIDE_S else 0
            if slow >= (1 if pair and self._size(kind) == PAIR else SLOW):
                st["slow"][kind] = 0
                level = st["level"].get(kind, 0) + 1
                if level < len(SIZES.get(kind) or SIZES["daily:3"]):
                    st["level"][kind] = level
                    log.warning("%s: answers take over %.0f s, the requests are smaller from now on", kind, GUIDE_S)
                else:
                    self._rest(f"the smallest requests ({kind}) take over {GUIDE_S:.0f} s")
            if sum(st["last"]) >= FAILS:
                self._rest(f"{FAILS} server errors or timeouts within {WINDOW} requests")
                st["last"] = [1] * (FAILS - 1)
            self._save()

    def refused(self, why: str) -> None:
        with self.lock:
            self._rest(why)
            self._save()

    def _rest(self, why: str) -> None:
        self.st.update(rest_until=time.time() + REST_H * 3600, why=why)
        log.error("no requests to ARSO's archive for %d h: %s", REST_H, why)

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".part")
        tmp.write_text(json.dumps(self.st), "utf-8")
        tmp.replace(self.path)
