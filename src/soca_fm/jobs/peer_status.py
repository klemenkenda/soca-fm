"""The other machine as its operators' page shows it: data/jobs/peer_machine.json (sentinel, every 5 min).

atena has no web site: sentinel asks it over ssh what ``python -m soca_fm.jobs.machine`` prints
there (its hardware, its processes and its supervisor's record) and keeps the answer. When atena
does not answer, the last answer stays and ``error`` says why, so the page can show both.
"""

from __future__ import annotations

import json
import logging
import sys
import time

from . import common as C

FILE = "peer_machine.json"  # in C.JOBS
PEER = "atena"
# atena's Python: the current one once setup.sh has built it (as scripts/atena/start.sh chooses)
REMOTE = (
    "cd soca-fm && p=.venv/bin/python && { [ -x .venv312/bin/python ] && p=.venv312/bin/python; }; "
    'SOCA_FM_ROLE=atena "$p" -X utf8 -m soca_fm.jobs.machine'
)
log = logging.getLogger("soca_fm.jobs.peer_status")


def main() -> int:
    from ..ingest._arso_net import HOST
    from .pull_backup import ssh

    old = C.read_json(C.JOBS / FILE, {}) or {}
    out = {"name": PEER, "asked": time.time(), "answered": old.get("answered"), "error": None, "data": old.get("data")}
    if not HOST:
        out["error"] = "SOCA_FM_ATENA_HOST is not set"
    else:
        try:
            out["data"] = json.loads(ssh(REMOTE, timeout=90).decode("utf-8"))
            out["answered"] = time.time()
        except Exception as e:
            out["error"] = C.clean(f"{type(e).__name__}: {e}")
    C.write_json(C.JOBS / FILE, out)
    log.info("%s: %s", PEER, out["error"] or "answered")
    return 0 if out["error"] is None else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    sys.exit(main())
