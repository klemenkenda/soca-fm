"""Backup of the data and the settings (runs on sentinel once a day).

Three copies, none of which ever deletes anything at its target:

  mirror    data/ -> <backup>/data, without what can be rebuilt (series store, lake, tiles, caches, the training data)
            configs/secrets.env -> <backup>/secrets/
  weekly    the parts that cannot be downloaded again -> <backup>/weekly/<year>-W<week>/, 8 weeks kept;
            protects against a file that was overwritten with something wrong
  offsite   the same parts, without data/private and the TLS keys -> the backup machine over ssh
  database  pg_dump of the store -> <backup>/db/<name>-<date>.dump, 14 kept; one a week also goes
            to the backup machine, 4 kept there. Only where a database is set up.

Settings: SOCA_FM_BACKUP_DIR (empty = nothing is backed up, which counts as a failure),
SOCA_FM_ATENA_HOST (empty = no off-site copy), SOCA_FM_DATABASE_OWNER_URL (empty = no database),
SOCA_FM_PG_DUMP (how pg_dump is called; default "pg_dump").

  python -m soca_fm.jobs.backup [--dry-run] [--no-offsite]
"""

from __future__ import annotations

import datetime as dt
import io
import logging
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.parse
from pathlib import Path

from soca_fm import admins_only

from . import common as C

# relative to data/: never copied (rebuilt from the rest, or scratch)
# and what is for admins only: it must be possible to delete all of it (registry/removal.py)
# and the answers of the helper's trial over closed data, which stay on their machine (chat/kept.py)
SKIP = ("chat_closed", "dashboard/series_store", "dashboard/tiles", "_cache", "lake", "corpus", *(f"raw/{n}" for n in sorted(admins_only.NAMES)))
# relative to data/: live feeds and short-lived provider archives, plus our own records
PRECIOUS = (
    "raw/nap",
    "raw/traffic",
    "raw/plants_live",
    "raw/arso_live",
    "raw/arso_hydro",
    "raw/arso_potresi",
    "raw/meteoalarm",
    "raw/power_cuts",
    "raw/sos112",
    "raw/radioaktivnost",
    "raw/goriva",
    "raw/ecmwf_opendata",
    "raw/lightning",
    "raw/port_koper",
    "raw/maribor_air",
    "raw/ovf_soil",
    "raw/siwn",
    "raw/gorenjska_bike",
    "raw/posocje",
    "raw/sensware",
    "raw/sora_quality",
    "raw/hrastnica",
    "raw/tes_emissions",
    "raw/eimv",
    "raw/bike_share",
    "raw/lpt_parking",
    "raw/ehyd",
    "raw/dhmz",
    "raw/styria_hydro",
    "raw/pc_fvg",
    "raw/icon_eu",
    "raw/nova_gorica_traffic",
    "raw/pis_permits/files/counts_*",  # not the large file beside them
    "jobs",
    "provenance",
)
LOCAL_ONLY = ("private",)  # weekly copy on this machine, never sent to another one
WEEKS = 8
BATCH_BYTES = 150e6  # one tar stream to the backup machine
REMOTE_DIR = "soca-fm-backup/data"
DB_KEEP = 14  # nightly dumps kept on this machine
DB_REMOTE_DIR = "soca-fm-backup/db"
DB_REMOTE_KEEP = 4  # weekly dumps kept on the backup machine
log = logging.getLogger("soca_fm.jobs.backup")


def skipped(rel: str, skip=SKIP) -> bool:
    return rel.endswith(".part") or any(rel == s or rel.startswith(s + "/") for s in skip)


def walk(root: Path, sub: str = "", skip=SKIP):
    """(relative posix path, size, mtime) of the files under root/sub; ``sub`` may end in a pattern of files."""
    if "*" in sub:
        for f in root.glob(sub):
            rel = f.relative_to(root).as_posix()
            if f.is_file() and not skipped(rel, skip):
                yield rel, f.stat().st_size, f.stat().st_mtime
        return
    stack = [root / sub] if sub else [root]
    while stack:
        d = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            rel = Path(e.path).relative_to(root).as_posix()
            if skipped(rel, skip):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    stack.append(Path(e.path))
                elif e.is_file(follow_symlinks=False):
                    st = e.stat()
                    yield rel, st.st_size, st.st_mtime
            except OSError:  # replaced while we looked
                continue


def copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    for i in range(3):
        try:
            shutil.copy2(src, tmp)
            tmp.replace(dst)
            return
        except PermissionError:  # a poller is replacing it right now
            if i == 2:
                raise
            time.sleep(1)


