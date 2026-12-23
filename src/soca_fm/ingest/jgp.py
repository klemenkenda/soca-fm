"""GURS's download application JGP (https://ipi.eprostor.gov.si/jgp/): the whole country's files
of a register, as GURS prepares them about weekly.

The application's own interface is used as the application uses it: ``<product>/result`` names
the prepared file and its date, ``<product>/file`` gives a short-lived address of it. Used by the
connectors ``gurs_kgi`` (cadastre of public infrastructure), ``gurs_kn`` (buildings), ``gurs_rn`` (register of
addresses) and ``gurs_etn`` (property sales, a file per ``year``).
A file is kept under the date in its name, ``<layer>_<yyyymmdd>.zip``; a file of that date on disk
is not fetched again, so nothing on disk is overwritten.
"""

from __future__ import annotations

import logging
import re
import tempfile
from collections.abc import Callable
from typing import IO, Any

from .common import save_raw, source_dir

BASE = "https://ipi.eprostor.gov.si/jgp-service-api/display-views/groups/"
FILTER = {"filterParam": "DRZAVA", "filterValue": "1"}  # the whole country
_DATE = re.compile(r"_(\d{8})\.zip$")
log = logging.getLogger(__name__)


class NotPrepared(RuntimeError):
    """GURS has no such file (now)."""


def api(group: int) -> str:
    """The address of one group's composite products."""
    return f"{BASE}{group}/composite-products/"


def file_name(layer: str, published: str) -> str:
    return f"{layer}_{published}.zip"


def _params(year: int | None) -> dict[str, str]:
    return FILTER if year is None else {**FILTER, "filterYear": str(year)}


def prepared(sess: Any, source: str, url: str, layer: str, year: int | None = None) -> tuple[str, int | None]:
    """(the date in the name of the file GURS has prepared, its size in bytes). ``url`` is the
    product's address, ``.../composite-products/<id>/``."""
    r = sess.get(url + "result", params=_params(year), timeout=120)
    if r.status_code == 404:
        raise NotPrepared(f"[{source}] {layer}: no prepared file (404)")
    r.raise_for_status()
    js = r.json()
    name = str((js.get("file") or {}).get("name") or "")
    m = _DATE.search(name)
    if js.get("statusText") != "OK" or not m:
        raise RuntimeError(f"[{source}] {layer}: no prepared file ({js.get('statusText')!r}, {name!r})")
    size = js.get("fileSize")
    return m.group(1), int(size) if size else None


def fetch(
    sess: Any,
    source: str,
    url: str,
    layer: str,
    keep: Callable[[IO[bytes]], bytes] = lambda f: f.read(),
    year: int | None = None,
) -> str | None:
    """Download the prepared file of one product unless it is on disk. Returns the file name
    written, None when it was there already. ``keep`` makes the bytes that are kept out of the downloaded
    file, which itself lies in a temporary file only."""
    published, size = prepared(sess, source, url, layer, year)
    name = file_name(layer, published)
    if (source_dir(source) / "files" / name).exists():
        log.info("[%s] %s: %s is on disk already", source, layer, name)
        return None
    r = sess.get(url + "file", params=_params(year), timeout=120)
    r.raise_for_status()
    with tempfile.TemporaryFile() as tmp:
        with sess.get(r.json()["url"], stream=True, timeout=900) as f:
            f.raise_for_status()
            for block in f.iter_content(1 << 20):
                tmp.write(block)
        if size is not None and size != tmp.tell():
            raise RuntimeError(f"[{source}] {layer}: {tmp.tell()} bytes read, {size} announced")
        tmp.seek(0)
        data = keep(tmp)
    save_raw(data, source, name)
    log.info("[%s] %s: %s, %.1f MB", source, layer, name, len(data) / 1e6)
    return name
