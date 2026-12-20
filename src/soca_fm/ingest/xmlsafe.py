"""Parsing XML that somebody else wrote (plan 17 step 23).

``fromstring`` is ``defusedxml``'s: it refuses a document that declares entities (the "billion
laughs" and the reading of local files through external entities), which the standard parser expands.

Every connector parses through this module, so there is one place to look. If the package is not
installed, the standard parser is used and a warning is logged at every start: a machine that was
updated without installing the package must go on collecting, because a missed poll cannot be
fetched again, and it must say so until somebody installs it (DEPLOYMENT.md §2).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from xml.etree.ElementTree import Element

from . import limits

log = logging.getLogger(__name__)

_parse: Callable[[bytes | str], Element]
try:
    from defusedxml.ElementTree import fromstring as _parse

    DEFUSED = True
except ImportError:  # pragma: no cover - the tests run with the package
    from xml.etree.ElementTree import fromstring as _parse

    DEFUSED = False
    log.warning(
        "defusedxml is not installed: XML feeds are parsed by the standard parser. "
        "Install the packages of pyproject.toml (DEPLOYMENT.md, Deploy a change)."
    )


def fromstring(text: bytes | str) -> Element:
    """The root of a document a provider sent. Refuses entity declarations and documents too
    large to be a feed (``limits.MAX_PARSED``)."""
    limits.check(text, "XML document")
    return _parse(text)


__all__ = ["DEFUSED", "Element", "fromstring"]
