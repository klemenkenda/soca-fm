"""News (D-190): who sees and counts which message, how far one has read, and what may be sent."""

import json
import re
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from fastapi.testclient import TestClient  # noqa: E402
from test_api import V1, app, twin  # noqa: E402, F401  (fixtures)

from soca_fm import config, news  # noqa: E402
from soca_fm.api import deps, models  # noqa: E402
from soca_fm.api.access import Access  # noqa: E402
from soca_fm.auth import access as accounts  # noqa: E402
from soca_fm.news.__main__ import main  # noqa: E402

CSRF = {"x-requested-with": "soca"}
CLOSED = "n_closed"
WHO = {"viewer": "viewer", "inside": "viewer", "operator": "operator", "admin": "admin"}


def number_of(conn, source):
    return conn.execute("SELECT source_id FROM source WHERE name = %s", [source]).fetchone()[0]


@pytest.fixture
def world(app, twin, monkeypatch):  # noqa: F811
    """Four real accounts, two dashboards of which one is restricted, and one source of each kind."""
    with twin.connect() as conn:
        ids = {
            login: conn.execute(
                "INSERT INTO app_user (login, name, org, role, data_class, created_at) "
                "VALUES (%s, %s, '-', %s, %s, now() - interval '1 day') RETURNING user_id",
                [f"n-{login}", login, role, "restricted" if login == "inside" else "public"],
            ).fetchone()[0]
            for login, role in WHO.items()
        }
        for slug, cls in (("n-open", "public"), ("n-closed", "restricted")):
            conn.execute(
                "INSERT INTO dashboard (slug, title_en, title_sl, access_class, spec) VALUES (%s, %s, %s, %s, %s)",
                [slug, slug, slug, cls, json.dumps({"widgets": {}, "layout": [], "filters": {}})],
            )
        conn.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES (%s, 'Closed', 'energy', 'restricted')",
            [CLOSED],
        )
        conn.commit()

    def resolve(conn, session_cookie=None, bearer=None, ip=None):
        if not bearer:
            return Access()
        login, _, via = bearer.partition("+")
        return accounts.for_user(conn, ids[login], via=via or "session")

    monkeypatch.setattr(deps, "resolve", resolve)
    # the command runs as the owner of the tables, as on the machine
    sep = "&" if "?" in twin.url else "?"
    monkeypatch.setenv("SOCA_FM_DATABASE_OWNER_URL", f"{twin.url}{sep}options=-csearch_path%3D{twin.name},public")
    config.reload()
    clients = {n: TestClient(app, headers={"Authorization": f"Bearer {n}", **CSRF}) for n in (*WHO, "viewer+token")}
    yield twin, {**clients, "nobody": TestClient(app, headers=CSRF)}, ids
    monkeypatch.undo()
    config.reload()


def add(title, link="/dashboards/n-open", *more):
    return main(["add", "--sl-title", title, "--sl", "Besedilo.", "--en-title", f"{title} en", "--en", "Text.",
                 "--link", link, "--yes", *(() if "--kind" in more else ("--kind", "feature")), *more])  # fmt: skip


def told(client):
    answer = client.get(V1 + "/news?lang=sl")
    assert answer.status_code == 200, answer.text
    models.News.model_validate(answer.json())
    assert client.get(V1 + "/auth/me").json()["news_unread"] == answer.json()["unread"]  # the number at the icon
    return answer.json()["unread"], [i["title"] for i in answer.json()["items"]]


def test_what_one_may_not_open_is_neither_listed_nor_counted(world):
    _, people, _ = world
    assert add("Odprta") == 0
    assert add("Zaprta", "/dashboards/n-closed") == 0
    assert add("Stroji", "/ops/machines") == 0
    assert told(people["viewer"]) == (1, ["Odprta"])
    assert "Zaprta" not in people["viewer"].get(V1 + "/news").text
    assert told(people["inside"]) == (2, ["Zaprta", "Odprta"])
    assert told(people["operator"]) == (2, ["Stroji", "Odprta"])
    assert told(people["admin"]) == (3, ["Stroji", "Zaprta", "Odprta"])


