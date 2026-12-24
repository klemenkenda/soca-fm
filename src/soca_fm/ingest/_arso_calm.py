"""How much the archive of ARSO is asked for at once, and when it is left in peace.

ARSO's backend gives up after about 15 s (HTTP 502), and its work is then lost. Counted in the night of 24 December
2026: precipitation stations took 6 to 14 s for five years in one request, and some requests ended at the limit. So:

* an answer should take under GUIDE_S. After SLOW answers in a row over it, all later requests of that kind are
  smaller (SIZES); a joint request of two stations is given up after a single slow one;
* FAILS server errors, timeouts or dropped connections among the last WINDOW requests of one product, or SLOW slow
  answers to its smallest requests, give ARSO REST_H hours without a request for that product. After it a single
  failure is enough for the next rest. By product, as a table that is missing at ARSO concerns only one of them;
* a refusal stops the whole archive, ``main`` too, until a person lets it go on: HTTP 401, 403, 429 or another 4xx, a
  redirect, a page in place of data, or DROPS connections in a row that were dropped, refused or not made, as a
  firewall does it. It is shown on /ops. (HTTP 403 and 429 also pause the live feeds, in ``_arso_net``.)

  python -m soca_fm.ingest._arso_calm           the state
  python -m soca_fm.ingest._arso_calm resume    the archive may ask again after a refusal

The state is kept in ``<DATA_DIR>/_cache/arso_meteo_calm.json``, so a job that starts again goes on with
them. Without the file it begins with the largest sizes.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import sys
import time
from collections.abc import Callable
from typing import Any

import requests

from . import common
from ._arso_net import ArsoPaused, TunnelError, long_sleep

GUIDE_S = 8.0
SLOW = 2
WINDOW, FAILS = 20, 3
REST_H = 24
DROPS = 2
LOOK_S = 300  # while stopped: how often it is looked whether it may go on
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


def refusal(e: Exception) -> str:
    """What makes an error a refusal; empty for any other."""
    if isinstance(e, requests.HTTPError):
        code = e.response.status_code if e.response is not None else 500
        return f"HTTP {code}" if code < 500 else ""
    return "a page in place of data" if isinstance(e, ValueError) else ""


class Calm:
    """The state is read again before each use: the archive and ``main`` are two processes."""

    def __init__(self, product: str):
        self.product = product
        self.path = common.CACHE_DIR / "arso_meteo_calm.json"

    def load(self) -> dict:
        st: dict = {"level": {}, "slow": {}, "last": {}, "rest": {}, "drops": 0, "stopped": None}
        with contextlib.suppress(OSError, ValueError):
            st.update(json.loads(self.path.read_text("utf-8")))
        return st

    def kind(self, station_type: str) -> str:
        return f"daily:{station_type}" if self.product == "daily" else self.product

    def _size(self, kind: str):
        sizes = SIZES.get(kind) or SIZES["daily:3"]
        return sizes[min(self.load()["level"].get(kind, 0), len(sizes) - 1)]

    def pairs(self, kind: str) -> bool:
        """Whether two stations may go into one request with all that is wanted of them."""
        return kind != "monthly" or self._size(kind) == PAIR

    def until(self, kind: str, first: dt.date) -> dt.date:
        """The last day of a request that begins with ``first``."""
        size = self._size(kind)
        if kind == "halfhourly":
            return first + dt.timedelta(days=size - 1)
        return dt.date(first.year + (ALL if size == PAIR else size) - 1, 12, 31)

    def hold(self) -> tuple[float, str]:
        """(seconds to wait, why); 0 = a request may be sent."""
        st = self.load()
        if st["stopped"]:
            return LOOK_S, f"stopped, ARSO refused: {st['stopped']['why']}"
        until, why = st["rest"].get(self.product, (0.0, ""))
        return max(0.0, until - time.time()), why

    def ask(self, call: Callable[[], Any], took: Callable[[], float] = lambda: 0.0, kind: str = "", pair: bool = False):
        """Send one request, when it may be sent, and learn from what came. ``kind``: whose size it is."""
        said = ""
        while (hold := self.hold())[0] > 0:
            if hold[1] != said:
                log.warning("no request to ARSO's archive (%s): %s", self.product, hold[1])
                said = hold[1]
            long_sleep(min(hold[0], 3600), hold[1])
        try:
            got = call()
        except (ArsoPaused, TunnelError):  # says nothing about the archive
            raise
        except Exception as e:
            dropped = isinstance(e, (requests.ConnectionError, requests.exceptions.ChunkedEncodingError))
            self._note(kind, took(), pair, failed=not refusal(e), dropped=dropped, refused=refusal(e))
            raise
        self._note(kind, took(), pair)
        return got

    def _note(self, kind, took, pair, failed=False, dropped=False, refused="") -> None:
        st, p = self.load(), self.product
        last = st["last"][p] = [*st["last"].get(p, []), int(failed)][-WINDOW:]
        st["drops"] = st["drops"] + 1 if dropped else 0
        if st["drops"] >= DROPS:
            refused, st["drops"] = f"{DROPS} connections in a row were dropped or not made", 0
        if kind:
            slow = st["slow"][kind] = st["slow"].get(kind, 0) + 1 if took > GUIDE_S else 0
            sizes, level = SIZES.get(kind) or SIZES["daily:3"], st["level"].get(kind, 0)
            if slow >= (1 if pair and sizes[level] == PAIR else SLOW):
                st["slow"][kind] = 0
                if level + 1 < len(sizes):
                    st["level"][kind] = level + 1
                    log.warning("%s: answers take over %.0f s, the requests are smaller from now on", kind, GUIDE_S)
                else:
                    self._rest(st, f"the smallest requests ({kind}) take over {GUIDE_S:.0f} s")
        if p != "main" and sum(last) >= FAILS:  # main has a rule of its own: after some failures, tomorrow
            self._rest(st, f"{FAILS} server errors or timeouts within {WINDOW} requests")
            st["last"][p] = [1] * (FAILS - 1)
        if refused:
            st["stopped"] = {"at": time.time(), "why": refused}
            log.error("no more requests to ARSO's archive until a person lets it go on: %s", refused)
        self._save(st)

    def _rest(self, st: dict, why: str) -> None:
        st["rest"][self.product] = (time.time() + REST_H * 3600, why)
        log.error("no requests to ARSO's archive (%s) for %d h: %s", self.product, REST_H, why)

    def _save(self, st: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".part")
        tmp.write_text(json.dumps(st), "utf-8")
        tmp.replace(self.path)

    def resume(self) -> None:
        self._save({**self.load(), "stopped": None, "drops": 0})


def main(argv: list[str]) -> int:
    calm = Calm("")
    if argv == ["resume"]:
        calm.resume()
        print(f"ARSO's archive may ask again; a job that waits goes on within {LOOK_S // 60} minutes")
    elif argv:
        print("without a word: the state; resume: the archive may ask again after a refusal")
        return 2
    print(json.dumps(calm.load()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
