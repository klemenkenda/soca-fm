"""The assistant's assessment for a mail about problems (D-203), as the scheduler sees it: a program that is started,
and a text that is there or not. The scheduler never waits for it, imports nothing of it and never sees its key."""

from __future__ import annotations

import logging
import os
import subprocess
import sys

from soca_fm.config import get_settings

from . import common as C

WAIT_S = 28  # after that the mail goes without; the scheduler looks every 15 s, so it goes after about 30
TEXT_MAX = 6000
OUT = "assist_mail.txt"
log = logging.getLogger("soca_fm.jobs.assessment")


class Assessor:
    def __init__(self) -> None:
        self.proc: subprocess.Popen[bytes] | None = None

    def on(self) -> bool:
        """Whether mails have an assessment at all: only where the store is, and when it is switched on."""
        return bool(get_settings().database_url) and C.setting("SOCA_FM_ASSIST_ON") == "1"

    def start(self, key: str | None) -> None:
        """Ask about the problem ``key``, or about all that are open (None)."""
        self.stop()
        cmd = [sys.executable, "-X", "utf8", "-m", "soca_fm.assist", "mail", *([f"--key={key}"] if key else [])]
        with (C.JOBS / OUT).open("wb") as out, (C.LOGS / "assist_mail.log").open("wb") as err:
            self.proc = subprocess.Popen(
                cmd,
                stdout=out,
                stderr=err,
                stdin=subprocess.DEVNULL,
                cwd=str(C.PROJECT_ROOT),
                creationflags=0x08000000 if os.name == "nt" else 0,
            )

    def text(self) -> str | None:
        """What it said; None: nothing yet. An empty text: it ended without a word."""
        if self.proc is None or self.proc.poll() is None:
            return None
        good = self.proc.returncode == 0
        self.proc = None
        return (C.JOBS / OUT).read_text(encoding="utf-8", errors="replace").strip()[:TEXT_MAX] if good else ""

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(5)
        self.proc = None
