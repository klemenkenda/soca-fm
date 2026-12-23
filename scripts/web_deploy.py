"""Puts a new build of ``web/`` into use without a moment in which the site is broken.

``npm run build`` empties the folder that is being served. This script builds beside it, adds the new files, and
exchanges ``index.html`` last, in one step. The files of earlier builds stay for pages that are still open:

    python scripts/web_deploy.py            # build, put into use, delete what is old
    python scripts/web_deploy.py --dry      # build, then only say what would be copied and deleted

Which files a build had is kept in ``web/dist-builds/<time>.json``, outside what is served. A file under ``assets`` is
deleted when no build that was in use in the last 14 days has it. Files outside ``assets`` are never deleted. Run ``npm ci`` before it when the packages changed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
KEEP = dt.timedelta(days=14)
STAMP = "%Y%m%dT%H%M%SZ"


def files_of(folder: Path) -> set[str]:
    """The assets of a build, as paths below its folder."""
    return {p.relative_to(folder).as_posix() for p in (folder / "assets").rglob("*") if p.is_file()}


def builds(records: Path) -> list[tuple[dt.datetime, set[str]]]:
    """Every build and when it came into use, the oldest first."""
    out = []
    for p in sorted(records.glob("*.json")):
        out.append((dt.datetime.strptime(p.stem, STAMP).replace(tzinfo=dt.UTC), set(json.loads(p.read_text("utf-8")))))
    return out


def old_files(there: set[str], known: list[tuple[dt.datetime, set[str]]], now: dt.datetime) -> set[str]:
    """Those of no build in use since ``now - KEEP``; a build was in use until the next one came."""
    needed: set[str] = set()
    for i, (_, files) in enumerate(known):
        if i == len(known) - 1 or known[i + 1][0] > now - KEEP:
            needed |= files
    return there - needed if known else set()


def put(new: Path, live: Path, now: dt.datetime, dry: bool = False) -> dict[str, int]:
    """Takes the build in ``new`` into use in ``live``."""
    if not (new / "index.html").is_file() or not files_of(new):
        raise SystemExit(f"{new} holds no complete build; nothing was changed")
    records = live.with_name("dist-builds")
    known = builds(records)
    before = files_of(live)
    if not known and before:  # the first time: what lies there counts as one build, in use until now
        known = [(now - dt.timedelta(seconds=1), before)]
    added = files_of(new) - before
    known.append((now, files_of(new)))
    old = old_files(before | files_of(new), known, now)
    if dry:
        return {"added": len(added), "deleted": len(old)}

    records.mkdir(parents=True, exist_ok=True)
    for at, files in known:
        (records / f"{at.strftime(STAMP)}.json").write_text(json.dumps(sorted(files)), "utf-8")
    for p in sorted(new.rglob("*")):
        to = live / p.relative_to(new)
        if p.is_file() and p != new / "index.html":
            to.parent.mkdir(parents=True, exist_ok=True)
            part = to.with_name(to.name + ".part")
            shutil.copyfile(p, part)
            os.replace(part, to)
    shutil.copyfile(new / "index.html", live / "index.html.part")
    os.replace(live / "index.html.part", live / "index.html")
    # only now, with the new page in use
    for name in old:
        (live / name).unlink(missing_ok=True)
    for i, (at, _) in enumerate(known[:-1]):
        if known[i + 1][0] <= now - KEEP:
            (records / f"{at.strftime(STAMP)}.json").unlink(missing_ok=True)
    return {"added": len(added), "deleted": len(old)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry", action="store_true", help="build, but leave the site as it is")
    dry = parser.parse_args().dry
    new = WEB / "dist-new"  # not in git, like every build
    npx = shutil.which("npx") or sys.exit("npx is not on the path: Node is needed")
    for command in (["tsc", "--noEmit"], ["vite", "build", "--outDir", "dist-new", "--emptyOutDir"]):
        if subprocess.run([npx, *command], cwd=WEB, check=False).returncode:
            sys.exit(f"{command[0]} failed; the site was not touched")
    done = put(new, WEB / "dist", dt.datetime.now(dt.UTC), dry)
    print(f"{'would be ' if dry else ''}in use: {done['added']} files added, {done['deleted']} old ones deleted")


if __name__ == "__main__":
    main()
