"""How much a provider's answer may grow when it is unpacked (plan 17 step 23).

A small archive can unpack to more than the machine's memory. Connectors unpack what providers
sent through these functions, which stop at a limit instead of filling the memory:

    limits.member(z, name)       one file of a zip archive
    limits.gunzip(payload)       a gzip body
    limits.check(payload, what)  a body that is parsed whole (XML)

The limits are far above anything a provider sends today (the largest: a year of accidents,
about 60 MB unpacked). ``TooLarge`` is a ``ValueError``: a connector treats it as an answer it
cannot read.
"""

from __future__ import annotations

import zipfile
import zlib

MIB = 1 << 20
MAX_MEMBER = 1024 * MIB  # one unpacked file
MAX_PARSED = 256 * MIB  # a document that is parsed in memory as a whole


class TooLarge(ValueError):
    """An answer larger than anything we expect from a provider."""


def check(payload: bytes | str, what: str = "document", max_bytes: int = MAX_PARSED) -> None:
    if len(payload) > max_bytes:
        raise TooLarge(f"{what}: {len(payload) // MIB} MiB, more than the {max_bytes // MIB} MiB allowed")


def member(z: zipfile.ZipFile, name: str, max_bytes: int = MAX_MEMBER) -> bytes:
    """``z.read(name)``, refused beyond ``max_bytes``. The size the archive declares is not
    trusted: reading stops at the limit."""
    if z.getinfo(name).file_size > max_bytes:
        raise TooLarge(f"{name}: declares {z.getinfo(name).file_size // MIB} MiB unpacked")
    with z.open(name) as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise TooLarge(f"{name}: unpacks to more than {max_bytes // MIB} MiB")
    return data


def gunzip(payload: bytes, max_bytes: int = MAX_MEMBER) -> bytes:
    """``gzip.decompress(payload)``, refused beyond ``max_bytes``."""
    out, rest = [], payload
    left = max_bytes + 1
    while rest:
        unpacker = zlib.decompressobj(wbits=31)
        part = unpacker.decompress(rest, left)
        left -= len(part)
        out.append(part)
        if left <= 0 or unpacker.unconsumed_tail:
            raise TooLarge(f"a gzip body unpacks to more than {max_bytes // MIB} MiB")
        if not unpacker.eof:
            raise EOFError("the gzip body ends before its end marker")
        rest = unpacker.unused_data.lstrip(b"\x00")  # a body may hold several members, as gzip.decompress accepts
    return b"".join(out)


__all__ = ["MAX_MEMBER", "MAX_PARSED", "TooLarge", "check", "gunzip", "member"]
