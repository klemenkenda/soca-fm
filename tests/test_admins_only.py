"""A source for admins only (D-202): nobody else learns of it, whatever was granted, and all of it can be deleted.

The source here is made up; it carries the name of the real one, so the rules of the code hold for it.
"""

import json
import time

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from fastapi.testclient import TestClient  # noqa: E402
from test_access_rules import _walk, hidden  # noqa: E402, F401  (fixtures)
from test_api import app, twin  # noqa: E402, F401  (fixtures)

from soca_fm import admins_only, auth  # noqa: E402
from soca_fm.api import PREFIX, deps  # noqa: E402
from soca_fm.assist import bundle  # noqa: E402
from soca_fm.auth import Access  # noqa: E402
from soca_fm.events import counts  # noqa: E402
from soca_fm.jobs import alerts, backup  # noqa: E402
from soca_fm.jobs import common as jobs  # noqa: E402
from soca_fm.registry import removal, sources  # noqa: E402
from soca_fm.store.queries import registry  # noqa: E402

NAME = "celje_cuts"
SYSTEM = Access.system()


def add_source(conn):
    """The source with two cuts of now, one with a place, and grants on it that somebody wrote past the rules."""
    sid = conn.execute(
        "INSERT INTO source (name, title, domain, publisher, access_class) "
        "VALUES (%s, 'SECRET-celje-title', 'energy', 'P', 'internal') RETURNING source_id", [NAME]
    ).fetchone()[0]  # fmt: skip
    conn.execute("INSERT INTO event_type (code, name_en) VALUES ('power_cut', 'Power cut') ON CONFLICT DO NOTHING")
    conn.execute(
        "INSERT INTO event (type, source_id, ext_id, t_start, t_end, geom, access_class, attrs) VALUES "
        "('power_cut', %(s)s, 'SECRET-celje-1', now() - interval '1 hour', now() + interval '1 hour', "
        " ST_SetSRID(ST_MakePoint(14.5, 46.05), 4326), 'internal', %(a)s), "
        "('power_cut', %(s)s, 'SECRET-celje-2', now() - interval '1 hour', now() + interval '1 hour', NULL, 'internal', %(a)s)",
        {"s": sid, "a": json.dumps({"note": "SECRET-celje-note"})},
    )
    return sid


def test_the_class_and_the_list_agree():
    assert sources.ADMINS_ONLY is admins_only.NAMES and NAME in admins_only.NAMES
    assert all(sources.access_class(n) == "internal" for n in admins_only.NAMES)
    assert not {c.source for c in counts.COUNTS} & admins_only.NAMES
    assert bundle.hidden(NAME) and bundle.hidden(f"dl_{NAME}")
    assert all(backup.skipped(f"raw/{n}/files/x.json.gz") for n in admins_only.NAMES)


def test_a_record_of_the_scheduler_loses_what_names_it():
    record = {
        "jobs": {NAME: {"rows": 3}, "loader": {"rows": 1}},
        "alerts": {"open": [{"key": f"failing:{NAME}"}, {"key": "x", "job": NAME}, {"key": "disk"}]},
        "downloads": [{"command": f"{NAME} archive"}, {"command": "eles archive"}],
    }
    assert admins_only.without(record) == {
        "jobs": {"loader": {"rows": 1}}, "alerts": {"open": [{"key": "disk"}]}, "downloads": [{"command": "eles archive"}],
    }  # fmt: skip
    assert admins_only.named(f"dl_{NAME}") and not admins_only.named("celje_cutshort") and not admins_only.named(None)


