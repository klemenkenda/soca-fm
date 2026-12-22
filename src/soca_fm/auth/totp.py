"""The second factor (plan 17 step 9): a six-digit code from an authenticator app, RFC 6238.

For the roles ``operator`` and ``admin``, and optional (D-109): a person sets it up on the page of the
own account. Who has done so gives a code at every login, whichever way they came; until then the
session acts as an ``analyst`` (``Access.pending_role`` says what it waits for): it sees what the
person's grants allow and can change nothing an operator or admin can. With the setting
``SOCA_FM_REQUIRE_SECOND_FACTOR=1`` nobody of these roles gets in without one.

- The key is made when the page is opened and shown again only until it is confirmed with a code.
- A person who gave the code can turn it off again (``off``).
- A code works once: the time step of the last accepted code is kept.
- A lost phone: an admin, or the command line, resets the key (``reset``); the person
  can set it up again.

The key is stored as it is, in ``app_user``, which the read-only role cannot read. Somebody who
reads that table holds the database, and with it everything the second factor guards.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import Any
from urllib.parse import quote

import psycopg

from . import audit
from .access import SECOND_FACTOR_ROLES, Access
from .errors import Forbidden
from .request import Limiter

Conn = psycopg.Connection[Any]

STEP = 30  # seconds a code lasts
DRIFT = 1  # steps before and after now that are accepted: the phone's clock may be off by 30 s
ISSUER = "SOCA-DT"

limiter = Limiter(limit=5)  # tries per minute per account: 10^6 codes cannot be walked through


def new_key() -> str:
    """160 random bits in base32, as authenticator apps take it."""
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code(key: str, step: int) -> str:
    """The code of one time step (RFC 4226 with SHA-1, six digits: what every app implements)."""
    mac = hmac.new(base64.b32decode(key), struct.pack(">Q", step), hashlib.sha1).digest()
    at = mac[-1] & 0x0F
    return f"{(struct.unpack('>I', mac[at : at + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def step_of(key: str, given: str, now: float | None = None) -> int | None:
    """The time step whose code this is, among those accepted now; None when it is none of them."""
    given = given.replace(" ", "")
    if len(given) != 6 or not given.isdigit():
        return None
    current = int((time.time() if now is None else now) // STEP)
    found = None
    for step in range(current - DRIFT, current + DRIFT + 1):  # no early exit: the same work for every code
        if hmac.compare_digest(code(key, step), given):
            found = step
    return found


def uri(key: str, login: str) -> str:
    """What an authenticator app opens or reads from a QR code."""
    return f"otpauth://totp/{quote(ISSUER)}:{quote(login)}?secret={key}&issuer={quote(ISSUER)}"


def _own_session(access: Access) -> int:
    if access.via != "session" or access.user_id is None or access.session is None:
        raise Forbidden("The second factor is given by a person who is logged in.")
    return access.user_id


def state(conn: Conn, access: Access) -> str:
    """``none``: not for this role. ``enrol``: no confirmed key yet. ``due``: the session waits for a
    code. ``ok``: given."""
    user_id = _own_session(access)
    row = conn.execute("SELECT role, totp_confirmed FROM app_user WHERE user_id = %s", [user_id]).fetchone()
    if row is None or row[0] not in SECOND_FACTOR_ROLES:
        return "none"
    if row[1] is None:
        return "enrol"
    return "ok" if access.pending_role is None else "due"


def enrol(conn: Conn, access: Access) -> str:
    """The key to put into the app, for somebody without a confirmed one. Asking again gives the
    same key, so that a page shown twice does not undo the app's setup."""
    user_id = _own_session(access)
    row = conn.execute(
        "SELECT totp_secret, totp_confirmed FROM app_user WHERE user_id = %s FOR UPDATE", [user_id]
    ).fetchone()
    if row is None or row[1] is not None:
        raise Forbidden("There is a confirmed key already; an admin can reset it.")
    if row[0]:
        return str(row[0])
    key = new_key()
    conn.execute("UPDATE app_user SET totp_secret = %s, totp_step = NULL WHERE user_id = %s", [key, user_id])
    audit.write(conn, user_id, "second_factor.enrol", f"user:{user_id}")
    return key


def give(conn: Conn, access: Access, given: str, ip: str | None = None, now: float | None = None) -> bool:
    """Check a code for the caller's session. True: the session now has the person's full role, and a
    key that was new is confirmed. False: wrong, used before, or too many tries. The caller commits."""
    user_id = _own_session(access)
    if not limiter.allow(f"user:{user_id}"):
        audit.write(conn, user_id, "second_factor.refused", f"user:{user_id}", {"reason": "too many tries"}, ip)
        return False
    row = conn.execute(
        "SELECT totp_secret, totp_step FROM app_user WHERE user_id = %s AND enabled FOR UPDATE", [user_id]
    ).fetchone()
    step = step_of(row[0], given, now) if row and row[0] else None
    if step is None or (row is not None and row[1] is not None and step <= row[1]):
        audit.write(conn, user_id, "second_factor.refused", f"user:{user_id}", None, ip)
        return False
    conn.execute(
        "UPDATE app_user SET totp_step = %s, totp_confirmed = coalesce(totp_confirmed, now()) WHERE user_id = %s",
        [step, user_id],
    )
    conn.execute("UPDATE user_session SET second_factor = now() WHERE id_hash = %s", [access.session])
    audit.write(conn, user_id, "second_factor.ok", f"user:{user_id}", None, ip)
    return True


def off(conn: Conn, access: Access) -> None:
    """The person turns the own second factor off, from a session in which its code was given."""
    user_id = _own_session(access)
    if access.pending_role is not None:
        raise Forbidden("Give the second factor first.")
    _forget(conn, user_id)
    audit.write(conn, user_id, "second_factor.off", f"user:{user_id}")


def _forget(conn: Conn, user_id: int) -> int:
    return conn.execute(
        "UPDATE app_user SET totp_secret = NULL, totp_confirmed = NULL, totp_step = NULL WHERE user_id = %s", [user_id]
    ).rowcount


def reset(conn: Conn, by: Access, user_id: int) -> None:
    """Forget the key of an account (a lost phone). Its sessions end; the person can set it up again."""
    if not by.has_role("admin"):
        raise Forbidden("Only an admin resets a second factor.")
    if _forget(conn, user_id) == 0:
        raise LookupError(f"no account {user_id}")
    conn.execute("DELETE FROM user_session WHERE user_id = %s", [user_id])
    audit.write(conn, by.user_id, "second_factor.reset", f"user:{user_id}")
