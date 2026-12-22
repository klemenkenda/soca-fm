"""Fill gaps in the live feeds from the backup on atena (runs on sentinel every 30 min).

atena polls the current-data feeds in parallel. sentinel's own polls are always preferred: a file is
fetched only if it falls into a hole between two of sentinel's polls (longer than GAP periods), so
the sampling rate stays the same. Filled polls go where sentinel's own pollers put theirs and are
merged into the day tables by them; each gets a provenance record with ``imported_from``.

  python -m soca_fm.jobs.pull_backup           on sentinel
  python -m soca_fm.jobs.pull_backup --list    on atena, called over ssh: state and file list as JSON
"""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import io
import json
import logging
import re
import shlex
import subprocess
import sys
import tarfile
import time
from bisect import bisect_left
from pathlib import Path

from ..ingest import common as ingest
from . import common as C

GAP = 1.6  # a hole: two polls further apart than this many periods
DAYS = 14  # how far back holes are looked for
KEEP_DAYS = 30  # the backup deletes its files after this
REMOTE = "cd soca-fm && .venv/bin/python -X utf8 -m soca_fm.jobs.pull_backup --list"
GLOBS = [
    "nap/_polls/*/*.parquet",
    "nap/files/*/*.gz",
    "traffic/files/nap/*/*.gz",
    # the counters: single polls (plan 09), and the one-file-per-poll tables of a machine on the older code
    "traffic/_polls/*/*.parquet",
    "traffic/nap_????????T????.parquet",
    "arso_live/_polls/*/*.parquet",
    "arso_live/files/*/*/*.gz",
    # plants_live: single polls (plan 09), and the day tables a machine on the older code still appends to
    "plants_live/_polls/*/*.parquet",
    "plants_live/*_????????.parquet",
    # the official warnings: a file only when a message came or went
    "meteoalarm/files/*/warnings_*.json.gz",
]
WARNINGS = "meteoalarm/files/"
# feeds that only fill what another missed: their polls are never holes of ours (D-117: ARSO's seven days)
FILL_ONLY = {"arso_live/_polls/aq", "arso_live/files/aq/aq"}
SETTLED = 1800  # a change seen by atena is left to sentinel's own poll for this long
_DAY_HMS = re.compile(r"^(.*/)(\d{8})/(.+)_(\d{6})\.parquet$")  # nap/_polls/20261219/fcd_103000.parquet
SAME_FEED = {"traffic/nap": "traffic/_polls/nap"}  # older layout of a feed -> the key its polls have now
_STAMP = re.compile(r"^(.*?)(?:\d{8}/)?([^/]+)_(\d{8}T\d{4,6})\.[\w.]+$")  # .../fcd_20261219T103000.gz
log = logging.getLogger("soca_fm.jobs.pull_backup")


def parse(path: str) -> tuple[str, float] | None:
    """(feed within its folder, poll time) of a file relative to data/raw."""
    m = _DAY_HMS.match(path)
    if m:
        key, text = m.group(1) + m.group(3), m.group(2) + m.group(4)
    else:
        m = _STAMP.match(path)
        if not m:
            return None
        key, text = m.group(1) + m.group(2), m.group(3).replace("T", "")
    text = text.ljust(14, "0")
    return key, dt.datetime.strptime(text, "%Y%m%d%H%M%S").replace(tzinfo=dt.timezone.utc).timestamp()


def period(key: str) -> float:
    """Seconds between two polls of a feed."""
    feed = key.rsplit("/", 1)[-1]
    if key.startswith("arso_live"):
        from ..ingest.arso_live import EVERY_MIN

        return EVERY_MIN.get(feed, 360) * 60
    return 3600 if feed == "vms" else 900


def missing(ours: list[float], theirs: list[float], every: float, now: float) -> list[float]:
    """The polls of ``theirs`` that fall into a hole of ``ours``; nothing before our first poll."""
    ours, out = sorted(ours), []
    for t in theirs:
        i = bisect_left(ours, t)
        if i and (ours[i] if i < len(ours) else now) - ours[i - 1] > GAP * every:
            out.append(t)
    return out


def files(root: Path) -> list[str]:
    since = time.time() - DAYS * 86400
    return [f.relative_to(root).as_posix() for g in GLOBS for f in root.glob(g) if f.stat().st_mtime > since]


def listing() -> None:
    """On the backup: what we hold and how our jobs do; old files are removed first."""
    for g in GLOBS:
        for f in ingest.RAW_DIR.glob(g):
            if f.stat().st_mtime < time.time() - KEEP_DAYS * 86400:
                f.unlink()
    s = C.read_json(C.STATE) or {}
    now = time.time()
    jobs = {
        k: {
            "state": "standby" if j.get("standby") else j.get("state"),
            "health": j.get("health"),
            "idle_s": now - j["last_write"] if j.get("last_write") else None,
        }
        for k, j in s.get("jobs", {}).items()
    }
    print(json.dumps({"age_s": now - s["at"] if s else None, "jobs": jobs, "files": files(ingest.RAW_DIR)}))


