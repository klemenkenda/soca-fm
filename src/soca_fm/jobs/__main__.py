"""Command line of the job scheduler; see ``soca_fm/jobs/__init__.py``."""

from __future__ import annotations

import datetime as dt
import socket
import subprocess
import sys
import time

from . import common as C


def _t(x) -> str:
    return dt.datetime.fromtimestamp(x).strftime("%d %b %H:%M") if x else "-"


def status() -> int:
    s = C.read_json(C.STATE)
    if not s:
        print("the supervisor has not run yet")
        return 1
    age = time.time() - s["at"]
    print(f"{s['host']} ({s['role']}): supervisor {'running' if age < 120 else f'SILENT for {age / 60:.0f} min'}")
    for name, j in s["jobs"].items():
        st = "standby" if j.get("standby") else "paused" if j.get("paused") else j.get("state")
        print(
            (
                f"  {name:<18}{st:<9}{j.get('health', '-'):<9} last ok {_t(j.get('last_ok') or j.get('last_write')):<13}"
                f" next {_t(j.get('next')):<13} {j.get('last_error') or ''}"
            )[:200]
        )
    for c, d in s["downloads"].items():
        if d["state"] != "complete":
            alone = f"  by its own name: resume {d['job']}" if d.get("paused_alone") else ""
            print(f"  {d['state']:<9} {c[:90]}  next {_t(d.get('next'))}{alone}")
    for p in s["alerts"]["open"].values():
        print(f"  ! {p['level']}: {p['title']}: {p['text']}")
    if s["alerts"].get("mail_error"):
        print("  ! mail:", s["alerts"]["mail_error"])
    return 0


def _names(rest: list[str]) -> list[str] | None:
    """The jobs that are meant: a download may be given by its command, as ``status`` shows it, in quotes. None: one
    is not known, and nothing is done, as a pause under a wrong name would hold nothing."""
    from .services import SERVICES, lanes, slug

    of = {c: slug(c) for cmds in lanes().values() for c in cmds}
    known = {"downloads", *(s.name for s in SERVICES), *of.values()}
    names = [of.get(n, n) for n in rest]
    wrong = [n for n in names if n not in known]
    if wrong:
        print(f"not known: {', '.join(wrong)}; nothing was done. `status` shows the names", file=sys.stderr)
        return None
    return names


def main(argv: list[str]) -> int:
    cmd, rest = (argv[0] if argv else "status"), argv[1:]
    C.CONTROL.mkdir(parents=True, exist_ok=True)
    if cmd == "run":  # restart the supervisor if it dies or asks for it
        while True:
            code = subprocess.call(
                [sys.executable, "-X", "utf8", "-m", "soca_fm.jobs", "run-once"], cwd=str(C.PROJECT_ROOT)
            )
            if code == 0:  # another one is already running
                return 0
            time.sleep(2 if code == 3 else 15)
    if cmd == "run-once":
        from .supervisor import run

        return run()
    if cmd == "status":
        return status()
    if cmd == "reload":
        (C.CONTROL / "reload").touch()
    elif cmd in ("pause", "resume", "restart") and rest:
        # a pause that is there can be lifted also when its job is no more in the code
        there = cmd == "resume" and all((C.CONTROL / f"pause-{n}").exists() for n in rest)
        names = rest if there else _names(rest)
        if names is None:
            return 2
        for name in names:
            f = C.CONTROL / f"{'restart' if cmd == 'restart' else 'pause'}-{name}"
            if cmd != "resume":
                f.touch()
            elif f.exists():
                f.unlink()
    elif cmd == "test-mail":
        from .alerts import send

        ok = send(
            f"[SOCA-FM] test from {socket.gethostname()}",
            "This is a test. Alerts about failed data collection will arrive from this address.\n\n"
            + (C.setting("SOCA_FM_SITE_URL").rstrip("/") + "/jobs/\n" if C.setting("SOCA_FM_SITE_URL") else ""),
        )
        print("sent" if ok else "SOCA_FM_ALERT_TO is not set")
    else:
        print(
            "run | status | restart JOB | pause JOB | resume JOB | reload | test-mail\n"
            "JOB 'downloads' pauses all one-off downloads; a single one goes by its job name (dl_...) or its command in quotes"
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
