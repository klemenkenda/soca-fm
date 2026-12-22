"""Which one-off downloads still have work left -> data/jobs/plan.json (run by the supervisor every 30 min).

``commands`` is what the supervisor decides by; ``detail`` (the parts by year) is for the operators' page alone."""

from __future__ import annotations

import time

from . import common as C
from .services import lanes


def main() -> None:
    from ..dashboard.progress import plan
    from ..ingest.cli import detail_of

    out, detail = {}, {}
    for cmds in lanes().values():
        for c in cmds:
            try:
                r = plan(c)
                out[c] = {"done": r[0], "total": r[1], "open": r[2] if len(r) > 2 else 0} if r and r[1] else None
            except Exception as e:
                out[c] = {"error": C.clean(f"{type(e).__name__}: {e}")}
            if out[c] and "total" in out[c]:
                try:
                    detail[c] = detail_of(c)
                except Exception as e:  # the supervisor's own numbers must not depend on this
                    print(f"{c}: no detail: {C.clean(f'{type(e).__name__}: {e}')}")
    C.write_json(C.JOBS / "plan.json", {"at": time.time(), "commands": out, "detail": detail})


if __name__ == "__main__":
    main()