def day_table_times(folder: str, feed: str) -> set[float]:
    """Poll times inside the merged day tables (the single polls are gone after midnight)."""
    import pandas as pd

    out: set[float] = set()
    for f in (ingest.RAW_DIR / folder).glob(f"{feed}_????????.parquet"):
        if f.stat().st_mtime < time.time() - (DAYS + 2) * 86400:
            continue
        try:
            t = pd.read_parquet(f, columns=["fetched"])["fetched"]
        except Exception:  # no such column: a one-off snapshot
            continue
        out |= {x.timestamp() for x in pd.to_datetime(t.dropna().unique(), utc=True)}
    return out


def choose(theirs: list[str], ours: list[str], now: float, taken: set[str] = frozenset()) -> list[str]:
    """Paths on the backup that fill our holes; one taken before is not taken again. (A poll merged into
    a day table can vanish from it when our own poll of the same instants wins: without ``taken`` it
    looked like a hole again, and was taken every half hour, 22 Dec.)"""
    have: dict[str, set] = {}
    for p in filter(None, map(parse, ours)):
        have.setdefault(SAME_FEED.get(p[0], p[0]), set()).add(p[1])
    cand: dict[str, dict] = {}
    for path in theirs:
        p = parse(path) if path not in taken else None
        if (
            p and SAME_FEED.get(p[0], p[0]) not in FILL_ONLY
        ):  # a poll the backup holds in both layouts is taken in the new one
            byt = cand.setdefault(SAME_FEED.get(p[0], p[0]), {})
            if p[1] not in byt or "/_polls/" in path:
                byt[p[1]] = path
    out = []
    for key, byt in cand.items():
        folder, _, feed = key.partition("/_polls/")
        times = set(have.get(key, ())) | (day_table_times(folder, feed) if feed else set())
        out += [byt[t] for t in missing(sorted(times), sorted(byt), period(key), now)]
    return sorted(out)


def ssh(command: str, timeout: float = 600) -> bytes:
    from ..ingest._arso_net import HOST, SSH, ssh_options

    r = subprocess.run(
        [SSH, "-n", *ssh_options(), HOST, command],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if r.returncode:
        raise RuntimeError(f"ssh exit {r.returncode}: {r.stderr.decode('utf-8', 'replace').strip()[-300:]}")
    return r.stdout


def fetch(paths: list[str]):
    """(path, content) of the files, 60 at a time."""
    for i in range(0, len(paths), 60):
        part = paths[i : i + 60]
        blob = ssh("cd soca-fm/data/raw && tar -cf - --ignore-failed-read " + " ".join(map(shlex.quote, part)))
        with tarfile.open(fileobj=io.BytesIO(blob)) as tar:
            for m in tar.getmembers():
                if m.isfile() and m.name in part:
                    yield m.name, tar.extractfile(m).read()


def _plants_day_table(path: str) -> bool:
    return path.startswith("plants_live/") and "/_polls/" not in path


def fill_plants(paths: list[str], now: float) -> int:
    """Day tables of plants_live on a backup that still runs the older code (it appended its polls to
    one table per day): the rows that fall into our holes are staged as polls of ours, and merged
    with the others. A backup on the poller code is handled like every other feed, file by file."""
    import pandas as pd
    from ..ingest import plants_live as P

    poller, n = P.Plants(), 0
    for path, blob in fetch([p for p in paths if _plants_day_table(p)]):
        what, day = Path(path).stem.rsplit("_", 1)
        theirs = pd.read_parquet(io.BytesIO(blob))
        ours: list[float] = []
        d = dt.datetime.strptime(day, "%Y%m%d")
        for x in (d - dt.timedelta(days=1), d, d + dt.timedelta(days=1)):
            mine = [
                ingest.out_path(P.NAME, f"{what}_{x:%Y%m%d}"),
                *(poller.root / f"{x:%Y%m%d}").glob(f"{what}_*.parquet"),
            ]
            for f in mine:
                if f.exists():
                    ours += [
                        t.timestamp() for t in pd.read_parquet(f, columns=["timestamp"])["timestamp"].unique().tolist()
                    ]
        stamps = theirs["timestamp"].map(lambda t: t.timestamp())
        want = set(missing(ours, sorted(stamps.unique()), 900, now)) - set(ours)
        for t, rows in theirs[stamps.isin(want)].groupby("timestamp"):
            if "fetched" not in rows.columns or rows["fetched"].isna().all():
                rows = rows.assign(fetched=t)  # the older code kept no time of the request
            if not (poller.root / f"{t:%Y%m%d}" / f"{what}_{t.strftime(poller.stamp)}.parquet").exists():
                poller._stage(what, rows, t)
                n += 1
    return n


def choose_warnings(
    theirs: dict[str, set[str]], ours: dict[float, set[str]], now: float
) -> tuple[list[str], list[str]]:
    """(polls of the warnings to take over, polls that need no second look). A file is there only when the
    messages changed, so a hole does not show in the times: taken is what differs from our state at that
    time and what no poll of ours says soon after."""
    ours, take, done = dict(ours), [], []
    for path in sorted(theirs, key=lambda p: parse(p)[1]):
        t = parse(path)[1]
        if t > now - SETTLED:
            break
        before = max((x for x in ours if x <= t), default=None)
        soon = [m for x, m in ours.items() if t < x <= t + SETTLED]
        done.append(path)
        if (
            before is not None and ours[before] != theirs[path] and theirs[path] not in soon
        ):  # nothing before our first poll
            take.append(path)
            ours[t] = theirs[path]
    return take, done


def fill_warnings(paths: list[str], seen: list[str], now: float) -> tuple[int, list[str]]:
    """(files taken over, polls on the backup that were looked at)."""
    from ..ingest import meteoalarm as W

    root = ingest.RAW_DIR
    new = [p for p in paths if p not in seen and parse(p)[1] <= now - SETTLED and not (root / p).exists()]
    if not new:
        return 0, [p for p in seen if p in paths]
    blobs = dict(fetch(new))
    ours = {}
    for f in (root / WARNINGS).glob("*/warnings_*.json.gz"):
        ours[parse(f.relative_to(root).as_posix())[1]] = W.identifiers(gzip.decompress(f.read_bytes()))
    take, done = choose_warnings({p: W.identifiers(gzip.decompress(b)) for p, b in blobs.items()}, ours, now)
    for path in take:  # in the order of their times: the loader ends a warning by the next poll
        out = _keep(path, blobs[path])
        ingest.note_events_file(W.NAME, out, blobs[path])
    return len(take), [p for p in seen if p in paths] + done


def _keep(path: str, blob: bytes) -> Path:
    """A file of the backup under its own name, with its provenance."""
    from ..ingest._arso_net import HOST

    out = ingest.RAW_DIR / path
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".part")
    tmp.write_bytes(blob)
    tmp.replace(out)
    ingest.record_retrieval(
        path.split("/", 1)[0], out, content=blob, kind="imported", imported_from=HOST.split("@")[-1]
    )
    return out


