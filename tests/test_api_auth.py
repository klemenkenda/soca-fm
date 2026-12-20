"""The /auth endpoints (plan 17): a login from the invitation to the session, tokens, accounts, grants.

Google and GitHub are played by ``Fake`` of test_auth; nothing here talks to the network.
"""

import base64
import time
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from fastapi.testclient import TestClient  # noqa: E402
from test_auth import Fake, google_claims  # noqa: E402

from soca_fm import auth, config  # noqa: E402
from soca_fm.api import models  # noqa: E402
from soca_fm.api.app import create_app  # noqa: E402
from soca_fm.api.routers import auth as auth_router  # noqa: E402
from soca_fm.auth import cli, providers, secret, totp  # noqa: E402

V1 = "/api/v1/auth"
SITE = "https://twin.example"
CSRF = {"X-Requested-With": "soca"}
SYSTEM = auth.Access.system()


@pytest.fixture
def world(db_schema, monkeypatch):
    """The application over an empty schema, the two providers switched on and played by a Fake."""
    from soca_fm.store import db as store_db

    sep = "&" if "?" in db_schema.url else "?"
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", f"{db_schema.url}{sep}options=-csearch_path%3D{db_schema.name},public")
    monkeypatch.setenv("SOCA_FM_SITE_URL", SITE)
    for name in ("GOOGLE", "GITHUB"):
        monkeypatch.setenv(f"SOCA_FM_{name}_CLIENT_ID", f"{name.lower()}-client")
        monkeypatch.setenv(f"SOCA_FM_{name}_CLIENT_SECRET", f"{name.lower()}-secret")
    config.reload()
    store_db.close()
    fake = Fake()
    monkeypatch.setattr(providers, "_http", lambda: fake)
    monkeypatch.setattr(auth, "login_limiter", auth.Limiter(limit=1000))
    monkeypatch.setattr(totp, "limiter", auth.Limiter(limit=1000))
    try:
        yield db_schema, fake
    finally:
        store_db.close()
        monkeypatch.undo()
        config.reload()


def browser(world):
    """A browser of its own: cookies are kept, redirects are not followed, the site is https."""
    return TestClient(create_app(listen=False), base_url=SITE, follow_redirects=False)


def ok(response, model=None):
    assert response.status_code == 200, response.text
    body = response.json()
    if model is not None:
        model.model_validate(body)
    return body


def make_admin(world):
    schema, _ = world
    with schema.connect() as conn:
        return cli.bootstrap_admin(conn, "klemenkenda", http=Fake())  # GitHub's number for it: 99


def log_in(world, client, provider="github", github=None, next_path=None):
    """Through the provider and back. Returns the answer of the callback."""
    schema, fake = world
    if github:
        fake.github_user = github
    r = client.get(f"{V1}/login/{provider}", params={"next": next_path} if next_path else None)
    if r.status_code != 303:
        return r
    sent = parse_qs(urlsplit(r.headers["location"]).query)
    if provider == "google":
        with schema.connect() as conn:
            nonce = conn.execute(
                "SELECT nonce FROM login_state WHERE state_hash = %s", [secret.digest(sent["state"][0])]
            ).fetchone()[0]
        fake.google_claims = google_claims(nonce)
    return client.get(f"{V1}/callback/{provider}", params={"code": "CODE", "state": sent["state"][0]})


def admin_browser(world):
    make_admin(world)
    client = browser(world)
    sent = log_in(world, client, github={"id": 99, "login": "klemenkenda"})
    assert sent.status_code == 303 and sent.headers["location"] == f"{V1}/second-factor?next=%2F"
    second_factor(world, client)
    return client


