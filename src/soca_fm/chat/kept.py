"""The whole answers of a trial that rest on closed data, values included, for somebody with the rights to read (D-209).

They stay on the machine where the trial ran: ``jobs/backup.py`` skips the folder, and only the account reads the files. One
file per trial, deleted by the service of the helper after as long as a conversation is kept."""

import json
import os
import time
from pathlib import Path
from typing import Any

from soca_fm.jobs import common as C

FOLDER = C.DATA_DIR / "chat_closed"  # in SKIP of jobs/backup.py
DAYS = 7  # as store.KEPT


def file() -> Path:
    return FOLDER / f"{time.strftime('%Y%m%d-%H%M%S')}.jsonl"


def write(path: Path, answer: dict[str, Any]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
        f.write(json.dumps(answer, ensure_ascii=False) + "\n")


def purge(now: float | None = None) -> int:
    old = (now or time.time()) - DAYS * 86400
    gone = [p for p in FOLDER.glob("*.jsonl") if p.stat().st_mtime < old]
    for p in gone:
        p.unlink(missing_ok=True)
    return len(gone)
