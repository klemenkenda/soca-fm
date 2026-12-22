"""Plan 17 part 1: login with Google or GitHub by invitation, sessions, tokens, and what an Access lets through.

The providers are played by ``Fake``; nothing here talks to the network.
"""

import base64
import dataclasses
import json
import time
from urllib.parse import parse_qs, urlsplit

import pytest

psycopg = pytest.importorskip("psycopg")

from soca_fm import auth, config  # noqa: E402
from soca_fm.auth import cli, providers, secret  # noqa: E402
from soca_fm.auth.access import Access  # noqa: E402
from soca_fm.store import grants  # noqa: E402

SYSTEM = Access.system()


# ---------------------------------------------------------------------- without a database
def test_anonymous_sees_public_only_and_system_everything():
    anon = Access.anonymous()
    assert anon.is_anonymous and not anon.has_role("viewer") and anon.has_scope("read") and not anon.has_scope("ops")
    assert anon.clause("s.access_class", "s.source_id") == "(s.access_class = 'public')"
    assert anon.clause("e.access_class") == "e.access_class IN ('public')"
    assert anon.may_see("public", 3) and not anon.may_see("restricted", 3) and not anon.may_see("internal")
    assert anon.cache_key == "public" == Access.anonymous(clear_cookie=True).cache_key
    assert SYSTEM.clause("x.access_class", "x.source_id") == "TRUE" and SYSTEM.may_see("internal", 1)
    assert SYSTEM.has_role("admin") and not SYSTEM.is_anonymous and SYSTEM.cache_key == "all"


def test_the_clause_names_only_what_was_granted():
    a = Access(
        user_id=1, role="viewer", via="session", restricted_sources=frozenset({7, 3}), internal_sources=frozenset({7})
    )
    assert a.clause("s.access_class", "s.source_id") == (
        "(s.access_class = 'public' OR (s.access_class = 'restricted' AND s.source_id IN (3, 7))"
        " OR (s.access_class = 'internal' AND s.source_id IN (7)))"
    )
    assert a.may_see("restricted", 3) and not a.may_see("internal", 3) and a.may_see("internal", 7)
    assert not a.may_see("restricted", 4) and not a.may_see("restricted")  # no source: the person's ceiling
    assert a.cache_key not in ("public", "all") and a.cache_key == dataclasses.replace(a, user_id=2).cache_key
    with pytest.raises(ValueError):
        a.clause("s.access_class; DROP TABLE obs")
    with pytest.raises(ValueError):
        a.has_role("root")


def test_only_paths_of_our_own_site_are_returned_to():
    ok = ["/", "/ops", "/map?layer=rivers#x"]
    bad = [None, "", "ops", "//evil.example", "https://evil.example/", "/\\evil.example", "/a\nb"]
    bad += ["/x?u=http://e.example", "/" + "a" * 600]
    assert [auth.login.safe_path(p) for p in ok] == ok
    assert {auth.login.safe_path(p) for p in bad} == {"/"}


def test_csrf_header_is_needed_only_with_a_session_cookie():
    session = Access(user_id=1, role="viewer", via="session")
    token = Access(user_id=1, role="viewer", via="token")
    assert auth.csrf_ok("GET", {}, session) and not auth.csrf_ok("POST", {}, session)
    assert auth.csrf_ok("post", {"X-Requested-With": "soca"}, session)
    assert not auth.csrf_ok("DELETE", {"X-Requested-With": "XMLHttpRequest"}, session)
    assert auth.csrf_ok("POST", {}, token) and auth.csrf_ok("POST", {}, Access.anonymous())


def test_the_limiter_lets_ten_a_minute_through():
    limiter = auth.Limiter(limit=10, window=60)
    assert [limiter.allow("192.0.2.1", now=float(i)) for i in range(12)] == [True] * 10 + [False] * 2
    assert limiter.allow("192.0.2.2", now=11.0) and limiter.allow("192.0.2.1", now=61.0)