def second_factor(world, client, steps=0):
    """Enrol if needed and give the code, as the plain page asks. ``steps``: a later code, where the
    account already used this one."""
    page = client.get(f"{V1}/second-factor")
    assert page.status_code == 200, page.text
    who = client.get(f"{V1}/me").json()
    assert who["pending_role"] in ("admin", "operator") and who["role"] == "analyst" and not who["sees_everything"]
    with world[0].connect() as conn:
        key = conn.execute("SELECT totp_secret FROM app_user WHERE user_id = %s", [who["user_id"]]).fetchone()[0]
    now = int(time.time() // totp.STEP) + steps
    done = client.post(f"{V1}/second-factor", data={"code": totp.code(key, now), "next": "/"})
    assert done.status_code == 303 and done.headers["location"] == "/", done.text
    return key


def invite(admin, login="ana", **body):
    made = ok(
        admin.post(f"{V1}/users", json={"login": login, "name": "Ana A.", "org": "URSZR", **body}, headers=CSRF),
        models.UserCreated,
    )
    link = ok(admin.post(f"{V1}/users/{made['user_id']}/invite", headers=CSRF), models.Invitation)
    assert link["valid_days"] == 7 and link["link"].startswith(f"{SITE}{V1}/invite/")
    return made["user_id"], link["link"].removeprefix(SITE)


def test_nobody_is_anonymous_and_sees_the_ways_to_log_in(world):
    client = browser(world)
    who = ok(client.get(f"{V1}/me"), models.Me)
    assert who["anonymous"] and who["via"] == "anonymous" and who["scopes"] == ["read"] and not who["sees_everything"]
    assert ok(client.get(f"{V1}/providers"), models.Providers) == {"providers": ["google", "github"]}
    page = client.get(f"{V1}/login", headers={"Accept-Language": "sl"})
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert f'href="{V1}/login/github"' in page.text and "Prijava" in page.text and "<script" not in page.text
    assert page.headers["content-security-policy"].startswith("default-src 'none'")
    assert page.headers["cache-control"] == "no-store"
    for path in ("/tokens", "/users", "/grants"):
        assert client.get(f"{V1}{path}").status_code in (401, 403)


def test_the_first_admin_logs_in_and_gets_a_session_cookie(world):
    make_admin(world)
    client = browser(world)
    r = client.get(f"{V1}/login/github", params={"next": "/ops"})
    assert r.status_code == 303 and r.headers["location"].startswith("https://github.com/login/oauth/authorize?")
    state_cookie = r.headers["set-cookie"]
    assert state_cookie.startswith("__Host-login=") and "HttpOnly" in state_cookie and "Secure" in state_cookie
    assert "SameSite=lax" in state_cookie and "Path=/" in state_cookie and "Domain" not in state_cookie
    sent = parse_qs(urlsplit(r.headers["location"]).query)
    assert sent["redirect_uri"] == [f"{SITE}{V1}/callback/github"] and sent["code_challenge_method"] == ["S256"]
    world[1].github_user = {"id": 99, "login": "klemenkenda"}
    r = client.get(f"{V1}/callback/github", params={"code": "CODE", "state": sent["state"][0]})
    assert (
        r.status_code == 303
        and r.headers["location"] == f"{V1}/second-factor?next=%2Fops"
        and r.headers["cache-control"] == "no-store"
    )
    cookies = r.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith("__Host-sid="))
    assert "HttpOnly" in session and "Secure" in session and "SameSite=lax" in session and "Max-Age=604800" in session
    assert any(c.startswith("__Host-login=") and "Max-Age=0" in c for c in cookies)  # the state is taken back
    second_factor(world, client)
    who = ok(client.get(f"{V1}/me"), models.Me)
    assert (who["login"], who["role"], who["via"], who["sees_everything"]) == ("Klemenkenda", "admin", "session", True)
    assert not who["anonymous"] and "ops" in who["scopes"]
    with world[0].connect() as conn:  # the cookie's value is not what the database holds
        stored = conn.execute("SELECT id_hash FROM user_session").fetchone()[0]
    assert stored == secret.digest(client.cookies["__Host-sid"]) != client.cookies["__Host-sid"]


def test_a_stranger_is_refused_with_the_same_page_whatever_the_cause(world):
    make_admin(world)
    client = browser(world)
    stranger = log_in(world, client, github={"id": 5, "login": "klemenkenda"})  # the name, not the number
    assert stranger.status_code == 403 and "Login refused" in stranger.text and "__Host-sid" not in client.cookies
    assert "lemenkenda" not in stranger.text and "invited" not in stranger.text.lower().replace("invitation", "")
    replies = [
        client.get(f"{V1}/callback/github", params={"code": "CODE", "state": "never-issued"}),
        client.get(f"{V1}/callback/github", params={"error": "access_denied"}),
        client.get(f"{V1}/callback/github"),
        client.get(f"{V1}/login/facebook"),
        log_in(world, client, "google"),
    ]
    assert {(r.status_code, r.text) for r in replies} == {(403, stranger.text)}
    assert ok(client.get(f"{V1}/me"))["anonymous"]
    with world[0].connect() as conn:
        assert conn.execute("SELECT count(*) FROM app_user").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM audit_log WHERE action = 'login.refused'").fetchone()[0] >= 4


