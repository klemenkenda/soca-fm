"""A poller for sites that owe us nothing: after a refusal it asks nothing for a day, also over a restart."""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
import requests

from . import updates
from .poller import Poller

REST = pd.Timedelta(hours=24)


class RestingPoller(Poller):
    """``get`` is the only way to ask. The notes in ``_polls/notes.json`` outlive a restart."""

    def _notes(self) -> dict[str, Any]:
        try:
            return json.loads((self.root / "notes.json").read_text("utf-8"))
        except (OSError, ValueError):
            return {}

    def _note(self, **new: Any) -> None:
        updates._save_state(self.root / "notes.json", {**self._notes(), **new})

    def rests(self) -> bool:
        until = self._notes().get("rest_until")
        return bool(until) and self.now() < pd.Timestamp(until)

    def answer(self, r: requests.Response) -> requests.Response:
        """The answer if it is one. A redirect or any 4xx is a refusal; a 5xx is a fault, asked again when next due."""
        if 300 <= r.status_code < 500:
            self._note(rest_until=(self.now() + REST).isoformat(), why=f"HTTP {r.status_code}")
            raise RuntimeError(f"[{self.source}] refused (HTTP {r.status_code}): nothing is asked for 24 hours")
        r.raise_for_status()
        return r

    def poll(self, feeds, state, *, due_only):
        return {} if self.rests() else super().poll(feeds, state, due_only=due_only)

    def _pause(self, feeds, state):
        return self.tick if self.rests() else super()._pause(feeds, state)

    def run_product(self, once: bool) -> list[str]:
        """What ``run`` of a connector does with it."""
        if not once:
            self.run()  # for ever
        if self.rests():
            raise RuntimeError(f"[{self.source}] refused: nothing is asked until {self._notes()['rest_until']}")
        stats = self.run(once=True)
        if any(n < 0 for n in stats.values()):
            raise RuntimeError(f"[{self.source}] could not be read")
        return [f"_polls/{k}" for k, n in stats.items() if n > 0]