def test_a_message_goes_when_its_dashboard_closes_and_follows_the_grants_of_its_source(world):
    twin, people, ids = world  # noqa: F811
    with twin.connect() as conn:
        name, source = CLOSED, number_of(conn, CLOSED)
    assert add("Vir", "/map", "--source", name) == 0
    assert add("Plosca") == 0
    assert told(people["inside"]) == (1, ["Plosca"])  # the class alone does not open a source
    with twin.connect() as conn:
        conn.execute(
            "INSERT INTO source_grant (user_id, source_id, access_class) VALUES (%s, %s, 'restricted')",
            [ids["inside"], source],
        )
        conn.execute("UPDATE dashboard SET access_class = 'internal' WHERE slug = 'n-open'")
        conn.commit()
    assert told(people["inside"]) == (1, ["Vir"])
    assert told(people["viewer"]) == (0, [])


def test_read_up_to_a_message_never_goes_back_nor_beyond_the_newest(world):
    twin, people, _ = world  # noqa: F811
    viewer = people["viewer"]
    assert viewer.post(V1 + "/news/seen", json={"news_id": 5}).status_code == 200  # there are none yet
    for title in ("Ena", "Dve", "Tri"):
        add(title)
    first, last = (viewer.get(V1 + "/news").json()["items"][i]["news_id"] for i in (-1, 0))
    assert told(viewer)[0] == 3
    for upto, left in ((first, 2), (last, 0), (first, 0)):
        assert viewer.post(V1 + "/news/seen", json={"news_id": upto}).status_code == 200
        assert told(viewer)[0] == left
    assert viewer.post(V1 + "/news/seen", json={"news_id": 2_000_000_000}).status_code == 200
    add("Stiri")
    assert told(viewer)[0] == 1  # the far number counted as the newest of then
    assert told(people["admin"])[0] == 4  # each account for itself


def test_what_is_sent_quietly_or_before_the_account_is_not_counted(world):
    twin, people, ids = world  # noqa: F811
    assert add("Staro", "/map", "--quiet", "--at", "2026-01-22 18:40") == 0
    assert add("Novo") == 0
    assert told(people["viewer"]) == (1, ["Novo", "Staro"])
    with twin.connect() as conn:
        conn.execute("UPDATE app_user SET created_at = now() + interval '1 minute' WHERE user_id = %s", [ids["viewer"]])
        conn.commit()
    assert told(people["viewer"]) == (0, ["Novo", "Staro"])


def test_only_a_person_who_is_logged_in_is_told(world):
    _, people, _ = world
    assert people["nobody"].get(V1 + "/news").status_code == 401
    add("Novo")
    for who in ("nobody", "viewer+token"):
        assert people[who].get(V1 + "/auth/me").json()["news_unread"] == 0
    assert people["viewer+token"].get(V1 + "/news").status_code == 403
    assert people["viewer+token"].post(V1 + "/news/seen", json={"news_id": 1}).status_code == 403
    assert people["nobody"].post(V1 + "/news/seen", json={"news_id": 1}).status_code == 401
    bare = TestClient(people["viewer"].app, headers={"Authorization": "Bearer viewer"})
    assert bare.post(V1 + "/news/seen", json={"news_id": 1}).status_code == 403  # not from our own page
    assert people["viewer"].post(V1 + "/news", json={}).status_code == 405  # nothing is sent from outside


def test_without_yes_nothing_is_sent_and_withdrawn_is_gone(world, capsys):
    _, people, _ = world
    words = ["add", "--sl-title", "A", "--sl", "B.", "--en-title", "C", "--en", "D.", "--link", "/dashboards/n-closed",
             "--kind", "dashboard"]  # fmt: skip
    assert main(words) == 0
    out = capsys.readouterr().out
    assert "seen by 2 accounts" in out and "Nothing was sent yet" in out
    assert told(people["admin"]) == (0, [])
    assert add("Napaka") == 0
    number = people["admin"].get(V1 + "/news").json()["items"][0]["news_id"]
    assert main(["withdraw", str(number)]) == 0 and main(["withdraw", str(number)]) == 1
    assert told(people["admin"]) == (0, [])
    capsys.readouterr()
    assert main(["list"]) == 0 and "withdrawn" in capsys.readouterr().out


@pytest.mark.parametrize(
    "link", ["https://example.org/", "//example.org", "map", "/nowhere", "/dashboards/none", "/map x", "/\\example.org"]
)
def test_a_link_leads_to_a_page_of_the_site(world, capsys, link):
    assert add("Naslov", link) == 1
    assert "Nothing was sent" in capsys.readouterr().err