def test_an_invited_person_gets_in_once_and_the_link_is_then_spent(world):
    admin = admin_browser(world)
    user_id, link = invite(admin, role="analyst")
    ana = browser(world)
    r = ana.get(link)
    assert (
        r.status_code == 303
        and r.headers["location"] == f"{V1}/login"
        and r.headers["referrer-policy"] == "no-referrer"
    )
    kept = r.headers["set-cookie"]
    assert kept.startswith("__Host-invite=") and "HttpOnly" in kept and "Max-Age=3600" in kept
    assert "You were invited" in ana.get(f"{V1}/login").text
    done = log_in(world, ana, "google", next_path="/map")
    assert done.status_code == 303 and done.headers["location"] == "/map"
    assert any(c.startswith("__Host-invite=") and "Max-Age=0" in c for c in done.headers.get_list("set-cookie"))
    who = ok(ana.get(f"{V1}/me"), models.Me)
    assert (who["user_id"], who["login"], who["role"], who["org"]) == (user_id, "ana", "analyst", "URSZR")
    assert not who["sees_everything"]
    # she comes back another day without the link
    again = browser(world)
    assert log_in(world, again, "google").status_code == 303 and ok(again.get(f"{V1}/me"))["login"] == "ana"
    # somebody else found the link
    other = browser(world)
    other.get(link)
    assert log_in(world, other, github={"id": 666, "login": "mallory"}).status_code == 403
    listed = {u["login"]: u for u in ok(admin.get(f"{V1}/users"), models.UserList)["items"]}
    assert listed["ana"]["providers"] == ["google"] and listed["Klemenkenda"]["providers"] == ["github"]
    assert listed["ana"]["last_login"] and listed["ana"]["data_class"] == "public"


def test_a_return_address_outside_the_site_is_dropped(world):
    make_admin(world)
    client = browser(world)
    done = log_in(world, client, github={"id": 99, "login": "klemenkenda"}, next_path="https://evil.example/")
    assert done.status_code == 303 and done.headers["location"] == f"{V1}/second-factor?next=%2F"


def test_changes_need_the_header_and_logout_ends_the_session(world):
    admin = admin_browser(world)
    body = {"login": "ana", "name": "Ana", "org": "URSZR"}
    refused = admin.post(f"{V1}/users", json=body)  # as another site would send it
    assert refused.status_code == 403 and refused.headers["content-type"] == "application/problem+json"
    assert admin.post(f"{V1}/tokens", json={"label": "x"}).status_code == 403
    assert admin.post(f"{V1}/logout").status_code == 403 and not ok(admin.get(f"{V1}/me"))["anonymous"]
    sid = admin.cookies["__Host-sid"]
    out = admin.post(f"{V1}/logout", headers=CSRF)
    assert ok(out, models.Done) == {"status": "ok"} and "Max-Age=0" in out.headers["set-cookie"]
    replay = browser(world)  # the cookie's value, kept by somebody
    r = replay.get(f"{V1}/me", headers={"Cookie": f"__Host-sid={sid}"})
    assert ok(r)["anonymous"] and r.headers["set-cookie"].startswith("__Host-sid=; Max-Age=0")
    assert ok(browser(world).post(f"{V1}/logout", headers=CSRF)) == {"status": "ok"}  # nobody logged in: harmless


def test_tokens_are_made_listed_used_and_revoked(world):
    admin = admin_browser(world)
    _, link = invite(admin, role="analyst")
    ana = browser(world)
    ana.get(link)
    log_in(world, ana, "google")
    made = ok(
        ana.post(f"{V1}/tokens", json={"label": "notebook", "scopes": ["read", "write:scenarios"]}, headers=CSRF),
        models.TokenCreated,
    )
    token = made["token"]
    assert token.startswith("soca_")
    listed = ok(ana.get(f"{V1}/tokens"), models.TokenList)["items"]
    assert [t["label"] for t in listed] == ["notebook"] and token not in ana.get(f"{V1}/tokens").text
    script = browser(world)
    bearer = {"Authorization": f"Bearer {token}"}
    who = ok(script.get(f"{V1}/me", headers=bearer), models.Me)
    assert (who["login"], who["via"], who["scopes"]) == ("ana", "token", ["read", "write:scenarios"])
    # what a token cannot do: make tokens, touch accounts; and a scope above the role is refused
    assert script.post(f"{V1}/tokens", json={"label": "more"}, headers=bearer).status_code == 403
    assert script.get(f"{V1}/users", headers=bearer).status_code == 403
    assert ana.post(f"{V1}/tokens", json={"label": "x", "scopes": ["ops"]}, headers=CSRF).status_code == 403
    assert ana.post(f"{V1}/tokens", json={"label": "x", "scopes": ["all"]}, headers=CSRF).status_code == 422
    assert script.get(f"{V1}/me", headers={"Authorization": "Bearer soca_wrong"}).status_code == 401
    assert ana.delete(f"{V1}/tokens/{made['token_id'] + 50}", headers=CSRF).status_code == 404
    assert ok(ana.delete(f"{V1}/tokens/{made['token_id']}", headers=CSRF)) == {"status": "ok"}
    assert script.get(f"{V1}/me", headers=bearer).status_code == 401


