"""Random secrets and what is stored of them.

Every secret we hand out (session id, API token, invitation, login state) is 32 random bytes; the
database holds only its SHA-256. A fast hash is right here, unlike for passwords: the input has 256
bits of entropy and cannot be guessed.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets

TOKEN_PREFIX = "soca_"  # API tokens are recognisable in a leak scan


def new(prefix: str = "") -> str:
    return prefix + secrets.token_urlsafe(32)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def same(a: str, b: str) -> bool:
    """Comparison in constant time."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def address(ip: str | None) -> str | None:
    """A client address as the database takes it (``inet``); what is not an address is None."""
    try:
        return str(ipaddress.ip_address(ip)) if ip else None
    except ValueError:
        return None