def mirror(src: Path, dst: Path, subs=("",), skip=SKIP, dry: bool = False) -> dict:
    """Copy what is new or changed (size or modification time). Nothing is deleted at ``dst``."""
    n = {"files": 0, "copied": 0, "bytes": 0, "failed": 0}
    for sub in subs:
        for rel, size, mtime in walk(src, sub, skip):
            n["files"] += 1
            out = dst / rel
            try:
                st = out.stat()
                if st.st_size == size and abs(st.st_mtime - mtime) < 2:
                    continue
            except OSError:
                pass
            if not dry:
                try:
                    copy_file(src / rel, out)
                except FileNotFoundError:  # staged poll merged into its day table meanwhile
                    continue
                except OSError as e:
                    n["failed"] += 1
                    log.warning("not copied: %s (%s)", rel, type(e).__name__)
                    continue
            n["copied"] += 1
            n["bytes"] += size
    return n


def week(day: dt.date) -> str:
    y, w, _ = day.isocalendar()
    return f"{y}-W{w:02d}"


def weekly(src: Path, backup: Path, today: dt.date, dry: bool = False) -> dict | None:
    """A full copy of the precious parts once per ISO week; older than WEEKS are removed."""
    root = backup / "weekly"
    target = root / week(today)
    if (target / ".done").exists():
        return None
    n = mirror(src, target, PRECIOUS + LOCAL_ONLY, dry=dry)
    if dry:
        return n
    (target / ".done").write_text(dt.datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    done = sorted(d for d in root.iterdir() if d.is_dir() and (d / ".done").exists())
    for old in done[:-WEEKS]:
        if old.parent == root and old.name[:2] == "20" and "-W" in old.name:  # only our own week folders
            shutil.rmtree(old, ignore_errors=True)
            log.info("weekly copy %s removed", old.name)
    return n


def ssh(command: str, data: bytes | None = None, timeout: float = 1800, stdin=None) -> bytes:
    """Run a command on the backup machine; ``data`` (bytes) or ``stdin`` (an open file) is its input."""
    from ..ingest._arso_net import HOST, SSH, ssh_options

    r = subprocess.run(
        [SSH, *ssh_options(), HOST, command],
        input=data,
        stdin=None if data is not None else stdin or subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if r.returncode:
        raise RuntimeError(f"ssh exit {r.returncode}: {r.stderr.decode('utf-8', 'replace').strip()[-300:]}")
    return r.stdout


def remote_listing(text: str) -> dict[str, tuple[int, float]]:
    out = {}
    for line in text.splitlines():
        p = line.split("\t")
        if len(p) == 3:
            out[p[2][2:] if p[2].startswith("./") else p[2]] = (int(p[0]), float(p[1]))
    return out


def offsite(src: Path, dry: bool = False) -> dict:
    """Send new and changed precious files to the backup machine, a tar stream at a time."""
    q = shlex.quote(REMOTE_DIR)
    have = remote_listing(ssh(f"mkdir -p {q} && cd {q} && find . -type f -printf '%s\\t%T@\\t%p\\n'").decode("utf-8"))
    n = {"files": 0, "copied": 0, "bytes": 0, "failed": 0}
    batch: list[tuple[str, int]] = []

    def send() -> None:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            for rel, _ in batch:
                try:
                    tar.add(str(src / rel), arcname=rel, recursive=False)
                except OSError:  # gone or being replaced: the next run takes it
                    n["failed"] += 1
        ssh(f"tar -xf - -C {q}", data=buf.getvalue())
        batch.clear()

    for sub in PRECIOUS:
        for rel, size, mtime in walk(src, sub):
            n["files"] += 1
            old = have.get(rel)
            if old and old[0] == size and abs(old[1] - mtime) < 2:
                continue
            n["copied"] += 1
            n["bytes"] += size
            if dry:
                continue
            batch.append((rel, size))
            if sum(s for _, s in batch) > BATCH_BYTES:
                send()
    if batch:
        send()
    return n


def dump_command(url: str, program: str = "pg_dump") -> tuple[list[str], dict[str, str], str]:
    """(command, environment, database name) of a dump of the database at ``url``.

    The password goes through the environment, never on the command line. ``program`` may be more
    than a name, e.g. ``docker exec -e PGPASSWORD -i <container> pg_dump`` where PostgreSQL runs in
    a container: host and port then mean the database as seen from inside it.
    """
    u = urllib.parse.urlsplit(url)
    name = u.path.lstrip("/")
    if not (u.hostname and u.username and name):
        raise ValueError("the database address must name a host, a user and a database")
    cmd = [
        *shlex.split(program),
        "-h",
        u.hostname,
        "-p",
        str(u.port or 5432),
        "-U",
        urllib.parse.unquote(u.username),
        "--no-password",
        "-Fc",
        "-Z",
        "6",
        name,
    ]
    return cmd, {"PGPASSWORD": urllib.parse.unquote(u.password or "")}, name


def database(url: str, backup: Path, today: dt.date, program: str = "pg_dump", keep: int = DB_KEEP) -> Path:
    """Dump the database into <backup>/db and keep the newest ``keep`` dumps. Returns today's file."""
    cmd, env, name = dump_command(url, program)
    out = backup / "db" / f"{name}-{today:%Y-%m-%d}.dump"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".part")
    try:
        with tmp.open("wb") as f:
            r = subprocess.run(
                cmd,
                stdout=f,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                timeout=6 * 3600,
                env={**os.environ, **env},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        if r.returncode or not tmp.stat().st_size:
            raise RuntimeError(f"pg_dump exit {r.returncode}: {r.stderr.decode('utf-8', 'replace').strip()[-300:]}")
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    for old in dumps(backup, name)[:-keep]:
        old.unlink()
        log.info("database dump %s removed", old.name)
    return out


def dumps(backup: Path, name: str) -> list[Path]:
    """Our dumps of this database, oldest first."""
    return sorted(p for p in (backup / "db").glob(f"{name}-20??-??-??.dump"))


def offsite_database(dump: Path, today: dt.date, keep: int = DB_REMOTE_KEEP) -> bool:
    """Once per ISO week send a dump to the backup machine. True if one was sent."""
    q = shlex.quote(DB_REMOTE_DIR)
    name = dump.name.rsplit("-", 3)[0]
    target = f"{name}-{week(today)}.dump"
    have = ssh(f"mkdir -p {q} && ls -1 {q}").decode("utf-8").split()
    if target in have:
        return False
    t = shlex.quote(f"{DB_REMOTE_DIR}/{target}")
    with dump.open("rb") as f:
        ssh(f"cat > {t}.part && mv {t}.part {t}", stdin=f, timeout=6 * 3600)
    old = sorted(x for x in have if x.startswith(f"{name}-20") and x.endswith(".dump") and "-W" in x)
    for x in (old + [target])[:-keep]:
        ssh("rm -f " + shlex.quote(f"{DB_REMOTE_DIR}/{x}"))
    return True


def _say(what: str, n: dict, t0: float) -> None:
    log.info(
        "%s: %d files, %d copied (%.1f MB), %d not copied, %.0f s",
        what,
        n["files"],
        n["copied"],
        n["bytes"] / 1e6,
        n["failed"],
        time.time() - t0,
    )


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    dry = "--dry-run" in argv
    where = C.setting("SOCA_FM_BACKUP_DIR")
    if not where:
        log.error("SOCA_FM_BACKUP_DIR is not set: nothing is backed up")
        return 1
    backup, data, bad = Path(where), C.DATA_DIR, 0
    if backup.resolve() == data.resolve() or data.resolve() in backup.resolve().parents:
        log.error("the backup folder must not be inside the data folder")
        return 1
    t0 = time.time()
    n = mirror(data, backup / "data", dry=dry)
    _say("mirror", n, t0)
    if n["failed"] > 20:  # a few files change under our hands every run
        log.error("mirror: %d files could not be copied", n["failed"])
        bad += 1
    secrets = C.PROJECT_ROOT / "configs" / "secrets.env"
    if secrets.exists() and not dry:
        copy_file(secrets, backup / "secrets" / "secrets.env")
    t0 = time.time()
    w = weekly(data, backup, dt.date.today(), dry)
    if w:
        _say("weekly copy " + week(dt.date.today()), w, t0)
    owner, dump = C.setting("SOCA_FM_DATABASE_OWNER_URL"), None
    if owner and not dry:
        t0 = time.time()
        try:
            dump = database(owner, backup, dt.date.today(), C.setting("SOCA_FM_PG_DUMP", "pg_dump"))
            log.info("database: %s, %.1f MB, %.0f s", dump.name, dump.stat().st_size / 1e6, time.time() - t0)
        except Exception as e:
            log.error("database dump failed: %s", C.clean(f"{type(e).__name__}: {e}"))
            bad += 1
    from ..ingest._arso_net import HOST

    if HOST and "--no-offsite" not in argv:
        t0 = time.time()
        try:
            _say("off-site copy on " + HOST.split("@")[-1], offsite(data, dry), t0)
            if dump and offsite_database(dump, dt.date.today()):
                log.info("database: this week's dump sent to %s", HOST.split("@")[-1])
        except Exception as e:
            log.error("off-site copy failed: %s", C.clean(f"{type(e).__name__}: {e}"))
            bad += 1
    if not dry:
        C.write_json(C.JOBS / "backup_run.json", {"at": time.time(), "ok": not bad, "mirror": n})
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
