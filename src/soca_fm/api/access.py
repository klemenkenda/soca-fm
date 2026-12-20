"""Who asks: the names of ``soca_fm.auth`` (plan 17) that the API uses, in one place.

The rest of the API imports ``Access``, ``AuthError``, ``resolve`` and ``SESSION_COOKIE`` from here.
"""

from __future__ import annotations

from soca_fm.auth import SESSION_COOKIE, Access, AuthError, resolve

__all__ = ["SESSION_COOKIE", "Access", "AuthError", "resolve"]