def test_secrets_are_long_and_stored_as_a_hash():
    a, b = secret.new(), secret.new("soca_")
    assert a != secret.new() and len(a) >= 43 and b.startswith("soca_")
    assert len(secret.digest(a)) == 64 and secret.digest(a) != a and secret.same(a, a) and not secret.same(a, b)


# ---------------------------------------------------------------------- the providers, played
class Answer:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def json(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


def id_token(**claims):
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"e30.{body}.sig"


class Fake:
    """Google and GitHub: remembers what it was asked, answers what the test sets."""

    def __init__(self):
        self.calls = []
        self.github_user = {"id": 4242, "login": "ana"}
        self.google_claims = None
        self.token_answer = None

    def post(self, url, **kw):
        self.calls.append(("POST", url, kw))
        if self.token_answer is not None:
            return self.token_answer
        if "google" in url:
            return Answer({"id_token": id_token(**self.google_claims), "access_token": "ya29"})
        return Answer({"access_token": "gho_x", "token_type": "bearer"})

    def get(self, url, **kw):
        self.calls.append(("GET", url, kw))
        if url.endswith("/user"):
            return Answer(self.github_user)
        name = url.rsplit("/", 1)[1]
        return Answer({"id": 99, "login": name.capitalize()}) if name != "nobody" else Answer({}, 404)


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setenv("SOCA_FM_SITE_URL", "https://twin.example")
    monkeypatch.setenv("SOCA_FM_REQUIRE_SECOND_FACTOR", "1")
    for name in ("GOOGLE", "GITHUB"):
        monkeypatch.setenv(f"SOCA_FM_{name}_CLIENT_ID", f"{name.lower()}-client")
        monkeypatch.setenv(f"SOCA_FM_{name}_CLIENT_SECRET", f"{name.lower()}-secret")
    config.reload()
    yield
    monkeypatch.undo()
    config.reload()


def google_claims(nonce, **changes):
    claims = {
        "iss": "https://accounts.google.com",
        "aud": "google-client",
        "exp": time.time() + 300,
        "nonce": nonce,
        "sub": "1122334455",
        "email": "ana@example.org",
        "email_verified": True,
    }
    return {**claims, **changes}


def test_the_authorize_addresses(site):
    url = urlsplit(providers.get("google").authorize_url("STATE", "NONCE", "VERIFIER"))
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert url.netloc == "accounts.google.com" and q["client_id"] == "google-client" and q["state"] == "STATE"
    assert q["redirect_uri"] == "https://twin.example/api/v1/auth/callback/google" and q["nonce"] == "NONCE"
    assert q["scope"] == "openid email" and q["code_challenge_method"] == "S256"
    assert q["code_challenge"] == providers.challenge("VERIFIER") != "VERIFIER" and "secret" not in url.query
    q = parse_qs(urlsplit(providers.get("github").authorize_url("S", "N", "V")).query)
    assert q["scope"] == ["read:user"] and q["redirect_uri"] == ["https://twin.example/api/v1/auth/callback/github"]
    assert providers.enabled() == ["google", "github"]


def test_a_provider_without_a_client_is_off(site, monkeypatch):
    monkeypatch.setenv("SOCA_FM_GOOGLE_CLIENT_SECRET", "")
    assert providers.enabled() == ["github"]
    for name in ("google", "facebook", ""):
        with pytest.raises(auth.LoginRefused):
            providers.get(name)


def test_google_checks_issuer_audience_expiry_and_nonce(site):
    fake = Fake()
    fake.google_claims = google_claims("N")
    who = providers.get("google").exchange("CODE", "VERIFIER", "N", fake)
    assert (who.provider, who.subject, who.email, who.email_verified) == (
        "google",
        "1122334455",
        "ana@example.org",
        True,
    )
    sent = fake.calls[0][2]["data"]
    assert sent["code"] == "CODE" and sent["code_verifier"] == "VERIFIER" and sent["client_secret"] == "google-secret"
    wrongs = [{"iss": "https://evil.example"}, {"aud": "another-client"}, {"exp": time.time() - 1}]
    wrongs += [{"nonce": "other"}, {"sub": ""}]
    for wrong in wrongs:
        fake.google_claims = {**google_claims("N"), **wrong}
        with pytest.raises(auth.LoginRefused):
            providers.get("google").exchange("CODE", "VERIFIER", "N", fake)
    answers = [Answer({"error": "invalid_grant"}), Answer({}, 500), Answer({"id_token": "garbage"})]
    answers += [Answer(ValueError("html"))]
    for answer in answers:
        fake.token_answer = answer
        with pytest.raises(auth.LoginRefused):
            providers.get("google").exchange("CODE", "VERIFIER", "N", fake)


def test_github_identity_is_the_number_not_the_name(site):
    fake = Fake()
    who = providers.get("github").exchange("CODE", "V", "N", fake)
    assert (who.provider, who.subject, who.login_hint, who.email) == ("github", "4242", "ana", None)
    assert fake.calls[1][2]["headers"]["Authorization"] == "Bearer gho_x"
    fake.github_user = {"login": "ana"}
    with pytest.raises(auth.LoginRefused):
        providers.get("github").exchange("CODE", "V", "N", fake)
    fake.token_answer = Answer({"error": "bad_verification_code"})  # GitHub says so with status 200
    with pytest.raises(auth.LoginRefused):
        providers.get("github").exchange("CODE", "V", "N", fake)


# ---------------------------------------------------------------------- with a database
def make_user(db, login="ana", role="viewer", org="URSZR", **kw):
    return auth.users.create(db, SYSTEM, login, login.title(), org, role=role, **kw)


def log_in(db, provider="github", invitation=None, fake=None, next_path=None, **finish):
    """The whole round trip as the API will do it. Returns the LoginResult."""
    fake = fake or Fake()
    start = auth.login.begin(db, provider, next_path, invitation)
    state = parse_qs(urlsplit(start.url).query)["state"][0]
    assert state == start.state
    if provider == "google" and fake.google_claims is None:
        nonce = db.execute("SELECT nonce FROM login_state WHERE state_hash = %s", [secret.digest(state)]).fetchone()[0]
        fake.google_claims = google_claims(nonce)
    db.commit()
    sent_state, cookie = finish.pop("state", state), finish.pop("cookie", state)
    return auth.login.finish(db, provider, "CODE", sent_state, cookie, http=fake, **finish)


def audit_actions(db):
    return [r[0] for r in db.execute("SELECT action FROM audit_log ORDER BY at, action").fetchall()]


def count(db, table):
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_a_stranger_is_refused_and_nothing_is_created(db, site):
    make_user(db)
    db.commit()
    for provider in ("github", "google"):
        with pytest.raises(auth.LoginRefused) as refused:
            log_in(db, provider)
        assert str(refused.value) == "Login refused." and refused.value.reason == "not invited"
    assert count(db, "app_user") == 1 and count(db, "user_identity") == 0 and count(db, "user_session") == 0
    assert count(db, "login_state") == 0
    rows = db.execute("SELECT detail FROM audit_log WHERE action = 'login.refused' ORDER BY at").fetchall()
    assert [r[0]["provider"] for r in rows] == ["github", "google"] and rows[0][0]["subject"] == "4242"
    assert "example.org" not in json.dumps([r[0] for r in rows])  # no address of a stranger is kept


def test_an_invitation_binds_one_identity_once(db, site):
    user_id = make_user(db)
    token = auth.invitations.create(db, SYSTEM, user_id)
    stored = db.execute("SELECT token_hash FROM invitation").fetchone()[0]
    assert stored == secret.digest(token) != token
    done = log_in(db, "github", token, next_path="/map", ip="192.0.2.7", user_agent="pytest")
    assert done.invited and done.next_path == "/map" and done.access.user_id == user_id
    assert done.access.role == "viewer"
    assert db.execute("SELECT provider, subject, login_hint FROM user_identity").fetchall() == [
        ("github", "4242", "ana")
    ]
    assert db.execute("SELECT used_at IS NOT NULL FROM invitation").fetchone()[0]
    # the same person comes again without the link
    again = log_in(db, "github")
    assert not again.invited and again.access.user_id == user_id and again.session_id != done.session_id
    # somebody else finds the link
    other = Fake()
    other.github_user = {"id": 666, "login": "mallory"}
    with pytest.raises(auth.LoginRefused):
        log_in(db, "github", token, fake=other)
    assert count(db, "user_identity") == 1
    assert {"user.create", "invitation.create", "identity.link", "login.ok", "login.refused"} <= set(audit_actions(db))


def test_an_invitation_expires_and_a_new_one_replaces_the_old(db, site):
    user_id = make_user(db)
    old = auth.invitations.create(db, SYSTEM, user_id)
    new = auth.invitations.create(db, SYSTEM, user_id)
    db.execute("UPDATE invitation SET expires_at = now() - interval '1 second'")
    for token in (old, new, "made-up"):
        with pytest.raises(auth.LoginRefused):
            log_in(db, "github", token)
    fresh = auth.invitations.create(db, SYSTEM, user_id)
    assert log_in(db, "google", fresh).invited
    with pytest.raises(auth.Forbidden):
        auth.invitations.create(db, Access(user_id=user_id, role="operator", via="session"), user_id)


def test_identities_are_not_matched_by_address(db, site):
    ana = make_user(db, email="ana@example.org")
    log_in(db, "github", auth.invitations.create(db, SYSTEM, ana))
    with pytest.raises(auth.LoginRefused):  # Google says the same address: still a stranger
        log_in(db, "google")
    assert count(db, "user_identity") == 1


def test_a_second_identity_is_added_from_a_session(db, site):
    ana = make_user(db)
    first = log_in(db, "github", auth.invitations.create(db, SYSTEM, ana))
    start = auth.login.link(db, first.access, "google", "/account")
    state = start.state
    nonce = db.execute("SELECT nonce FROM login_state WHERE state_hash = %s", [secret.digest(state)]).fetchone()[0]
    db.commit()
    fake = Fake()
    fake.google_claims = google_claims(nonce)
    done = auth.login.finish(db, "google", "CODE", state, state, http=fake)
    assert done.invited and done.access.user_id == ana and done.next_path == "/account"
    assert sorted(i["provider"] for i in auth.users.identities(db, ana)) == ["github", "google"]
    with pytest.raises(auth.LoginRefused):
        auth.login.link(db, Access.anonymous(), "google")
    # an identity that belongs to one account cannot be bound to another
    bob = make_user(db, "bob")
    with pytest.raises(auth.LoginRefused) as refused:
        log_in(db, "github", auth.invitations.create(db, SYSTEM, bob))
    assert refused.value.reason == "identity belongs to another account"
    assert count(db, "user_identity") == 2


def test_the_state_is_bound_to_the_browser_and_works_once(db, site):
    ana = make_user(db)
    log_in(db, "github", auth.invitations.create(db, SYSTEM, ana))
    with pytest.raises(auth.LoginRefused):
        log_in(db, "github", cookie="another-browser")
    with pytest.raises(auth.LoginRefused):
        log_in(db, "github", cookie=None)
    with pytest.raises(auth.LoginRefused):
        auth.login.finish(db, "github", "CODE", "never-issued", "never-issued", http=Fake())
    start = auth.login.begin(db, "github")
    db.commit()
    with pytest.raises(auth.LoginRefused):  # a state of GitHub shown at Google's callback
        auth.login.finish(db, "google", "CODE", start.state, start.state, http=Fake())
    start = auth.login.begin(db, "github")
    db.commit()
    assert auth.login.finish(db, "github", "CODE", start.state, start.state, http=Fake()).access.user_id == ana
    with pytest.raises(auth.LoginRefused):  # the same answer replayed
        auth.login.finish(db, "github", "CODE", start.state, start.state, http=Fake())
    start = auth.login.begin(db, "github")
    db.execute("UPDATE login_state SET expires_at = now() - interval '1 second'")
    db.commit()
    with pytest.raises(auth.LoginRefused):
        auth.login.finish(db, "github", "CODE", start.state, start.state, http=Fake())


def test_sessions_resolve_idle_out_end_and_die_with_the_account(db, site):
    ana = make_user(db, role="operator")
    sid = log_in(db, "github", auth.invitations.create(db, SYSTEM, ana), ip="192.0.2.7").session_id
    assert db.execute("SELECT id_hash FROM user_session").fetchone()[0] == secret.digest(sid)
    who = auth.resolve(db, session_cookie=sid)
    # an operator is an analyst until the second factor is given in the session
    assert (who.user_id, who.role, who.pending_role, who.via) == (ana, "analyst", "operator", "session")
    assert not who.has_scope("ops") and who.has_scope("write:scenarios")
    db.execute("UPDATE user_session SET second_factor = now()")
    who = auth.resolve(db, session_cookie=sid)
    assert (who.user_id, who.role, who.via, who.clear_cookie) == (ana, "operator", "session", False)
    assert who.pending_role is None
    assert who.has_role("viewer") and who.has_role("operator") and not who.has_role("admin")
    assert who.has_scope("ops") and who.has_scope("write:scenarios") and who.session == secret.digest(sid)
    assert auth.resolve(db).is_anonymous and not auth.resolve(db).clear_cookie
    gone = auth.resolve(db, session_cookie="not-a-session")
    assert gone.is_anonymous and gone.clear_cookie

    db.execute("UPDATE user_session SET last_seen = now() - interval '13 hours'")
    assert auth.resolve(db, session_cookie=sid).clear_cookie  # idle for more than 12 hours
    db.execute("UPDATE user_session SET last_seen = now() - interval '5 minutes'")
    assert auth.resolve(db, session_cookie=sid).user_id == ana
    assert db.execute("SELECT last_seen > now() - interval '1 minute' FROM user_session").fetchone()[0]
    db.execute("UPDATE user_session SET expires_at = now() - interval '1 second'")
    assert auth.resolve(db, session_cookie=sid).is_anonymous  # seven days are over

    sid = log_in(db, "github").session_id
    assert count(db, "user_session") == 1  # a login sweeps the expired
    auth.sessions.end(db, auth.resolve(db, session_cookie=sid).session)
    assert auth.resolve(db, session_cookie=sid).is_anonymous

    sid = log_in(db, "github").session_id
    auth.users.update(db, SYSTEM, ana, enabled=False)
    assert auth.resolve(db, session_cookie=sid).is_anonymous and count(db, "user_session") == 0
    db.commit()
    with pytest.raises(auth.LoginRefused) as refused:
        log_in(db, "github")
    assert refused.value.reason == "disabled"


def test_tokens_are_shown_once_scoped_and_never_exceed_their_owner(db, site):
    ana = make_user(db, role="analyst")
    session = log_in(db, "github", auth.invitations.create(db, SYSTEM, ana)).access
    token, token_id = auth.tokens.create(db, session, "notebook", ["read", "write:scenarios"], days=30)
    assert token.startswith("soca_")
    assert db.execute("SELECT token_hash FROM api_token").fetchone()[0] == secret.digest(token)
    who = auth.resolve(db, bearer=token, ip="192.0.2.7")
    assert (who.user_id, who.via) == (ana, "token") and who.scopes == {"read", "write:scenarios"}
    assert who.cache_key == "public"  # no read:restricted
    listed = auth.tokens.list_own(db, session)
    assert [t["label"] for t in listed] == ["notebook"] and "token_hash" not in listed[0] and listed[0]["last_used"]

    with pytest.raises(auth.Forbidden):  # an analyst has no ops scope
        auth.tokens.create(db, session, "x", ["ops"])
    with pytest.raises(auth.Forbidden):  # a token cannot make tokens
        auth.tokens.create(db, who, "x")
    with pytest.raises(ValueError):
        auth.tokens.create(db, session, "x", ["everything"])
    for bad in ("soca_wrong", "wrong", token[:-1]):
        with pytest.raises(auth.AuthError):
            auth.resolve(db, bearer=bad)

    auth.users.update(db, SYSTEM, ana, role="viewer")  # demoted: the scope is gone at once
    assert auth.resolve(db, bearer=token).scopes == {"read"}
    auth.resolve(db, bearer=token, ip="198.51.100.9")
    assert "token.new_ip" in audit_actions(db)

    db.execute("UPDATE api_token SET expires_at = now() - interval '1 second'")
    with pytest.raises(auth.AuthError):
        auth.resolve(db, bearer=token)
    db.execute("UPDATE api_token SET expires_at = now() + interval '1 day'")
    assert not auth.tokens.revoke(db, Access(user_id=ana + 100, role="viewer", via="session"), token_id)
    assert auth.tokens.revoke(db, session, token_id) and not auth.tokens.revoke(db, session, token_id)
    with pytest.raises(auth.AuthError):
        auth.resolve(db, bearer=token)


def seed_data(db):
    """Three sources (public, restricted, internal) with one series each, and entities of each class."""
    ids = {}
    for name, cls in (("open", "public"), ("licensed", "restricted"), ("meters", "internal")):
        ids[name] = db.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES (%s, %s, 'test', %s) RETURNING source_id",
            [name, name, cls],
        ).fetchone()[0]
        db.execute(
            "INSERT INTO series (key, source_id, access_class) VALUES (%s, %s, %s)", [f"{name}:1", ids[name], cls]
        )
    db.execute(
        "INSERT INTO series (key, source_id, access_class) VALUES ('meters:open', %s, 'public')", [ids["meters"]]
    )
    db.execute("INSERT INTO entity_type (code, name_en, geom_kind) VALUES ('thing', 'Thing', 'point')")
    for cls in auth.CLASSES:
        db.execute("INSERT INTO entity (type, name, access_class) VALUES ('thing', %s, %s)", [cls, cls])
    return ids


