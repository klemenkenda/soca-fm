"""Run one job and keep a record of it: ``python -m soca_fm.jobs.child --job NAME <module> [args...]``.

The module runs in this process. The record (data/jobs/runs/NAME.json) holds start, end, exit code,
errors logged and the time of the last write per feed, so the supervisor can judge the job even if
it was itself restarted in the meantime.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import runpy
import sys
import threading
import time

from . import common as C

_STAMP = re.compile(r"_\d[\dT]*(?:\.[\w.]+)?$")
MAX_FEEDS = 60  # more than that are chunk names of a backfill, not feeds


def feed_of(chunk: str) -> str:
    """'_polls/weather_dars_103000' -> 'weather_dars'; '20261219/vms_20261219T103000.gz' -> 'vms'."""
    return _STAMP.sub("", str(chunk).replace("\\", "/").rsplit("/", 1)[-1])


class Record(logging.Handler):
    def __init__(self, job: str, args: list[str]):
        super().__init__(logging.INFO)
        self.path = C.RUNS / f"{job}.json"
        self.d = {
            "job": job,
            "command": " ".join(args),
            "pid": os.getpid(),
            "born": C.born(os.getpid()),
            "started": time.time(),
            "finished": None,
            "exit": None,
            "errors": 0,
            "last_error": None,
            "last_error_at": None,
            "writes": 0,
            "last_write": None,
            "rows": 0,
            "feeds": {},
        }
        self.mutex, self.saved = threading.RLock(), 0.0
        self.save()

    def save(self) -> None:
        self.saved = time.time()
        try:
            C.write_json(self.path, self.d)
        except OSError:  # the record must never stop a download
            pass

    def emit(self, rec):
        if rec.levelno >= logging.ERROR:
            with self.mutex:
                self.d["errors"] += 1
                self.d["last_error"], self.d["last_error_at"] = C.clean(rec.getMessage()), time.time()

    def wrote(self, source, chunk, kind, rows):
        with self.mutex:
            now = self.d["last_write"] = time.time()
            self.d["writes"] += 1
            self.d["rows"] += rows or 0
            if kind != "empty" and chunk:
                f = feed_of(chunk)
                if f in self.d["feeds"] or len(self.d["feeds"]) < MAX_FEEDS:
                    self.d["feeds"][f] = now

    def keep_saving(self):
        while True:
            time.sleep(10)
            with self.mutex:
                if self.d["finished"] is None:
                    self.save()

    def finish(self, code: int):
        with self.mutex:
            self.d["finished"], self.d["exit"] = time.time(), code
            self.save()
            row = {
                k: self.d[k] for k in ("job", "started", "finished", "exit", "errors", "last_error", "writes", "rows")
            }
            try:
                with C.HISTORY.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            except OSError:
                pass


def main() -> int:
    a = sys.argv[1:]
    job, module, args = a[1], a[2], a[3:]
    print(f"### start {dt.datetime.now():%Y-%m-%d %H:%M:%S} {module} {' '.join(args)}", flush=True)
    rec = Record(job, [module, *args])
    root, out = logging.getLogger(), logging.StreamHandler()  # handlers set here: basicConfig does nothing later
    out.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S"))
    root.addHandler(out)
    root.addHandler(rec)
    root.setLevel(logging.INFO)
    from ..ingest import common as ingest

    ingest.ON_WRITE.append(rec.wrote)
    threading.Thread(target=rec.keep_saving, daemon=True).start()
    sys.argv = [module, *args]
    log, code = logging.getLogger("soca_fm.jobs"), 1
    try:
        runpy.run_module(module, run_name="__main__", alter_sys=True)
        code = 0
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        if not isinstance(e.code, int) and e.code is not None:
            log.error("%s", e.code)
    except KeyboardInterrupt:
        code = 130
    except BaseException as e:
        log.exception("%s: %s", type(e).__name__, e)
    finally:
        rec.finish(code)
    print(f"### exit {code} {' '.join(args)}", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
