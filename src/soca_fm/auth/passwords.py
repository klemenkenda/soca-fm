"""Passwords of our own, for people without a Google or GitHub account.

A password is chosen by its person: through the one-time link of an invitation, on the account page,
or typed at the command line. Nobody else ever knows it, an admin included. The database holds a
salted scrypt hash. A wrong login name costs the same work as a wrong password, and tries are
limited per account as well as per address.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
from typing import Any

import psycopg

from . import audit, secret
from .access import Access
from .errors import Forbidden, WeakPassword
from .request import Limiter

Conn = psycopg.Connection[Any]

SHORTEST, LONGEST = 10, 200
LOG_N, R, P = 15, 8, 1  # 32 MB and some 0.1 s for one guess
_MAXMEM = 128 * 1024 * 1024
_slots = threading.BoundedSemaphore(4)  # hashes at a time, so that a flood of logins does not eat the memory

limiter = Limiter(limit=10, window=900)  # tries per account in a quarter of an hour, from anywhere

# what everybody tries first, compared without case, digits at the end and punctuation
_COMMON = frozenset(
    [
        "password",
        "passw0rd",
        "p@ssw0rd",
        "geslo",
        "mojegeslo",
        "qwertz",
        "qwertzuiop",
        "qwerty",
        "qwertyuiop",
        "asdfghjkl",
        "letmein",
        "welcome",
        "iloveyou",
        "administrator",
        "admin",
        "slovenija",
        "ljubljana",
        "changeme",
    ]
)


def _scrypt(password: str, salt: bytes, log_n: int, r: int, p: int) -> bytes:
    with _slots:
        return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=1 << log_n, r=r, p=p, maxmem=_MAXMEM, dklen=32)


def make(password: str) -> str:
    """What is stored: the parameters, the salt and the hash."""
    salt = secrets.token_bytes(16)
    done = _scrypt(password, salt, LOG_N, R, P)
    return f"scrypt${LOG_N}${R}${P}${base64.b64encode(salt).decode()}${base64.b64encode(done).decode()}"


_NOBODY = f"scrypt${LOG_N}${R}${P}${base64.b64encode(bytes(16)).decode()}${base64.b64encode(bytes(32)).decode()}"


def matches(password: str, stored: str | None) -> bool:
    """Whether this is the password. Without a stored one the same work is done, and the answer is no."""
    kind, log_n, r, p, salt, wanted = (stored or _NOBODY).split("$")
    if kind != "scrypt":
        return False
    done = _scrypt(password[: LONGEST + 1], base64.b64decode(salt), int(log_n), int(r), int(p))
    return hmac.compare_digest(done, base64.b64decode(wanted)) and stored is not None


def check(password: str, login: str) -> None:
    """Raise WeakPassword with the reason: ``short``, ``long``, ``login`` or ``common``."""
    if len(password) < SHORTEST:
        raise WeakPassword("short")
    if len(password) > LONGEST:
        raise WeakPassword("long")
    folded = password.casefold()
    if login.casefold() in folded:
        raise WeakPassword("login")
    if folded.strip("0123456789.,!?*-_ ") in _COMMON or len(set(folded)) < 4 or folded in "01234567890123456789":
        raise WeakPassword("common")


def put(conn: Conn, who: Access | int | None, user_id: int, password: str, ip: str | None = None) -> None:
    """Store a new password after checking it. Every session of the account ends: a password is also
    changed because somebody else knew the old one. The caller has made sure that ``who`` may do it."""
    row = conn.execute("SELECT login FROM app_user WHERE user_id = %s", [user_id]).fetchone()
    if row is None:
        raise LookupError(f"no account {user_id}")
    check(password, row[0])
    conn.execute(
        "UPDATE app_user SET password_hash = %s, password_set = now() WHERE user_id = %s", [make(password), user_id]
    )
    conn.execute("DELETE FROM user_session WHERE user_id = %s", [user_id])
    audit.write(conn, who, "password.set", f"user:{user_id}", None, ip)


def change(conn: Conn, access: Access, current: str | None, new: str, ip: str | None = None) -> bool:
    """A logged-in person changes the password, or chooses a first one. False: the current one is wrong.
    The person's other sessions end, this one goes on. The caller commits on both answers."""
    if access.via != "session" or access.user_id is None or access.session is None:
        raise Forbidden("A password is changed by a person who is logged in.")
    if access.pending_role is not None:
        raise Forbidden("Give the second factor first.")
    row = conn.execute("SELECT login, password_hash FROM app_user WHERE user_id = %s", [access.user_id]).fetchone()
    assert row is not None
    check(new, row[0])
    if row[1] is not None and not (limiter.allow(f"user:{access.user_id}") and matches(current or "", row[1])):
        audit.write(conn, access, "password.refused", f"user:{access.user_id}", None, ip)
        return False
    conn.execute(
        "UPDATE app_user SET password_hash = %s, password_set = now() WHERE user_id = %s", [make(new), access.user_id]
    )
    conn.execute("DELETE FROM user_session WHERE user_id = %s AND id_hash <> %s", [access.user_id, access.session])
    audit.write(conn, access, "password.set", f"user:{access.user_id}", None, secret.address(ip))
    return True