def series_seen(db, access):
    where = access.clause("s.access_class", "s.source_id")
    return [r[0] for r in db.execute(f"SELECT key FROM series s WHERE {where} AND s.key LIKE %s ORDER BY 1", ["%"])]


def entities_seen(db, access):
    where = access.clause("e.access_class")
    return [r[0] for r in db.execute(f"SELECT name FROM entity e WHERE {where} ORDER BY 1")]


def test_grants_decide_what_is_seen(db, site):
    ids = seed_data(db)
    public = ["meters:open", "open:1"]
    ana = make_user(db, "ana", org="URSZR")
    bob = make_user(db, "bob", org="ARSO")
    root = make_user(db, "root", role="admin", org="IJS")
    op = make_user(db, "op", role="operator", org="IJS")

    def access(user_id, **kw):
        return auth.for_user(db, user_id, **kw)

    assert series_seen(db, Access.anonymous()) == public and entities_seen(db, Access.anonymous()) == ["public"]
    assert series_seen(db, access(ana)) == public and entities_seen(db, access(ana)) == ["public"]  # no grants
    assert series_seen(db, access(op)) == public  # a role is not a grant
    assert len(series_seen(db, access(root))) == 4 and len(entities_seen(db, access(root))) == 3
    assert len(series_seen(db, SYSTEM)) == 4

    auth.users.grant(db, SYSTEM, "licensed", org="URSZR")  # to an institution
    assert series_seen(db, access(ana)) == ["licensed:1", *public] and series_seen(db, access(bob)) == public
    assert access(ana).restricted_sources == {ids["licensed"]} and access(ana).cache_key != access(bob).cache_key

    auth.users.grant(db, SYSTEM, "meters", user_id=bob)  # restricted of an internal source: nothing more
    assert series_seen(db, access(bob)) == public
    auth.users.grant(db, SYSTEM, "meters", user_id=bob, access_class="internal")  # raised in place
    assert series_seen(db, access(bob)) == ["meters:1", *public] and count(db, "source_grant") == 2
    assert access(bob).may_see("internal", ids["meters"]) and not access(bob).may_see("restricted", ids["licensed"])

    auth.users.update(db, SYSTEM, ana, data_class="restricted")  # things without a source
    assert entities_seen(db, access(ana)) == ["public", "restricted"]

    # a token without read:restricted sees public data, whoever owns it
    assert series_seen(db, access(root, via="token", scopes=frozenset({"read"}))) == public
    assert len(series_seen(db, access(root, via="token", scopes=frozenset({"read", "read:restricted"})))) == 4

    assert auth.users.revoke(db, SYSTEM, "licensed", org="URSZR")
    assert not auth.users.revoke(db, SYSTEM, "licensed", org="URSZR")
    assert series_seen(db, access(ana)) == public
    with pytest.raises(LookupError):
        auth.users.grant(db, SYSTEM, "no-such-source", user_id=ana)
    with pytest.raises(ValueError):
        auth.users.grant(db, SYSTEM, "licensed", user_id=ana, access_class="public")
    with pytest.raises(auth.Forbidden):
        auth.users.grant(db, access(op), "licensed", user_id=op)
    with pytest.raises(auth.AuthError):
        access(10_000)


