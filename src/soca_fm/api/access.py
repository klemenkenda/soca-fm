"""Who asks. The real thing is ``soca_fm.auth`` (plan 17 part 1); until that package is merged a
stand-in with the same names lets the API be built and tested: everybody is anonymous and sees
public data only. Delete the stand-in below when ``soca_fm.auth`` is on main.

The rest of the API imports ``Access``, ``AuthError``, ``resolve`` and ``SESSION_COOKIE`` from here.
"""

from __future__ import annotations

import dataclasses
from typing import Any

try:
    from soca_fm.auth import SESSION_COOKIE, Access, AuthError, resolve

    STAND_IN = False
except ImportError:
    STAND_IN = True
    SESSION_COOKIE = "__Host-sid"
    CLASSES = ("public", "restricted", "internal")
    ROLES = ("viewer", "analyst", "operator", "admin")

    class AuthError(Exception):  # type: ignore[no-redef, unused-ignore]
        """The credentials shown are not good (answer 401)."""

    @dataclasses.dataclass(frozen=True)
    class Access:  # type: ignore[no-redef, unused-ignore]
        user_id: int | None = None
        login: str | None = None
        role: str | None = None
        via: str = "anonymous"
        scopes: frozenset[str] = frozenset({"read"})
        classes: frozenset[str] = frozenset({"public"})
        restricted_sources: frozenset[int] = frozenset()
        internal_sources: frozenset[int] = frozenset()
        everything: bool = False
        clear_cookie: bool = False

        @classmethod
        def anonymous(cls, clear_cookie: bool = False) -> Access:
            return cls(clear_cookie=clear_cookie)

        @classmethod
        def system(cls) -> Access:
            return cls(via="system", classes=frozenset(CLASSES), everything=True)

        @property
        def is_anonymous(self) -> bool:
            return self.user_id is None and self.via != "system"

        def has_role(self, least: str) -> bool:
            rank = ROLES.index(self.role) if self.role in ROLES else -1
            return self.via == "system" or rank >= ROLES.index(least)

        def has_scope(self, scope: str) -> bool:
            return scope in self.scopes

        def clause(self, class_column: str, source_column: str | None = None) -> str:
            if self.everything:
                return "TRUE"
            if source_column is None:
                words = ", ".join(f"'{c}'" for c in CLASSES if c == "public" or c in self.classes)
                return f"{class_column} IN ({words})"
            parts = [f"{class_column} = 'public'"]
            for name, ids in (("restricted", self.restricted_sources), ("internal", self.internal_sources)):
                if ids:
                    listed = ", ".join(str(int(i)) for i in sorted(ids))
                    parts.append(f"({class_column} = '{name}' AND {source_column} IN ({listed}))")
            return "(" + " OR ".join(parts) + ")"

        @property
        def cache_key(self) -> str:
            if self.everything:
                return "all"
            seen = (sorted(self.classes), sorted(self.restricted_sources), sorted(self.internal_sources))
            return "public" if seen == (["public"], [], []) else repr(seen)

    def resolve(  # type: ignore[misc, unused-ignore]
        conn: Any, session_cookie: str | None = None, bearer: str | None = None, ip: str | None = None
    ) -> Access:
        if bearer:
            raise AuthError("API tokens are not available yet.")
        return Access.anonymous(clear_cookie=bool(session_cookie))


__all__ = ["SESSION_COOKIE", "STAND_IN", "Access", "AuthError", "resolve"]
