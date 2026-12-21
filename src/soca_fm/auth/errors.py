"""What can go wrong, without any HTTP in it. The API maps these to answers (plan 08)."""

from __future__ import annotations


class AuthError(Exception):
    """The credentials that were shown are not valid (the API answers 401)."""


class LoginRefused(AuthError):
    """A login did not end in a session. One message for every cause: the caller learns nothing from it."""

    def __init__(self, reason: str = "") -> None:
        super().__init__("Login refused.")
        self.reason = reason  # for the audit log and the tests, never for the answer


class WeakPassword(ValueError):
    """A new password that is not taken. ``reason``: ``short``, ``long``, ``login`` or ``common``."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"weak password: {reason}")
        self.reason = reason


class Forbidden(Exception):
    """The caller is known but may not do this (the API answers 403, or 404 for data)."""