def test_a_file_is_sent_whole_or_not_at_all(world, tmp_path, capsys):
    _, people, _ = world
    one = {"sl": {"title": "Čas", "text": "Žged."}, "en": {"title": "Time", "text": "Yes."}, "link": "/map", "kind": "fix",
           "quiet": True, "at": "2026-01-22 18:40"}  # fmt: skip
    file = tmp_path / "news.json"
    for wrong in ({"en": {"title": "x"}}, {"link": "/nowhere"}, {"colour": "red"}, {"kind": "alarm"}, {"kind": "source"}, {"quiet": False},
                  {"sl": {"title": "x" * 91, "text": "y"}}, {"at": "2999-01-01"}):  # fmt: skip
        file.write_text(json.dumps([one, {**one, "sl": {"title": "Dva", "text": "b"}, **wrong}]), encoding="utf-8")
        assert main(["add", "--file", str(file), "--yes"]) == 1, wrong
    assert told(people["viewer"]) == (0, [])
    file.write_text(json.dumps([one]), encoding="utf-8")
    assert main(["add", "--file", str(file), "--yes"]) == 0
    assert told(people["viewer"]) == (0, ["Čas"])
    assert main(["add", "--file", str(file), "--yes"]) == 1  # the same one twice
    assert "sent already" in capsys.readouterr().err


def test_a_dashboard_with_closed_series_needs_its_source_named(world, monkeypatch, capsys):
    from soca_fm.api import uses

    twin, _, _ = world  # noqa: F811
    with twin.connect() as conn:
        name, number = CLOSED, number_of(conn, CLOSED)
    monkeypatch.setattr(uses, "sources_of", lambda *_: {number})
    assert add("Zaprta", "/dashboards/n-closed") == 1
    assert name in capsys.readouterr().err
    assert add("Zaprta", "/dashboards/n-closed", "--source", name) == 0


def test_news_of_a_source_reach_only_those_who_may_see_it(world, capsys):
    twin, people, ids = world  # noqa: F811
    page = f"/catalogue/sources/{CLOSED}"
    assert add("Nikamor", "/map", "--kind", "source") == 1
    assert add("Neznan", "/catalogue/sources/none", "--kind", "source") == 1
    assert add("Drug", page, "--kind", "source", "--source", "arso_hydro") == 1
    assert add("Nov vir", page, "--kind", "source") == 0  # the source is not named, and still closed
    assert add("Popravek vira", page + "?x=1", "--kind", "fix") == 0
    for who in ("viewer", "inside", "operator"):
        assert told(people[who]) == (0, []), who
        assert "vir" not in people[who].get(V1 + "/news").text
    assert told(people["admin"]) == (2, ["Popravek vira", "Nov vir"])
    assert [i["kind"] for i in people["admin"].get(V1 + "/news").json()["items"]] == ["fix", "source"]
    with twin.connect() as conn:
        source = number_of(conn, CLOSED)
        conn.execute(
            "INSERT INTO source_grant (user_id, source_id, access_class) VALUES (%s, %s, 'restricted')",
            [ids["inside"], source],
        )
        conn.commit()
    assert told(people["inside"])[0] == 2 and told(people["viewer"])[0] == 0


def test_news_of_a_source_go_when_the_source_is_closed_later(world):
    twin, people, _ = world  # noqa: F811
    with twin.connect() as conn:
        conn.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES ('n_open', 'O', 'energy', 'public')"
        )
        conn.commit()
    assert add("Odprt vir", "/catalogue/sources/n_open", "--kind", "source") == 0
    assert told(people["viewer"]) == (1, ["Odprt vir"])
    with twin.connect() as conn:
        conn.execute("UPDATE source SET access_class = 'restricted' WHERE name = 'n_open'")
        conn.commit()
    assert told(people["viewer"]) == (0, []) and told(people["admin"])[0] == 1


def test_a_message_without_a_kind_is_refused(world, capsys):
    words = ["add", "--sl-title", "A", "--sl", "B.", "--en-title", "C", "--en", "D.", "--link", "/map", "--yes"]
    assert main(words) == 1
    assert "kind is one of dashboard, source, fix, feature" in capsys.readouterr().err


def test_the_pages_and_their_roles_are_those_of_the_site():
    text = (Path(__file__).parents[1] / "web/src/pages.tsx").read_text(encoding="utf-8")
    found = {}
    for entry in re.split(r"(?=\bpath: ')", text)[1:]:
        path = re.match(r"path: '([^']*)'", entry)[1].split("/")[0]
        least = re.search(r"least: '(\w+)'", entry)
        found.setdefault(path, least[1] if least else "viewer")
    assert news.PAGES.items() <= found.items()
    # a portal is for the members of one organisation: no piece of news leads there
    assert set(found) - set(news.PAGES) <= {"now", "login", "*", "invite", "accept", "second-factor", "live", "org"}