def test_only_an_admin_at_the_site_changes_accounts_and_grants(world):
    admin = admin_browser(world)
    user_id, link = invite(admin)
    ana = browser(world)
    ana.get(link)
    log_in(world, ana, "google")
    # an admin's token is not an admin at the site
    token = ok(admin.post(f"{V1}/tokens", json={"label": "t", "scopes": ["read", "ops"]}, headers=CSRF))["token"]
    bearer = {"Authorization": f"Bearer {token}"}
    for client, headers in ((ana, CSRF), (browser(world), bearer), (browser(world), CSRF)):
        assert client.get(f"{V1}/users", headers=headers).status_code in (401, 403)
        assert client.patch(f"{V1}/users/{user_id}", json={"role": "admin"}, headers=headers).status_code in (401, 403)
        assert client.get(f"{V1}/grants", headers=headers).status_code in (401, 403)
    assert ok(ana.get(f"{V1}/me"))["role"] == "viewer"

    with world[0].connect() as conn:
        conn.execute("INSERT INTO source (name, title, domain) VALUES ('licensed', 'L', 'test')")
    change = {"source": "licensed", "org": "URSZR"}
    assert ok(admin.put(f"{V1}/grants", json=change, headers=CSRF), models.Done) == {"status": "ok"}
    grants = ok(admin.get(f"{V1}/grants"), models.GrantList)["items"]
    assert [(g["source"], g["org"], g["access_class"]) for g in grants] == [("licensed", "URSZR", "restricted")]
    assert admin.put(f"{V1}/grants", json={"source": "no-such", "org": "URSZR"}, headers=CSRF).status_code == 404
    assert admin.put(f"{V1}/grants", json={"source": "licensed"}, headers=CSRF).status_code == 422
    assert ok(admin.delete(f"{V1}/grants", params=change, headers=CSRF)) == {"status": "ok"}
    assert admin.delete(f"{V1}/grants", params=change, headers=CSRF).status_code == 404

    assert (
        admin.post(f"{V1}/users", json={"login": "ana", "name": "Other", "org": "X"}, headers=CSRF).status_code == 409
    )
    assert admin.post(f"{V1}/users", json={"login": "a b", "name": "X", "org": "X"}, headers=CSRF).status_code == 422
    assert admin.patch(f"{V1}/users/{user_id + 99}", json={"role": "viewer"}, headers=CSRF).status_code == 404
    assert admin.patch(f"{V1}/users/{user_id}", json={"password_hash": "x"}, headers=CSRF).status_code == 422
    me = ok(admin.get(f"{V1}/me"))["user_id"]
    last = admin.patch(f"{V1}/users/{me}", json={"enabled": False}, headers=CSRF)  # the last admin stays
    assert last.status_code == 403 and "last" not in last.text.lower()
    # switched off: the session is dead at the next request
    assert ok(admin.patch(f"{V1}/users/{user_id}", json={"enabled": False}, headers=CSRF)) == {"status": "ok"}
    assert ok(ana.get(f"{V1}/me"))["anonymous"]
    assert log_in(world, browser(world), "google").status_code == 403


def test_a_second_way_to_log_in_is_added_from_a_session(world):
    admin = admin_browser(world)
    schema, fake = world
    assert admin.post(f"{V1}/link/google").status_code == 403  # no header
    start = ok(admin.post(f"{V1}/link/google", headers=CSRF), models.LinkStart)
    sent = parse_qs(urlsplit(start["link"]).query)
    with schema.connect() as conn:
        nonce = conn.execute(
            "SELECT nonce FROM login_state WHERE state_hash = %s", [secret.digest(sent["state"][0])]
        ).fetchone()[0]
    fake.google_claims = google_claims(nonce)
    assert admin.get(f"{V1}/callback/google", params={"code": "C", "state": sent["state"][0]}).status_code == 303
    other = browser(world)
    assert log_in(world, other, "google").status_code == 303 and ok(other.get(f"{V1}/me"))["pending_role"] == "admin"
    assert browser(world).post(f"{V1}/link/google", headers=CSRF).status_code == 401