def test_only_admins_change_accounts_and_the_last_admin_stays(db):
    root = make_user(db, "root", role="admin", org="IJS")
    ana = make_user(db, "ana")
    admin = auth.for_user(db, root)
    viewer = auth.for_user(db, ana)
    for call in (
        lambda: auth.users.create(db, viewer, "eve", "Eve", "X"),
        lambda: auth.users.update(db, viewer, ana, role="admin"),
        lambda: auth.users.list_all(db, viewer),
        lambda: auth.users.create(db, Access.anonymous(), "eve", "Eve", "X"),
    ):
        with pytest.raises(auth.Forbidden):
            call()
    with pytest.raises(auth.Forbidden):
        auth.users.update(db, admin, root, enabled=False)
    with pytest.raises(auth.Forbidden):
        auth.users.update(db, admin, root, role="operator")
    auth.users.update(db, admin, ana, role="admin")
    auth.users.update(db, admin, root, role="operator")  # now there is another
    with pytest.raises(ValueError):
        auth.users.update(db, SYSTEM, ana, password_hash="x")
    with pytest.raises(ValueError):
        auth.users.create(db, SYSTEM, "x", "X", "")  # no institution
    with pytest.raises(psycopg.errors.UniqueViolation):
        auth.users.create(db, SYSTEM, "ana", "Another Ana", "X")
    db.rollback()


