"""The two places a person can prove who they are: Google (OpenID Connect) and GitHub (OAuth 2).

Both are the authorisation-code flow with ``state`` and PKCE. What we keep of the answer is the
provider's permanent id of the account (``subject``); the name and address are for people to read.

Google's ID token comes to us directly from Google's token endpoint over TLS, in exchange for a code
and our client secret. OpenID Connect Core 3.1.3.7 allows the TLS check to stand in for the check
of the token's signature in exactly this case, so there is no JWT library here; issuer, audience,
expiry and nonce are checked.

A provider without client id and secret in the settings is off.
"""

from __future__ import annotations

import base64
import binascii
import dataclasses
import hashlib
import json
import time
from typing import Any, Protocol
from urllib.parse import urlencode

from soca_fm import config

from .errors import LoginRefused

TIMEOUT = 10
CALLBACK = "/api/v1/auth/callback/{provider}"


@dataclasses.dataclass(frozen=True)
class Identity:
    provider: str
    subject: str
    login_hint: str | None = None
    email: str | None = None
    email_verified: bool = False


class Http(Protocol):
    """What we need of ``requests``; the tests pass their own."""

    def post(self, url: str, **kwargs: Any) -> Any: ...
    def get(self, url: str, **kwargs: Any) -> Any: ...


def _http() -> Http:
    import requests

    return requests  # type: ignore[return-value]


def _json(response: Any) -> dict[str, Any]:
    if response.status_code != 200:
        raise LoginRefused(f"provider answered {response.status_code}")
    try:
        data = response.json()
    except ValueError as exc:
        raise LoginRefused("provider answer is not JSON") from exc
    if not isinstance(data, dict):
        raise LoginRefused("provider answer is not an object")
    return data


def challenge(verifier: str) -> str:
    """The PKCE challenge (S256) of a verifier."""
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


def redirect_uri(provider: str) -> str:
    base = config.get_settings().site_url
    if not base:
        raise RuntimeError("SOCA_FM_SITE_URL is not set: the providers need the public address to return to.")
    return base + CALLBACK.format(provider=provider)


class Provider:
    name = ""
    authorize = ""
    token = ""
    scope = ""

    def __init__(self, client_id: str, client_secret: str) -> None:
        self.client_id, self.client_secret = client_id, client_secret

    def authorize_url(self, state: str, nonce: str, verifier: str) -> str:
        query = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": redirect_uri(self.name),
            "scope": self.scope,
            "state": state,
            "code_challenge": challenge(verifier),
            "code_challenge_method": "S256",
            **self._extra(nonce),
        }
        return self.authorize + "?" + urlencode(query)

    def _extra(self, nonce: str) -> dict[str, str]:
        return {}

    def _tokens(self, code: str, verifier: str, http: Http) -> dict[str, Any]:
        response = http.post(
            self.token,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": redirect_uri(self.name),
                "code_verifier": verifier,
            },
            headers={"Accept": "application/json"},
            timeout=TIMEOUT,
        )
        data = _json(response)
        if "error" in data:  # GitHub answers 200 with an error inside
            raise LoginRefused(f"provider refused the code: {str(data['error'])[:60]}")
        return data

    def exchange(self, code: str, verifier: str, nonce: str, http: Http | None = None) -> Identity:
        raise NotImplementedError


class Google(Provider):
    name = "google"
    authorize = "https://accounts.google.com/o/oauth2/v2/auth"
    token = "https://oauth2.googleapis.com/token"
    scope = "openid email"
    issuers = ("https://accounts.google.com", "accounts.google.com")

    def _extra(self, nonce: str) -> dict[str, str]:
        return {"nonce": nonce, "prompt": "select_account"}

    def exchange(self, code: str, verifier: str, nonce: str, http: Http | None = None) -> Identity:
        claims = _claims(self._tokens(code, verifier, http or _http()).get("id_token"))
        audience = claims.get("aud")
        if claims.get("iss") not in self.issuers:
            raise LoginRefused("ID token: wrong issuer")
        if audience != self.client_id and not (isinstance(audience, list) and audience == [self.client_id]):
            raise LoginRefused("ID token: wrong audience")
        if not isinstance(claims.get("exp"), int | float) or claims["exp"] < time.time():
            raise LoginRefused("ID token: expired")
        if claims.get("nonce") != nonce:
            raise LoginRefused("ID token: wrong nonce")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            raise LoginRefused("ID token: no subject")
        email = claims.get("email") if isinstance(claims.get("email"), str) else None
        return Identity("google", subject, email, email, claims.get("email_verified") is True)


def _claims(id_token: Any) -> dict[str, Any]:
    """The payload of a JWT, unverified (see the module's note)."""
    if not isinstance(id_token, str) or id_token.count(".") != 2:
        raise LoginRefused("no ID token")
    body = id_token.split(".")[1]
    try:
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, binascii.Error) as exc:
        raise LoginRefused("ID token cannot be read") from exc
    if not isinstance(data, dict):
        raise LoginRefused("ID token cannot be read")
    return data


class GitHub(Provider):
    name = "github"
    authorize = "https://github.com/login/oauth/authorize"
    token = "https://github.com/login/oauth/access_token"
    user = "https://api.github.com/user"
    scope = "read:user"

    def exchange(self, code: str, verifier: str, nonce: str, http: Http | None = None) -> Identity:
        http = http or _http()
        access_token = self._tokens(code, verifier, http).get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise LoginRefused("no access token")
        user = _json(
            http.get(
                self.user,
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"},
                timeout=TIMEOUT,
            )
        )
        number = user.get("id")
        if not isinstance(number, int) or isinstance(number, bool):
            raise LoginRefused("GitHub: no account id")
        login = user.get("login") if isinstance(user.get("login"), str) else None
        return Identity("github", str(number), login)  # the profile's address is not verified: not kept


def github_id(login: str, http: Http | None = None) -> tuple[str, str]:
    """(permanent id, user name as GitHub spells it) of a public GitHub account. For the first admin."""
    response = (http or _http()).get(
        f"https://api.github.com/users/{login}", headers={"Accept": "application/vnd.github+json"}, timeout=TIMEOUT
    )
    if response.status_code != 200:
        raise LookupError(f"GitHub knows no user {login!r} (answer {response.status_code})")
    data = response.json()
    return str(int(data["id"])), str(data["login"])


_KINDS: dict[str, type[Provider]] = {"google": Google, "github": GitHub}


def get(name: str) -> Provider:
    """The provider of this name, with the installation's client. Raises LoginRefused when it is off."""
    kind = _KINDS.get(name)
    prefix = f"SOCA_FM_{name.upper()}_CLIENT_"
    client_id = config.value(prefix + "ID") if kind else ""
    client_secret = config.value(prefix + "SECRET") if kind else ""
    if kind is None or not client_id or not client_secret:
        raise LoginRefused(f"provider {name[:20]!r} is not available")
    return kind(client_id, client_secret)


def enabled() -> list[str]:
    """Names of the providers that have a client in the settings, for the login page."""
    return [
        n
        for n in _KINDS
        if config.value(f"SOCA_FM_{n.upper()}_CLIENT_ID") and config.value(f"SOCA_FM_{n.upper()}_CLIENT_SECRET")
    ]