def test_the_login_paths_take_ten_tries_a_minute(world, monkeypatch):
    monkeypatch.setattr(auth, "login_limiter", auth.Limiter(limit=10))
    monkeypatch.setattr(auth_router, "_ip", lambda request: "192.0.2.9")
    client = browser(world)
    codes = [client.get(f"{V1}/callback/github").status_code for _ in range(12)]
    assert codes == [403] * 10 + [429] * 2
    assert client.get(f"{V1}/invite/" + "a" * 43).status_code == 429


def test_an_admin_reads_the_audit_log_and_the_review_names_the_unused(world, capsys):
    admin = admin_browser(world)
    user_id, _ = invite(admin)
    page = ok(admin.get(f"{V1}/audit"), models.AuditPage)
    actions = [e["action"] for e in page["items"]]
    assert actions[:2] == ["invitation.create", "user.create"] and "login.ok" in actions and page["next"] is None
    assert page["items"][0]["login"] == "Klemenkenda" and page["items"][0]["object"] == f"user:{user_id}"
    only = ok(admin.get(f"{V1}/audit", params={"action": "login.", "limit": 1}), models.AuditPage)
    assert [e["action"] for e in only["items"]] == ["login.ok"] and only["next"]
    assert ok(admin.get(f"{V1}/audit", params={"before": only["next"], "action": "login."}))["items"] == []
    assert admin.get(f"{V1}/audit", params={"action": "x'; DROP"}).status_code == 422
    with world[0].connect() as conn:  # what a spreadsheet would take for a formula
        conn.execute("INSERT INTO audit_log (action, object) VALUES ('test.row', '=1+1')")
        conn.execute("UPDATE app_user SET created_at = now() - interval '100 days' WHERE user_id = %s", [user_id])
    sheet = admin.get(f"{V1}/audit", params={"format": "csv"})
    assert sheet.status_code == 200 and sheet.headers["content-type"].startswith("text/csv")
    lines = sheet.text.splitlines()
    assert lines[0] == "at,user_id,login,action,object,detail,ip" and ",test.row,'=1+1," in lines[1]
    assert browser(world).get(f"{V1}/audit").status_code in (401, 403)
    capsys.readouterr()
    assert cli.main(["review"]) == 0 and cli.main(["audit", "--action", "login.", "-n", "5"]) == 0
    out = capsys.readouterr().out
    assert "ana" in out and "last login: never" in out and "1 enabled accounts unused for 90 days" in out
    assert "login.ok" in out and "user.create" not in out
    assert browser(world).get(f"{V1}/callback/github", params={"code": "x", "state": "y"}).status_code == 403
    assert cli.main(["digest"]) == 0
    out = capsys.readouterr().out
    assert "The last 7 days:" in out and "1 login.refused" in out and "Refused, and tokens from new addresses" in out
    assert "user.create" in out and "invitation.create" in out and "Changes of accounts" in out


