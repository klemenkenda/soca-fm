"""EUMETSAT login (OAuth2, Data Access API v2).

Log in once in a browser, paste the one-time code here::

    python -m soca_fm.ingest._eumetsat_auth login
    python -m soca_fm.ingest._eumetsat_auth status

The password is typed only on EUMETSAT's own page. What is stored, in
``data/private/eumetsat_token.json`` (never in git), is an access token (8 h)
and a refresh token (30 days); each renewal returns a new pair, so regular use
keeps the login alive. After more than 30 days without use, log in again.
Tokens are never printed or logged.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
import time
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from .common import DATA_DIR

AUTHORIZE = "https://user.eumetsat.int/cas/oidc/oidcAuthorize"
TOKEN = "https://user.eumetsat.int/cas/oauth2.0/accessToken"
CLIENT_ID = "api-public-auth-code"  # EUMETSAT's public client, no secret
REDIRECT = "https://api.eumetsat.int/cli"
TOKEN_FILE = DATA_DIR / "private" / "eumetsat_token.json"


class LoginNeeded(RuntimeError):
    pass


def _save(resp: dict) -> dict:
    tok = {
        "access_token": resp["access_token"],
        "refresh_token": resp["refresh_token"],
        "expires": time.time() + float(resp.get("expires_in", 28800)),
        "renewed": time.time(),
    }
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = TOKEN_FILE.with_suffix(".part")
    tmp.write_text(json.dumps(tok), encoding="utf-8")
    os.replace(tmp, TOKEN_FILE)
    return tok


def _request(data: dict) -> dict:
    r = requests.post(TOKEN, data={"client_id": CLIENT_ID, **data}, timeout=60, headers={"Accept": "application/json"})
    # an unknown or expired code comes back as HTTP 500 with INVALID_TICKET
    if r.status_code in (400, 401, 403) or "INVALID_TICKET" in r.text:
        raise LoginNeeded(f"EUMETSAT refused the login (HTTP {r.status_code}); run the login command again")
    r.raise_for_status()
    return _save(r.json())


def access_token(margin: float = 900) -> str:
    """A valid access token, renewed when it has less than ``margin`` seconds left."""
    if not TOKEN_FILE.exists():
        raise LoginNeeded("no EUMETSAT login yet: run python -m soca_fm.ingest._eumetsat_auth login")
    tok = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    if tok["expires"] - time.time() < margin:
        tok = _request({"grant_type": "refresh_token", "refresh_token": tok["refresh_token"]})
    return tok["access_token"]


def parse_code(text: str, state: str) -> str:
    """The code from a pasted code or from the whole address it came in."""
    text = "".join(c for c in text if c.isprintable() and not c.isspace()).strip("'\"")
    if len(text) < 10:
        raise ValueError(f"that is only {len(text)} characters, so the paste did not work")
    if "code=" not in text:
        return text
    u = urlparse(text)
    q = parse_qs(u.fragment or u.query or text.lstrip("#?"))
    if q.get("state", [state])[0] != state:
        raise ValueError("this code belongs to another login attempt; use the newest link")
    return q["code"][0]


def login() -> None:
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    url = (
        AUTHORIZE
        + "?"
        + urlencode(
            {
                "response_type": "code",
                "client_id": CLIENT_ID,
                "redirect_uri": REDIRECT,
                "scope": "openid profile email",
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "response_mode": "fragment",
            }
        )
    )
    print("\n1. Open this link in the browser and log in to EUMETSAT if it asks:\n\n" + url)
    print("\n2. Copy the code from the page you land on (or its whole address).")
    print("3. Paste it here (right-click pastes) and press Enter. It works once, for a few minutes.\n")
    for attempt in range(5):
        try:
            _request(
                {
                    "grant_type": "authorization_code",
                    "redirect_uri": REDIRECT,
                    "code_verifier": verifier,
                    "code": parse_code(input("Code: "), state),
                }
            )
            break
        except (LoginNeeded, ValueError) as e:
            print(
                f"\nNot accepted: {e if isinstance(e, ValueError) else 'the code is wrong, used or expired'}.\n"
                "Open the same link again for a new code, and paste that one.\n"
            )
    else:
        sys.exit("Giving up after 5 tries.")
    print("\nLogged in. The login is saved on this computer; nothing else to do.")


def status() -> None:
    access_token()
    tok = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    print(
        f"login works; access token valid for {(tok['expires'] - time.time()) / 3600:.1f} h, "
        f"last renewed {time.strftime('%Y-%m-%d %H:%M', time.localtime(tok['renewed']))}"
    )


if __name__ == "__main__":
    try:
        {"login": login, "status": status}[sys.argv[1] if len(sys.argv) > 1 else "status"]()
    except (LoginNeeded, ValueError) as e:
        sys.exit(str(e))