def test_no_grant_opens_it_and_no_token_shows_it(db):
    sid = add_source(db)
    ana = auth.users.create(db, SYSTEM, "ana", "Ana", "URSZR", data_class="internal")
    root = auth.users.create(db, SYSTEM, "root", "Root", "IJS", role="admin")
    for who in ({"user_id": ana}, {"org": "URSZR"}):
        with pytest.raises(ValueError, match="admins only"):
            auth.users.grant(db, SYSTEM, NAME, access_class="internal", **who)
    group = db.execute("INSERT INTO user_group (name) VALUES ('g') RETURNING group_id").fetchone()[0]
    db.execute("INSERT INTO user_group_member (group_id, user_id) VALUES (%s, %s)", [group, ana])
    for column, value in (("user_id", ana), ("org", "URSZR"), ("group_id", group)):  # past the rule, or from before it
        db.execute(
            f"INSERT INTO source_grant ({column}, source_id, access_class) VALUES (%s, %s, 'internal')", [value, sid]
        )

    def seen(access):
        where = access.clause("e.access_class", "e.source_id")
        n = db.execute(f"SELECT count(*) FROM event e WHERE {where}").fetchone()[0]
        assert access.may_see("internal", sid) == (n == 2)
        return n

    admin = auth.for_user(db, root)
    token = auth.for_user(db, root, via="token", scopes=frozenset({"read", "read:restricted", "ops"}))
    assert seen(Access.anonymous()) == 0 and seen(auth.for_user(db, ana)) == 0
    assert seen(admin) == 2 and seen(token) == 0 and seen(SYSTEM) == 2
    assert token.everything and token.cache_key != admin.cache_key  # an answer kept for one is not given to the other


def test_the_totals_are_the_same_with_and_without_it(db):
    before = registry.totals(db), registry.growth(db, 3)
    add_source(db)
    assert (registry.totals(db), registry.growth(db, 3)) == before


def test_every_get_endpoint_keeps_it_from_all_but_a_logged_in_admin(app, hidden, monkeypatch, tmp_path):  # noqa: F811
    from soca_fm.store import db as store_db

    values, _, nobody, root = hidden
    app.state.anonymous_per_minute = app.state.authenticated_per_minute = 100_000
    monkeypatch.setattr(auth, "login_limiter", auth.Limiter(limit=100_000))
    with store_db.connect() as conn:
        sid = add_source(conn)
        op = auth.users.create(conn, SYSTEM, "op", "Op", "Here", role="operator")
        for who in (nobody, op):
            conn.execute(
                "INSERT INTO source_grant (user_id, source_id, access_class) VALUES (%s, %s, 'internal')", [who, sid]
            )
        mine = [r[0] for r in conn.execute("SELECT event_id FROM event WHERE source_id = %s", [sid]).fetchall()]
    values = {**values, "hidden_event": mine}
    now = time.time()
    service = {"command": f"{NAME} poll", "group": "live", "title": "SECRET-celje-job", "kind": "every", "every": 30}
    problem = {"level": "warning", "title": "SECRET-celje-alert", "text": "", "since": now, "job": NAME}
    state = {
        "at": now, "host": "here", "services": {NAME: service}, "jobs": {NAME: {"health": "warning", "rows": 1}},
        "downloads": {}, "alerts": {"open": {f"failing:{NAME}": problem}},
    }  # fmt: skip
    monkeypatch.setattr(jobs, "STATE", tmp_path / "state.json")
    (tmp_path / "state.json").write_text(json.dumps(state), encoding="utf-8")

    callers = {"nobody": (nobody, {}), "operator": (op, {}), "admin": (root, {}),
               "token": (root, {"via": "token", "scopes": frozenset({"read", "read:restricted", "ops"})})}  # fmt: skip

    def resolve(conn, session_cookie=None, bearer=None, ip=None):
        user_id, how = callers[bearer]
        return auth.for_user(conn, user_id, **how)

    monkeypatch.setattr(deps, "resolve", resolve)
    status = {}
    for who in ("anonymous", "nobody", "operator", "admin", "token", "anonymous", "nobody", "operator"):
        headers = {} if who == "anonymous" else {"Authorization": f"Bearer {who}"}
        client = TestClient(app, headers=headers, follow_redirects=False)
        text = ""
        for url, params, _, r, body in _walk(app, client, values):
            if who == "admin":
                text += body
                continue
            leaked = [w for w in ("SECRET-celje", NAME) if w in body]
            if who == "token" and "/auth/" in url:  # an admin's list of the grants names the source
                leaked = [w for w in leaked if w != NAME]
            assert not leaked, f"{who}: GET {url} {params} shows {leaked}"
        if who == "admin":
            assert all(
                w in text for w in ("SECRET-celje-1", "SECRET-celje-note", "SECRET-celje-title", "SECRET-celje-alert")
            )
        if who in ("operator", "token"):
            assert client.get(f"{PREFIX}/ops/jobs/{NAME}/log").status_code == 404
        status[who] = client.get(f"{PREFIX}/status").json()
    assert (
        status["nobody"]["feeds_hidden"] == status["operator"]["feeds_hidden"] == 0
    )  # not even that there is one more feed