def test_the_first_admin_is_written_by_githubs_number_and_only_once(db, site):
    user_id = cli.bootstrap_admin(db, "klemenkenda", http=Fake())
    assert db.execute("SELECT login, role, data_class FROM app_user").fetchall() == [
        ("Klemenkenda", "admin", "internal")
    ]
    assert db.execute("SELECT provider, subject FROM user_identity").fetchall() == [("github", "99")]
    with pytest.raises(SystemExit):
        cli.bootstrap_admin(db, "somebody-else", http=Fake())
    db.commit()
    fake = Fake()
    fake.github_user = {"id": 99, "login": "renamed-since"}  # the name changed, the number did not
    done = log_in(db, "github", fake=fake)
    assert done.access.user_id == user_id and done.access.pending_role == "admin" and not done.access.everything
    assert auth.for_user(db, user_id).everything and auth.for_user(db, user_id).has_role("admin")
    impostor = Fake()
    impostor.github_user = {"id": 100, "login": "Klemenkenda"}  # the name taken by somebody else
    with pytest.raises(auth.LoginRefused):
        log_in(db, "github", fake=impostor)
    with pytest.raises(LookupError):
        providers.github_id("nobody", Fake())


def test_the_read_only_role_sees_none_of_it():
    new = {"user_identity", "invitation", "user_session", "login_state", "source_grant"}
    assert new <= set(grants.PRIVATE)


