"""Login, tokens, accounts and grants (plan 17)."""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import Field

from .common import Model

Role = Literal["viewer", "analyst", "operator", "admin"]
DataClass = Literal["public", "restricted", "internal"]
Scope = Literal["read", "read:restricted", "write:scenarios", "ops"]


class Done(Model):
    status: str = Field(examples=["ok"])


class Providers(Model):
    providers: list[str] = Field(description="Ways to log in that are switched on.", examples=[["google", "github"]])


class Me(Model):
    """Who the caller is. For nobody: `anonymous` is true and the rest is empty."""

    anonymous: bool
    user_id: int | None = None
    login: str | None = None
    role: Role | None = None
    org: str | None = None
    via: str = Field(description="`anonymous`, `session` or `token`.", examples=["session"])
    scopes: list[str] = Field(examples=[["read", "read:restricted"]])
    sees_everything: bool = Field(description="True for an admin.")
    may_download: bool = Field(False, description="May download values in bulk as Parquet (`/download`).")
    pending_role: Role | None = Field(
        None, description="The role this session gets once the second factor is given at `/auth/second-factor`."
    )


class Token(Model):
    token_id: int
    label: str | None = None
    scopes: list[str]
    created_at: dt.datetime
    expires_at: dt.datetime | None = None
    last_used: dt.datetime | None = None
    revoked_at: dt.datetime | None = None


class TokenList(Model):
    items: list[Token]


class NewToken(Model):
    label: str = Field(min_length=1, max_length=100, examples=["notebook on my laptop"])
    scopes: list[Scope] = Field(default=["read"], description="What the token may do; never more than its owner.")
    days: int = Field(90, ge=1, le=366, description="How long it lasts.")


class TokenCreated(Model):
    """The only answer that ever carries the token itself."""

    token_id: int
    token: str = Field(description="Send it as `Authorization: Bearer <token>`. It is not shown again.")


class User(Model):
    user_id: int
    login: str
    name: str | None = None
    email: str | None = None
    org: str | None = None
    role: Role
    data_class: DataClass = Field(description="Ceiling for things that belong to no source.")
    enabled: bool
    created_at: dt.datetime
    last_login: dt.datetime | None = None
    providers: list[str] = Field(description="How this person logs in; empty: not yet linked.")


class UserList(Model):
    items: list[User]


class NewUser(Model):
    login: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9._-]+$", examples=["ana.novak"])
    name: str = Field(min_length=1, max_length=120, description="The person's name.")
    org: str = Field(min_length=1, max_length=120, description="The person's institution.")
    role: Role = "viewer"
    data_class: DataClass = "public"
    email: str | None = Field(None, max_length=200)


class UserCreated(Model):
    user_id: int


class UserChange(Model):
    """Only the members that are sent are changed."""

    name: str | None = Field(None, min_length=1, max_length=120)
    org: str | None = Field(None, min_length=1, max_length=120)
    email: str | None = Field(None, max_length=200)
    role: Role | None = None
    data_class: DataClass | None = None
    enabled: bool | None = None


class Invitation(Model):
    """A one-time link for the invited person. It is not shown again."""

    link: str
    valid_days: int = Field(examples=[7])


class LinkStart(Model):
    link: str = Field(description="Open it in the same browser within ten minutes.")


class Grant(Model):
    grant_id: int
    org: str | None = None
    user_id: int | None = None
    login: str | None = None
    source: str
    access_class: Literal["restricted", "internal"]
    granted_at: dt.datetime


class GrantList(Model):
    items: list[Grant]


class GrantChange(Model):
    """A grant is for one person (`user_id`) or for one institution (`org`), not both."""

    source: str = Field(examples=["eles"])
    user_id: int | None = None
    org: str | None = Field(None, min_length=1, max_length=120)
    access_class: Literal["restricted", "internal"] = "restricted"


class AuditEvent(Model):
    at: dt.datetime
    user_id: int | None = Field(None, description="Empty: nobody (a refused login) or the command line.")
    login: str | None = None
    action: str = Field(examples=["login.ok"])
    object: str | None = Field(None, examples=["user:12"])
    detail: dict[str, Any] | None = None
    ip: str | None = None


class AuditPage(Model):
    items: list[AuditEvent]
    next: dt.datetime | None = Field(None, description="Pass as `before` for the older rows.")
