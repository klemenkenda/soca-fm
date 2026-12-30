"""What a caller may see and do: the one object every query for classed data takes.

    access = auth.resolve(conn, session_cookie=..., bearer=..., ip=...)      # a request (plan 08)
    access = Access.anonymous()                                              # nobody: public data only
    access = Access.system()                                                 # a job or a model: everything

    "SELECT ... FROM series s WHERE s.entity_id = %s AND " + access.clause("s.access_class", "s.source_id")
    "SELECT ... FROM entity e WHERE " + access.clause("e.access_class")      # a table without a source

The rule (plan 17 C, D-033):

- ``public`` is visible to everybody.
- ``restricted`` and ``internal`` rows that belong to a source (series, events, the source itself)
  are visible with a grant on that source, to the person or to the person's institution. A grant
  says up to which class.
- ``restricted`` and ``internal`` rows that belong to no source (entities, relations, scenarios,
  dashboards) are visible up to the person's own ceiling, ``app_user.data_class``.
- A portal (``org``, D-236) opens sources to its members in its own area only, in ``areas``. ``clause`` lets such a row
  through only when the query says where the row's place stands (``place``, ``event``): a query that does not say it
  shows the member no more than the other rules do. Only the class ``restricted`` is opened, never ``internal``.
- An admin sees everything. A role says what one may *do*, a grant what one may *see*.
- A source in ``soca_fm.admins_only`` is seen by an admin who is logged in and by nobody else: a grant
  on it opens nothing, and no token shows it, not an admin's either (D-202).
- An API token without the scope ``read:restricted`` sees public data only, whoever owns it.

``clause`` writes only integers and the three class words into the SQL, all made here, none taken
from a request. Unknown and forbidden rows must look the same to the caller (404).
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
from typing import Any

import psycopg
from psycopg.rows import dict_row

from soca_fm import admins_only, config

from .errors import AuthError

Conn = psycopg.Connection[Any]

ROLES = ("viewer", "analyst", "operator", "admin")  # each may do what those before it may
CLASSES = ("public", "restricted", "internal")
# scope -> the lowest role that may hold it
SCOPES = {"read": "viewer", "read:restricted": "viewer", "write:scenarios": "analyst", "ops": "operator"}
# institutions whose people may download values in bulk, as Parquet (D-058); compared in upper case
DOWNLOAD_ORGS = frozenset({"IJS", "JSI"})

_COLUMN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?")


def _rank(role: str | None) -> int:
    return ROLES.index(role) if role in ROLES else -1


def role_scopes(role: str | None) -> frozenset[str]:
    """The scopes a role may hold."""
    return frozenset(s for s, least in SCOPES.items() if _rank(role) >= _rank(least))


# roles that may have a second factor, and the role a session has while its code is awaited
SECOND_FACTOR_ROLES = frozenset({"operator", "admin"})
WITHOUT_SECOND_FACTOR = "analyst"


def second_factor_required() -> bool:
    """Whether these roles need one even when the person has set none up (D-115: not by default)."""
    return config.value("SOCA_FM_REQUIRE_SECOND_FACTOR").lower() not in ("", "0", "false", "no")


@dataclasses.dataclass(frozen=True)
class Area:
    """What one portal opens to its members: these sources, at the places and events of its area."""

    org_id: int
    sources: frozenset[int]
    as_of: str  # of the last change of the portal or its area: answers kept from before are not given


@dataclasses.dataclass(frozen=True)
class Access:
    user_id: int | None = None
    login: str | None = None
    role: str | None = None
    org: str | None = None
    via: str = "anonymous"  # anonymous | session | token | system
    scopes: frozenset[str] = frozenset({"read"})
    classes: frozenset[str] = frozenset({"public"})  # for rows without a source
    restricted_sources: frozenset[int] = frozenset()  # source ids whose restricted rows are visible
    internal_sources: frozenset[int] = frozenset()  # source ids whose internal rows are visible
    areas: tuple[Area, ...] = ()  # sources open in the area of a portal only
    everything: bool = False
    left_out: frozenset[int] = frozenset()  # sources that even ``everything`` does not cover (a token of an admin)
    clear_cookie: bool = False  # the request carried a session cookie that is no longer good
    pending_role: str | None = None  # the role this session gets once the second factor is given
    session: str | None = dataclasses.field(default=None, repr=False)  # hash of the session id, to end it

    # ------------------------------------------------------------------ who
    @classmethod
    def anonymous(cls, clear_cookie: bool = False) -> Access:
        return cls(clear_cookie=clear_cookie)

    @classmethod
    def system(cls) -> Access:
        """For jobs, models and the command line: no person, sees everything. Never for a request."""
        return cls(via="system", scopes=frozenset(SCOPES), classes=frozenset(CLASSES), everything=True)

    @property
    def is_anonymous(self) -> bool:
        return self.user_id is None and self.via != "system"

    @property
    def may_download(self) -> bool:
        """Values in bulk as Parquet: an admin, or a person of an institution in ``DOWNLOAD_ORGS``.
        What is in a download is still only what the caller may see."""
        if self.everything:
            return True
        return self.user_id is not None and (self.org or "").strip().upper() in DOWNLOAD_ORGS

    def has_role(self, least: str) -> bool:
        """True for this role and every role above it."""
        if least not in ROLES:
            raise ValueError(f"not a role: {least!r}")
        return self.via == "system" or _rank(self.role) >= _rank(least)

    def has_scope(self, scope: str) -> bool:
        if scope not in SCOPES:
            raise ValueError(f"not a scope: {scope!r}")
        return scope in self.scopes

    # ------------------------------------------------------------------ what
    def may_see(self, access_class: str, source_id: int | None = None) -> bool:
        """The rule for one row whose class is already known (a lake series, a single object)."""
        if source_id is not None and source_id in self.left_out:
            return False
        if access_class == "public" or self.everything:
            return True
        if source_id is None:
            return access_class in self.classes
        if access_class == "restricted":
            return source_id in self.restricted_sources
        return access_class == "internal" and source_id in self.internal_sources

    def without_areas(self) -> Access:
        """The same caller without what a portal opens: for downloads in bulk, and for what leaves the server."""
        return dataclasses.replace(self, areas=())

    def clause(
        self, class_column: str, source_column: str | None = None, place: str | None = None, *, event: str | None = None
    ) -> str:
        """The same rule as an SQL condition, to be joined with AND into a WHERE. For the sources that a portal opens in
        its area: ``place`` is the column with the entity of a series, or of the entity itself (then without
        ``source_column``); ``event`` is the alias of the table ``event``."""
        for column in (class_column, source_column, place, event):
            if column is not None and not _COLUMN.fullmatch(column):
                raise ValueError(f"not a column name: {column!r}")
        if self.everything:
            if source_column is None or not self.left_out:
                return "TRUE"
            listed = ", ".join(str(int(i)) for i in sorted(self.left_out))
            return f"({source_column} IS NULL OR {source_column} NOT IN ({listed}))"
        if source_column is None:
            words = ", ".join(f"'{c}'" for c in CLASSES if c == "public" or c in self.classes)
            shown = f"{class_column} IN ({words})"
            if place is None or not self.areas or "restricted" in self.classes:
                return shown
            return f"({shown} OR ({class_column} = 'restricted' AND ({' OR '.join(_opened(a, place) for a in self.areas)})))"
        parts = [f"{class_column} = 'public'"]
        for name, ids in (("restricted", self.restricted_sources), ("internal", self.internal_sources)):
            if ids:
                listed = ", ".join(str(int(i)) for i in sorted(ids))
                parts.append(f"({class_column} = '{name}' AND {source_column} IN ({listed}))")
        for a in self.areas if place or event else ():
            there = (
                _in_area(a, place)
                if place
                else f"({_in_area(a, f'{event}.event_id', 'event')} OR ({event}.geom IS NULL AND {_in_area(a, f'{event}.entity_id')}))"
            )
            parts.append(f"({class_column} = 'restricted' AND {source_column} IN ({_listed(a.sources)}) AND {there})")
        return "(" + " OR ".join(parts) + ")"

    @property
    def cache_key(self) -> str:
        """Equal for callers that see the same data, so that they may share cached answers."""
        if self.everything:
            return "all but " + ",".join(map(str, sorted(self.left_out))) if self.left_out else "all"
        if self.classes == {"public"} and not (self.restricted_sources or self.internal_sources or self.areas):
            return "public"
        text = "|".join(
            (
                ",".join(sorted(self.classes)),
                ",".join(map(str, sorted(self.restricted_sources))),
                ",".join(map(str, sorted(self.internal_sources))),
                *(f"{a.org_id}:{a.as_of}:{_listed(a.sources)}" for a in self.areas),
            )
        )
        return hashlib.sha256(text.encode()).hexdigest()[:16]


def _listed(ids: frozenset[int]) -> str:
    return ", ".join(str(int(i)) for i in sorted(ids))


def _in_area(area: Area, column: str, what: str = "entity") -> str:
    table, key = ("org_event", "event_id") if what == "event" else ("org_place", "entity_id")
    return f"{column} IN (SELECT ap.{key} FROM {table} ap WHERE ap.org_id = {int(area.org_id)})"


def _opened(area: Area, column: str) -> str:
    """That a place which is itself not public is one of the area, known by a source that is open there, and by no other
    source that is closed to the caller: its name or position may come from that one."""
    ids = _listed(area.sources)
    return (
        f"{column} IN (SELECT ap.entity_id FROM org_place ap JOIN entity ae ON ae.entity_id = ap.entity_id "
        f"WHERE ap.org_id = {int(area.org_id)} AND ae.access_class = 'restricted' "
        f"AND EXISTS (SELECT FROM series v WHERE v.entity_id = ap.entity_id AND v.source_id IN ({ids})) "
        "AND NOT EXISTS (SELECT FROM series v JOIN source vs ON vs.source_id = v.source_id "
        f"WHERE v.entity_id = ap.entity_id AND vs.access_class <> 'public' AND vs.source_id NOT IN ({ids})) "
        "AND (NOT ae.attrs ? 'register' OR EXISTS (SELECT FROM source vs WHERE vs.name = ae.attrs->'register'->>'source' "
        f"AND (vs.access_class = 'public' OR vs.source_id IN ({ids})))))"
    )


def for_user(
    conn: Conn,
    user_id: int,
    via: str = "session",
    scopes: frozenset[str] | None = None,
    session: str | None = None,
    second_factor: bool = True,
) -> Access:
    """The access of an account as it is now. ``scopes``: those of a token; None: all the role allows.
    ``second_factor``: False for a session in which no code was given yet: an operator or admin who
    has set one up, or must (``second_factor_required``), then acts as an analyst (``totp.py``).

    Raises AuthError when the account does not exist or is disabled.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        user = cur.execute(
            "SELECT user_id, login, role, org, data_class, totp_confirmed IS NOT NULL AS has_second_factor "
            "FROM app_user WHERE user_id = %s AND enabled",
            [user_id],
        ).fetchone()
        if user is None:
            raise AuthError("No such account, or it is disabled.")
        pending = None
        asked = user["has_second_factor"] or second_factor_required()
        if not second_factor and asked and user["role"] in SECOND_FACTOR_ROLES:
            pending, user["role"] = user["role"], WITHOUT_SECOND_FACTOR
        allowed = role_scopes(user["role"])
        held = allowed if scopes is None else allowed & scopes
        base = {
            "user_id": user["user_id"],
            "login": user["login"],
            "role": user["role"],
            "org": user["org"],
            "via": via,
            "scopes": held,
            "session": session,
            "pending_role": pending,
        }
        if "read:restricted" not in held:
            return Access(**base)
        if user["role"] == "admin":
            left_out: frozenset[int] = frozenset()
            if via == "token":
                names = [list(admins_only.NAMES)]
                found = cur.execute("SELECT source_id FROM source WHERE name = ANY(%s)", names).fetchall()
                left_out = frozenset(r["source_id"] for r in found)
            return Access(**base, classes=frozenset(CLASSES), everything=True, left_out=left_out)
        grants = cur.execute(
            "SELECT g.source_id, g.access_class FROM source_grant g JOIN source s USING (source_id) "
            "WHERE (g.user_id = %s OR (g.org IS NOT NULL AND g.org = %s) "
            "OR g.group_id IN (SELECT group_id FROM user_group_member WHERE user_id = %s)) AND s.name <> ALL(%s)",
            [user_id, user["org"], user_id, list(admins_only.NAMES)],
        ).fetchall()
        areas = cur.execute(
            "SELECT o.org_id, array_agg(g.source_id) AS sources, max(greatest(o.updated_at, a.made_at)) AS as_of "
            "FROM org o JOIN user_group_member m USING (group_id) JOIN org_area a USING (org_id) JOIN org_grant g USING (org_id) "
            "JOIN source s ON s.source_id = g.source_id WHERE m.user_id = %s AND s.name <> ALL(%s) "
            "AND s.access_class <> 'internal' GROUP BY o.org_id ORDER BY o.org_id",
            [user_id, list(admins_only.NAMES)],
        ).fetchall()
    internal = frozenset(g["source_id"] for g in grants if g["access_class"] == "internal")
    restricted = frozenset(g["source_id"] for g in grants) | internal
    ceiling = CLASSES.index(user["data_class"])
    return Access(
        **base,
        classes=frozenset(CLASSES[: ceiling + 1]),
        restricted_sources=restricted,
        internal_sources=internal,
        areas=tuple(Area(a["org_id"], frozenset(a["sources"]), a["as_of"].isoformat()) for a in areas),
    )