def test_an_admin_is_an_analyst_until_the_second_factor_is_given(world):
    make_admin(world)
    client = browser(world)
    assert log_in(world, client, github={"id": 99, "login": "klemenkenda"}).status_code == 303
    # before the code: no admin endpoint, no token, and not everything
    assert client.get(f"{V1}/users").status_code == 403
    assert (
        client.post(f"{V1}/tokens", json={"label": "x", "scopes": ["read:restricted"]}, headers=CSRF).status_code == 403
    )
    page = client.get(f"{V1}/second-factor", params={"next": "/ops"})
    assert page.status_code == 200 and "otpauth://totp/SOCA-DT:Klemenkenda" in page.text
    assert (
        "form-action 'self'" in page.headers["content-security-policy"] and page.headers["cache-control"] == "no-store"
    )
    with world[0].connect() as conn:
        key, confirmed = conn.execute(
            "SELECT totp_secret, totp_confirmed FROM app_user WHERE role = 'admin'"
        ).fetchone()
    assert " ".join(key[i : i + 4] for i in range(0, 32, 4)) in page.text and confirmed is None
    assert key in client.get(f"{V1}/second-factor").text  # shown again until it is confirmed: the same key
    now = int(time.time() // totp.STEP)
    wrong = "000000" if totp.code(key, now) != "000000" else "000001"
    for bad in (wrong, "12345", "abcdef", totp.code(key, now - 5)):
        refused = client.post(f"{V1}/second-factor", data={"code": bad})
        assert refused.status_code == 403 and "not accepted" in refused.text, bad
    assert ok(client.get(f"{V1}/me"), models.Me)["pending_role"] == "admin"
    done = client.post(f"{V1}/second-factor", data={"code": totp.code(key, now), "next": "https://evil.example/"})
    assert done.status_code == 303 and done.headers["location"] == "/"
    who = ok(client.get(f"{V1}/me"), models.Me)
    assert who["role"] == "admin" and who["pending_role"] is None and who["sees_everything"]
    assert client.get(f"{V1}/users").status_code == 200
    assert client.get(f"{V1}/second-factor", params={"next": "/ops"}).headers["location"] == "/ops"  # nothing to ask

    # the next login: the key is no longer shown, and the code that was used does not work again
    again = browser(world)
    assert log_in(world, again, github={"id": 99, "login": "klemenkenda"}).status_code == 303
    page = again.get(f"{V1}/second-factor")
    assert page.status_code == 200 and key not in page.text and "otpauth" not in page.text
    assert again.post(f"{V1}/second-factor", data={"code": totp.code(key, now)}).status_code == 403
    assert again.post(f"{V1}/second-factor", data={"code": totp.code(key, now + 1)}).status_code == 303
    assert again.get(f"{V1}/users").status_code == 200
    actions = [e["action"] for e in ok(again.get(f"{V1}/audit", params={"action": "second_factor."}))["items"]]
    assert actions.count("second_factor.ok") == 2 and actions.count("second_factor.refused") == 5
    assert actions[-1] == "second_factor.enrol"

    # nobody and a token get nowhere; a viewer is never asked
    assert browser(world).get(f"{V1}/second-factor").status_code == 401
    assert browser(world).post(f"{V1}/second-factor", data={"code": "123456"}).status_code == 401
    _, link = invite(again)
    viewer = browser(world)
    viewer.get(link)
    sent = log_in(world, viewer, "google")
    assert sent.status_code == 303 and sent.headers["location"] == "/"
    assert ok(viewer.get(f"{V1}/me"), models.Me)["pending_role"] is None


def test_a_lost_phone_is_reset_and_tries_are_limited(world, monkeypatch, capsys):
    admin = admin_browser(world)
    with world[0].connect() as conn:
        user_id, old = conn.execute("SELECT user_id, totp_secret FROM app_user WHERE role = 'admin'").fetchone()
    assert cli.main(["user", "set", "Klemenkenda", "--reset-second-factor"]) == 0
    assert admin.get(f"{V1}/me").json()["anonymous"]  # the sessions ended
    client = browser(world)
    log_in(world, client, github={"id": 99, "login": "klemenkenda"})
    new = second_factor(world, client)
    assert new != old and client.get(f"{V1}/users").status_code == 200
    assert client.delete(f"{V1}/users/{user_id}/second-factor", headers=CSRF).status_code == 200
    assert client.delete(f"{V1}/users/999/second-factor", headers=CSRF).status_code in (401, 403)  # own session ended
    # five tries a minute, then even the right code is refused
    monkeypatch.setattr(totp, "limiter", auth.Limiter(limit=5))
    client = browser(world)
    log_in(world, client, github={"id": 99, "login": "klemenkenda"})
    key = client.get(f"{V1}/second-factor").text.split("<code>")[1].split("</code>")[0].replace(" ", "")
    now = int(time.time() // totp.STEP)
    for _ in range(5):
        assert (
            client.post(
                f"{V1}/second-factor", data={"code": "999999" if totp.code(key, now) != "999999" else "1"}
            ).status_code
            == 403
        )
    assert client.post(f"{V1}/second-factor", data={"code": totp.code(key, now)}).status_code == 403


def test_the_codes_are_those_of_rfc_6238():
    key = base64.b32encode(b"12345678901234567890").decode()  # the test key of the RFC, appendix B
    assert [totp.code(key, t // 30) for t in (59, 1111111109, 1234567890, 2000000000)] == [
        "287082",
        "081804",
        "005924",
        "279037",
    ]
    assert totp.step_of(key, "287 082", now=59) == 1 and totp.step_of(key, "287082", now=89) == 1
    assert totp.step_of(key, "287082", now=120) is None and totp.step_of(key, "28708", now=59) is None
    assert len(totp.new_key()) == 32 and totp.new_key() != totp.new_key()