def test_the_command_line(db_schema, site, monkeypatch, capsys):
    from soca_fm.store import db as store_db

    join = "&" if "?" in db_schema.url else "?"
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", f"{db_schema.url}{join}options=-csearch_path%3D{db_schema.name},public")
    config.reload()
    store_db.close()
    try:
        with db_schema.connect() as conn:
            conn.execute("INSERT INTO source (name, title, domain) VALUES ('licensed', 'L', 'test')")
        assert cli.main(["user", "add", "ana", "--name", "Ana A.", "--org", "URSZR", "--role", "analyst"]) == 0
        assert cli.main(["invite", "ana"]) == 0
        out = capsys.readouterr().out
        link = next(line.strip() for line in out.splitlines() if "/auth/invite/" in line)
        assert link.startswith("https://twin.example/api/v1/auth/invite/")
        assert cli.main(["grant", "licensed", "--org", "URSZR"]) == 0
        assert cli.main(["user", "set", "ana", "--data-class", "restricted"]) == 0
        assert cli.main(["user", "list"]) == 0
        assert "analyst" in capsys.readouterr().out
        assert cli.main(["logout-all"]) == 0
        with pytest.raises(SystemExit):
            cli.main(["invite", "nobody"])
        with db_schema.connect() as conn:
            token = link.rsplit("/", 1)[1]
            assert conn.execute("SELECT token_hash FROM invitation").fetchone()[0] == secret.digest(token)
            assert conn.execute("SELECT count(*) FROM audit_log WHERE user_id IS NULL").fetchone()[0] >= 4
    finally:
        store_db.close()