def main() -> int:
    if "--list" in sys.argv:
        listing()
        return 0
    now = time.time()
    remote = json.loads(ssh(REMOTE).decode("utf-8"))
    old = C.read_json(C.JOBS / "backup.json", {}) or {}
    up = remote["age_s"] is not None and remote["age_s"] < 600
    taken = {p: t for p, t in (old.get("taken") or {}).items() if t > now - (KEEP_DAYS + 1) * 86400}
    state = {
        "peer_at": now if up else old.get("peer_at"),
        "peer_jobs": remote["jobs"],
        "pulled": old.get("pulled", 0),
        "pulled_at": old.get("pulled_at"),
        "warnings_seen": old.get("warnings_seen") or [],
        "taken": taken,
    }
    C.write_json(C.JOBS / "backup.json", state)
    # day tables of plants_live are not polls: handled apart
    want = choose(
        [p for p in remote["files"] if not _plants_day_table(p) and not p.startswith(WARNINGS)],
        files(ingest.RAW_DIR),
        now,
        set(taken),
    )
    n = 0
    for path, blob in fetch(want):
        taken[path] = now
        if (ingest.RAW_DIR / path).exists():
            continue
        _keep(path, blob)
        if path.endswith(".parquet"):  # a table: the loader has to hear of it (plan 06)
            ingest.write_notice(
                path.split("/", 1)[0], f"raw/{path}", hashlib.sha256(blob).hexdigest(), None, "imported"
            )
        n += 1
    recent = {f"{dt.datetime.fromtimestamp(now - k * 86400, dt.timezone.utc):%Y%m%d}" for k in range(3)}
    holes = [p for p in remote["files"] if _plants_day_table(p) and Path(p).stem[-8:] in recent]
    n += fill_plants(holes, now)
    warned, state["warnings_seen"] = fill_warnings(
        [p for p in remote["files"] if p.startswith(WARNINGS)], state["warnings_seen"], now
    )
    n += warned
    if n:
        state.update(pulled=state["pulled"] + n, pulled_at=now)
    C.write_json(C.JOBS / "backup.json", state)
    log.info(
        "backup %s, %d files there, %d polls taken over",
        "is up" if up else "supervisor is SILENT",
        len(remote["files"]),
        n,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
