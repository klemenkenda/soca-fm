"""Requests per minute per caller: a token bucket in this process's memory (plan 08 step 4).

A caller may spend a minute's allowance at once and earns it back evenly. Each worker process counts
for itself, so with two workers (the default outside Windows) a caller gets at most twice the number; that is accepted.
"""

from __future__ import annotations

import threading
import time

ANONYMOUS_PER_MINUTE = 60  # per address
AUTHENTICATED_PER_MINUTE = 600  # per account
# A map asks for a dozen tiles at each move, and they are small and kept: they are counted apart, this many
# times the allowance of other requests, so that looking around does not use up what the page needs.
TILES_TIMES = 5


class Buckets:
    def __init__(self) -> None:
        self._state: dict[str, tuple[float, float]] = {}  # key -> (tokens left, when counted)
        self._lock = threading.Lock()

    def take(self, key: str, per_minute: int, now: float | None = None) -> float:
        """Spend one request of ``key``. 0.0 when it may go ahead, else the seconds to wait."""
        now = time.monotonic() if now is None else now
        rate = per_minute / 60.0
        with self._lock:
            if len(self._state) > 50_000:  # forget those whose bucket is full again anyway
                self._state = {k: v for k, v in self._state.items() if now - v[1] < 60.0}
            tokens, at = self._state.get(key, (float(per_minute), now))
            tokens = min(float(per_minute), tokens + (now - at) * rate)
            if tokens < 1.0:
                self._state[key] = (tokens, now)
                return (1.0 - tokens) / rate
            self._state[key] = (tokens - 1.0, now)
            return 0.0