def test_read_series_gives_nothing_for_a_series_the_caller_may_not_see(db, site):
    import datetime as dt

    from soca_fm.store.read import read_series, resolution_for

    ids = seed_data(db)
    series = dict(db.execute("SELECT key, series_id FROM series").fetchall())
    t0 = dt.datetime(2026, 12, 20, tzinfo=dt.UTC)
    for sid in series.values():
        db.execute(
            "INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, 1.0), (%s, %s, 2.0)",
            [sid, t0, sid, t0 + dt.timedelta(days=40)],
        )
    everything = sorted(series.values())
    public = sorted([series["open:1"], series["meters:open"]])

    def seen(access):
        return sorted(set(read_series(everything, access=access, conn=db).series_id.tolist()))

    ana = make_user(db)
    assert seen(SYSTEM) == everything and seen(Access.anonymous()) == public == seen(auth.for_user(db, ana))
    auth.users.grant(db, SYSTEM, "licensed", user_id=ana)
    assert seen(auth.for_user(db, ana)) == sorted([*public, series["licensed:1"]])
    hidden = [series["meters:1"]]
    assert read_series(hidden, access=Access.anonymous(), conn=db).empty  # as an id that does not exist
    assert read_series([10**9], access=SYSTEM, conn=db).empty
    assert resolution_for(hidden, t0, t0 + dt.timedelta(days=40), 1, access=SYSTEM, conn=db) == "1d"
    assert (
        resolution_for(hidden, t0, t0 + dt.timedelta(days=40), 1, access=Access.anonymous(), conn=db) == "1d"
    )  # nothing learnt: the default
    with pytest.raises(TypeError):
        read_series(everything, conn=db)  # no default: the caller must say who asks
    assert ids["meters"] not in auth.for_user(db, ana).internal_sources
