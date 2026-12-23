"""The licence register (plan 17 step 30): one row per source, from what the connectors say.

    python -m soca_fm.registry licences            write docs/LICENCES.md
    python -m soca_fm.registry licences --check    fail when the file is not current (run by the tests)

What may be done with a source follows from two facts only: its class (``sources.ACCESS``) and
whether its connector names something still to settle (``PROVENANCE["watch"]``). A source with an
open question is never ``public`` and is never given in bulk.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import sources

PATH = Path(__file__).resolve().parents[3] / "docs" / "LICENCES.md"

WHO = {
    "public": "everybody",
    "restricted": "people with a grant for the source",
    "internal": "the team only",
}

HEAD = """# Licence register

*Written by `python -m soca_fm.registry licences` from the connectors (`PROVENANCE`) and from
`registry/sources.py` (`ACCESS`). Do not edit by hand: change the connector or the class, then write
the file anew. A test fails when it is not current.*

- **Shown to**: who sees the data of the source on the site and through the API.
- **In bulk**: whether whole files of the source may be given for download. Only for sources that are
  public and have nothing left to settle.
- **To settle**: the open question, in the connector's words. Until it is answered in writing by the
  publisher, the source stays at most `restricted` (plan 17 step 31).

Commercial re-use is not decided here: it follows from each licence, and where the licence is not
stated it is not allowed.
"""


TAIL = """
**Work made from the Copernicus DEM** (the pictures of Nanos on the dashboard of the burja, D-150, and of the
Ljubljana basin, D-189) carries this
notice: "produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018
provided under COPERNICUS by the European Union and ESA; all rights reserved". The organisations in charge of the
Copernicus programme by law or by delegation do not incur any liability for any use of the Copernicus WorldDEM-30.
"""


def register() -> list[dict[str, Any]]:
    """One row per source, sorted by name."""
    rows = []
    for name, module in sorted(sources.modules().items()):
        row = sources.describe(name, module)
        cls = row["access_class"]
        rows.append(
            {
                "name": name,
                "publisher": row["publisher"],
                "licence": row["licence"],
                "licence_url": row["licence_url"],
                "attribution": row["attribution"],
                "access_class": cls,
                "reason": sources.ACCESS.get(name, ("", "not listed: restricted until it is"))[1],
                "shown_to": WHO[cls],
                "bulk": cls == "public" and not row["watch"],
                "watch": row["watch"],
            }
        )
    return rows


def _cell(text: object) -> str:
    return " ".join(str(text or "").split()).replace("|", "\\|")


def markdown() -> str:
    rows = register()
    out = [
        HEAD,
        f"{len(rows)} sources: "
        + ", ".join(f"{sum(r['access_class'] == c for r in rows)} {c}" for c in ("public", "restricted", "internal"))
        + f"; {sum(bool(r['watch']) for r in rows)} with something to settle.",
        "",
    ]
    out += [
        "| Source | Publisher | Licence | Attribution to print | Class | Shown to | In bulk | To settle |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        licence = _cell(r["licence"]) or "not recorded"
        if r["licence_url"]:
            licence = f"[{licence}]({r['licence_url']})"
        cells = [
            f"`{r['name']}`",
            _cell(r["publisher"]),
            licence,
            _cell(r["attribution"]),
            f"{r['access_class']}: {_cell(r['reason'])}",
            r["shown_to"],
            "yes" if r["bulk"] else "no",
            _cell(r["watch"]),
        ]
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n" + TAIL


def write(path: Path = PATH) -> Path:
    path.write_text(markdown(), encoding="utf-8", newline="\n")
    return path


def current(path: Path = PATH) -> bool:
    return path.exists() and path.read_text(encoding="utf-8").replace("\r\n", "\n") == markdown()
