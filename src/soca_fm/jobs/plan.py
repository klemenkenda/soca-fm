"""Which one-off downloads still have work left -> data/jobs/plan.json (run by the supervisor every 30 min)."""

from __future__ import annotations

import time

from . import common as C
from .services import lanes


def main() -> None:
    from ..dashboard.progress import plan

    out = {}
    for cmds in lanes().values():
        for c in cmds:
            try:
                r = plan(c)
                out[c] = {"done": r[0], "total": r[1], "open": r[2] if len(r) > 2 else 0} if r and r[1] else None
            except Exception as e:
                out[c] = {"error": C.clean(f"{type(e).__name__}: {e}")}
    C.write_json(C.JOBS / "plan.json", {"at": time.time(), "commands": out})


if __name__ == "__main__":
    main()