def test_the_command_shows_first_and_then_deletes_all_of_it(db, tmp_path, monkeypatch):
    sid = add_source(db)
    other = db.execute(
        "INSERT INTO source (name, title, domain, access_class) VALUES ('other', 'o', 'test', 'public') RETURNING source_id"
    ).fetchone()[0]
    db.execute(
        "INSERT INTO event (type, source_id, ext_id, t_start, access_class) VALUES ('power_cut', %s, 'o', now(), 'public')",
        [other],
    )
    db.execute("INSERT INTO source_grant (org, source_id, access_class) VALUES ('X', %s, 'internal')", [sid])
    kept = []
    for path, mine in ((f"raw/{NAME}/files/20260101/a.json.gz", True), (f"logs/{NAME}.log", True), ("raw/power_cuts/files/b.json.gz", False), ("logs/loader.log", False)):  # fmt: skip
        f = tmp_path / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
        kept += [] if mine else [f]
    monkeypatch.setattr(jobs, "CONTROL", tmp_path / "control")

    found = removal.plan(db, NAME, tmp_path)
    assert found["files"] == 2 and found["rows"]["event"] == 2 and found["rows"]["source_grant"] == 1
    assert "nothing is yet" in removal.said(found, False)
    with pytest.raises(removal.Refused, match="not paused"):
        removal.remove(db, NAME, tmp_path)
    with pytest.raises(removal.Refused, match="not a source for admins only"):
        removal.plan(db, "other", tmp_path)
    assert removal.plan(db, NAME, tmp_path) == found  # neither showing nor refusing changed anything

    (tmp_path / "control").mkdir()
    (tmp_path / "control" / f"pause-{NAME}").touch()
    removal.remove(db, NAME, tmp_path)
    after = removal.plan(db, NAME, tmp_path)
    assert after["source_id"] is None and not after["files"] and not any(after["rows"].values())
    assert db.execute("SELECT count(*) FROM source_grant").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM event").fetchone()[0] == 1 and all(f.exists() for f in kept)
    removal.remove(db, NAME, tmp_path)  # a second run finds nothing and does no harm


def test_a_mail_does_not_say_what_it_is_about(monkeypatch, tmp_path):
    sent = []
    monkeypatch.setattr(jobs, "JOBS", tmp_path)
    monkeypatch.setattr(alerts, "send", lambda subject, body: sent.append(subject + body) or True)
    a = alerts.Alerts()
    found = {
        f"failing:{NAME}": {
            "level": "critical",
            "title": "Cuts of C.: failed",
            "text": "HTTP 500 at Laško",
            "job": "x",
        },
        "late:nap": {"level": "critical", "title": "nap: no new data", "text": "since noon", "job": "nap"},
    }
    a.update(found)
    a.mail("https://here")
    assert "a source for admins only has a problem" in sent[0] and "nap: no new data" in sent[0]
    a = alerts.Alerts(a.dump())  # survives a restart
    a.update({})
    a.last_mail = 0
    a.mail("https://here")
    assert len(sent) == 2 and "Solved" in sent[1]
    assert not [w for m in sent for w in (NAME, "Cuts of C.", "HTTP 500", "Laško") if w in m]
    # the page of the jobs has the words, for admins alone
    assert "HTTP 500" in (tmp_path / "alerts.jsonl").read_text("utf-8")
