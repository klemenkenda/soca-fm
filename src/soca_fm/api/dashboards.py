"""The dashboards of plan 16 come from files: ``web/dashboards/<slug>.json``.

    python -m soca_fm.api.dashboards sync           files into the table ``dashboard``
    python -m soca_fm.api.dashboards sync --force   also over what somebody saved in the editor

A file holds what ``PUT /dashboards/{slug}`` takes, without ``version``, and is checked by the same model; a series
is named by its key (``series_key``), which is the same in every database, and gets its number here. A
dashboard that somebody changed in the editor is left as it is, and said so: the change is brought into
the file, or thrown away with ``--force`` (the last 20 versions stay).
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg

from soca_fm.store import db
from soca_fm.store.queries import dashboards as queries

from .access import Access
from .models import DashboardChange

log = logging.getLogger(__name__)
FOLDER = Path(__file__).resolve().parents[3] / "web" / "dashboards"
WHO = "file"  # who saved a version that came from a file


def read(path: Path, number: Callable[[str], int | None] = lambda key: 1) -> DashboardChange:
    """The document of a file. ``number`` gives the ``series_id`` of a key; KeyError when there is none."""
    document = json.loads(path.read_text(encoding="utf-8"))
    for widget in document["spec"]["widgets"].values():
        if key := widget.pop("series_key", None):
            widget["series"] = number(key)
            if widget["series"] is None:
                raise KeyError(key)
    return DashboardChange.model_validate({**document, "version": 0})


def sync(conn: psycopg.Connection[Any], folder: Path = FOLDER, force: bool = False) -> dict[str, str]:
    """{slug: made | changed | same | edited by somebody, left | series missing, left | not public, left}"""
    access, done = Access.system(), {}

    def number(key: str) -> int | None:
        return queries.series_number(conn, access, key)

    for path in sorted(folder.glob("*.json")):
        slug = path.stem
        try:
            new = read(path, number)
        except KeyError as missing:
            done[slug] = "series missing, left"
            log.warning("[dashboards] %s: this database has no series %s", slug, missing)
            continue
        if new.access_class == "public" and (closed := queries.hidden_from(conn, Access(), new.spec.series())):
            done[slug] = "not public, left"
            log.warning("[dashboards] %s is for everybody and names series that are not: %s", slug, closed)
            continue
        values: dict[str, Any] = {
            "title_en": new.title_en,
            "title_sl": new.title_sl,
            "access_class": new.access_class,
            "spec": new.spec.model_dump(mode="json", exclude_none=True),
        }
        old = queries.dashboard(conn, access, slug)
        if old is not None and all(old[k] == v for k, v in values.items()):
            done[slug] = "same"
            continue
        if old is not None and not force:
            last = queries.versions(conn, access, slug)
            if last and last[0]["saved_by"] != WHO:
                done[slug] = "edited by somebody, left"
                log.warning("[dashboards] %s was changed in the editor: left as it is", slug)
                continue
        queries.save(conn, access, slug, **values, edited=old["version"] if old else 0, who=WHO)
        done[slug] = "changed" if old else "made"
    return done


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m soca_fm.api.dashboards")
    command = parser.add_subparsers(dest="command", required=True).add_parser("sync")
    command.add_argument("--force", action="store_true", help="also over what somebody saved in the editor")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with db.connect() as conn:
        for slug, what in sync(conn, force=args.force).items():
            log.info("%s: %s", slug, what)


if __name__ == "__main__":
    main()
