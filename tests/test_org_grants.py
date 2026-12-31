"""D-236: what a portal opens to its members holds in its area and nowhere else. Places and people are invented."""

import datetime as dt
import re
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

import test_access_rules as rules  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from test_access_rules import hidden  # noqa: E402, F401  (fixtures)
from test_api import V1, app, twin  # noqa: E402, F401  (fixtures)

import soca_fm  # noqa: E402
from soca_fm import admins_only, auth  # noqa: E402
from soca_fm.api import deps  # noqa: E402
from soca_fm.auth import orgs  # noqa: E402
from soca_fm.store import read  # noqa: E402

SYSTEM = auth.Access.system()
NOW = dt.datetime.now(dt.UTC)
OWN, NEXT, FAR = "Example Town", "Example Next Door", "Example Far Away"
# (name, geometry, inside)
PLACES = {
    "in": ("ST_MakePoint(16.02, 46.52)", True),
    "next": ("ST_MakePoint(16.12, 46.52)", True),
    "out": ("ST_MakePoint(16.25, 46.52)", False),
    "crossing": ("ST_MakeLine(ST_MakePoint(16.15, 46.55), ST_MakePoint(16.25, 46.55))", True),
    "touching": ("ST_MakeLine(ST_MakePoint(16.2, 46.55), ST_MakePoint(16.25, 46.55))", False),
    "region": ("ST_MakeEnvelope(15.5, 46.0, 17.0, 47.0)", False),
    "nowhere": ("NULL::geometry", False),
}


@pytest.fixture
def area(hidden, app, monkeypatch):  # noqa: F811
    """A portal over two of three municipalities in a row, that opens closed_a. At each of ``PLACES`` a closed place with
    a series and an event of closed_a, and one of closed_b."""
    app.state.anonymous_per_minute = app.state.authenticated_per_minute = 1_000_000
    monkeypatch.setattr(auth, "login_limiter", auth.Limiter(limit=1_000_000))
    ids = {}
    with rules.twin_connection(app, hidden) as conn:
        one = lambda q, *a: conn.execute(q, a).fetchone()[0]  # noqa: E731
        for i, name in enumerate((OWN, NEXT, FAR)):
            ids[name] = one(
                "INSERT INTO entity (type, name, geom) VALUES ('municipality', %s, ST_MakeEnvelope(%s, 46.5, %s, 46.6, 4326)) RETURNING entity_id",
                name, 16.0 + i / 10, 16.1 + i / 10,
            )  # fmt: skip
        conn.execute("INSERT INTO event_type (code, name_en) VALUES ('test_kind', 'Test')")
        for source in ("closed_a", "closed_b"):
            ids[source] = one(
                "INSERT INTO source (name, title, domain, publisher, access_class) VALUES (%s, %s, 'weather', 'x', 'restricted') RETURNING source_id",
                source, source,
            )  # fmt: skip
        conn.execute(
            "INSERT INTO rule (code, class, kind, level, selector, params) VALUES ('test_high', 'hazard', 'threshold', 'warning', '{}', '{}')"
        )
        for place, (geom, _) in PLACES.items():
            for letter in "ab":
                word = f"{letter.upper()}-{place}-word"
                e = ids["entity", letter, place] = one(
                    f"INSERT INTO entity (type, name, geom, access_class) VALUES ('station', %s, ST_SetSRID({geom}, 4326), 'restricted') RETURNING entity_id",
                    word,
                )
                s = ids["series", letter, place] = one(
                    "INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, period, kind, access_class, first_ts, last_ts, n_obs) "
                    "VALUES (%s, %s, %s, 1, 't', 'Cel', '1 h', 'measured', 'restricted', %s, %s, 1) RETURNING series_id",
                    f"{word}:t", ids[f"closed_{letter}"], e, NOW, NOW,
                )  # fmt: skip
                conn.execute("INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, 1.5)", [s, NOW])
                conn.execute("INSERT INTO series_latest (series_id, ts, value) VALUES (%s, %s, 1.5)", [s, NOW])
                ids["event", letter, place] = one(
                    "INSERT INTO event (type, source_id, ext_id, t_start, geom, entity_id, access_class, attrs) "
                    f"VALUES ('test_kind', %s, %s, %s, ST_SetSRID({geom}, 4326), NULL, 'restricted', '{{}}') RETURNING event_id",
                    ids[f"closed_{letter}"], word, NOW - dt.timedelta(hours=2),
                )  # fmt: skip
                conn.execute(
                    "INSERT INTO alert (rule_id, class, level, series_id, entity_id, subject, opened_at, title) "
                    "SELECT rule_id, 'hazard', 'warning', %s, %s, %s, now(), %s FROM rule WHERE code = 'test_high'",
                    [s, e, word, f"{word} alert"],
                )
        people = {n: auth.users.create(conn, SYSTEM, n, n, "IJS") for n in ("member", "other", "plain", "granted")}
        auth.users.grant(conn, SYSTEM, "closed_a", user_id=people["granted"])
        orgs.put(conn, SYSTEM, definition())
        orgs.put(
            conn,
            SYSTEM,
            definition(slug="far", group="Far people", municipality=FAR, neighbours=[], grants=["closed_b"]),
        )
        for who, group in (("member", "Example people"), ("other", "Far people")):
            auth.groups.add(conn, SYSTEM, one("SELECT group_id FROM user_group WHERE name = %s", group), people[who])
    monkeypatch.setattr(
        deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: auth.for_user(conn, people[bearer]) if bearer else None
    )  # fmt: skip
    who = {n: TestClient(app, headers={"Authorization": f"Bearer {n}"}, follow_redirects=False) for n in people}
    return lambda: rules.twin_connection(app, hidden), who, ids, people


def definition(**more):
    return {"slug": "example", "title_en": "Example", "title_sl": "Primer", "group": "Example people", "municipality": OWN,
            "neighbours": [NEXT], "grants": ["closed_a"], **more}  # fmt: skip


INSIDE = {p for p, (_, there) in PLACES.items() if there}


# ------------------------------------------------------------------ one row at a time
def test_a_row_is_seen_inside_and_is_a_404_outside(area):
    connect, who, ids, people = area
    span = {"start": (NOW - dt.timedelta(days=1)).isoformat(), "end": (NOW + dt.timedelta(days=1)).isoformat()}
    for place in PLACES:
        for letter in "ab":
            sees = {"member": letter == "a" and place in INSIDE, "plain": False}
            sees["other"] = letter == "b" and place in ("out", "crossing", "touching")
            for name, there in sees.items():
                want, what = 200 if there else 404, (name, letter, place)
                get = who[name].get
                series, entity, event = (ids[k, letter, place] for k in ("series", "entity", "event"))
                assert get(f"{V1}/series/{series}").status_code == want, what
                assert get(f"{V1}/entities/{entity}").status_code == want, what
                assert get(f"{V1}/events/{event}").status_code == want, what
                r = get(f"{V1}/series/{series}/data", params=span)
                assert r.status_code == want and ("1.5" in r.text) == there, what
                with connect() as conn:
                    frame = read.read_series([series], access=auth.for_user(conn, people[name]), conn=conn)
                assert len(frame) == int(there), what


def test_lists_and_counts_hold_only_what_lies_inside(area):
    _, who, ids, _ = area

    def words(text):
        return set(re.findall(r"[AB]-\w+-word", text))

    inside = {f"A-{p}-word" for p in INSIDE}
    asked = {
        "/entities": {"limit": 1000}, "/series": {"limit": 1000}, "/events": {"type": "test_kind"}, "/map/sites": {},
        "/latest": {"quantity": "air_temperature"}, "/alerts": {"rule": "test_high"}, "/org/example/sensors": {"area": "around"},
    }  # fmt: skip
    for path, params in asked.items():
        r = who["member"].get(V1 + path, params=params)
        assert r.status_code == 200 and words(r.text) == inside, path
        assert words(who["plain"].get(V1 + path, params=params).text) == set(), path  # nor from the shared cache
        assert not words(who["other"].get(V1 + path, params=params).text) & {f"A-{p}-word" for p in PLACES}, path
    n = {w: {s["name"]: s["n_series"] for s in who[w].get(V1 + "/sources").json()["items"]} for w in who}
    assert n["member"]["closed_a"] == len(INSIDE) and n["granted"]["closed_a"] == len(PLACES)
    assert "closed_b" not in n["member"] and "closed_a" not in n["plain"] and "closed_a" not in n["other"]
    summary = (
        who["member"].get(V1 + "/events/summary", params={"start": (NOW - dt.timedelta(days=1)).isoformat()}).json()
    )
    assert sum(h["n"] for h in summary["by_hour"] if h["type"] == "test_kind") == len(INSIDE)


def test_no_get_endpoint_tells_a_member_of_anything_outside(area, app, hidden):  # noqa: F811
    _, who, ids, _ = area
    outside = [f"A-{p}-word" for p in PLACES if p not in INSIDE] + [f"B-{p}-word" for p in PLACES] + ["closed_b"]
    values = {**hidden[0]}
    for kind in ("series", "entity", "event"):
        values[f"hidden_{kind}"] = [ids[kind, "a", "out"], ids[kind, "b", "in"]]
    values["hidden_key"] = ["A-out-word:t"]
    text = ""
    for url, params, _named, r, said in rules._walk(app, who["member"], values):
        leaked = [w for w in [*outside, *hidden[1]] if w in said]
        assert r.status_code < 500 and not leaked, f"{url} {params} shows {leaked}"
        text += said
    assert all(f"A-{p}-word" in text for p in INSIDE)


# ------------------------------------------------------------------ what a portal does not open
def test_downloads_internal_rows_and_the_water_supply_stay_closed(area):
    connect, who, ids, people = area
    inside = ids["series", "a", "in"]
    assert who["granted"].get(V1 + "/download", params={"series": inside}).status_code == 200
    r = who["member"].get(V1 + "/download", params={"series": inside})
    assert r.status_code == 404 or b"A-in-word" not in r.content
    with connect() as conn:
        conn.execute("UPDATE series SET access_class = 'internal' WHERE series_id = %s", [inside])
        conn.execute("UPDATE event SET access_class = 'internal' WHERE event_id = %s", [ids["event", "a", "in"]])
        conn.execute("INSERT INTO entity_type SELECT (jsonb_populate_record(t, '{\"code\": \"water_source\"}')).* FROM entity_type t "
                     "WHERE code = 'station' ON CONFLICT DO NOTHING")  # fmt: skip
        conn.execute("UPDATE entity SET type = 'water_source' WHERE entity_id = %s", [ids["entity", "a", "next"]])
    for kind, path in (("series", "in"), ("event", "in"), ("entity", "next"), ("series", "next")):
        route = {"entity": "entities", "event": "events"}.get(kind, kind)
        assert who["member"].get(f"{V1}/{route}/{ids[kind, 'a', path]}").status_code == 404, (kind, path)


def test_a_closed_place_that_another_closed_source_knows_stays_closed(area):
    connect, who, ids, _ = area
    entity, series = ids["entity", "a", "in"], ids["series", "a", "in"]
    with connect() as conn:
        conn.execute("UPDATE series SET entity_id = %s WHERE series_id = %s", [entity, ids["series", "b", "in"]])
    assert who["member"].get(f"{V1}/entities/{entity}").status_code == 404
    assert who["member"].get(f"{V1}/series/{series}").status_code == 200  # the granted source's own series
    assert who["member"].get(f"{V1}/series/{ids['series', 'b', 'in']}").status_code == 404
    other = ids["entity", "a", "next"]
    with connect() as conn:
        conn.execute(
            """UPDATE entity SET attrs = '{"register": {"source": "closed_b"}}' WHERE entity_id = %s""", [other]
        )
    assert who["member"].get(f"{V1}/entities/{other}").status_code == 404


def test_what_may_not_be_granted(area):
    connect, *_ = area
    for wrong, exc in ((["none"], LookupError), (["celje_cuts"], ValueError), (["closed_a", "closed_a"], ValueError)):
        with connect() as conn, pytest.raises(exc):
            orgs.put(conn, SYSTEM, definition(grants=wrong))
    with connect() as conn:
        conn.execute("UPDATE source SET access_class = 'internal' WHERE name = 'closed_a'")
    with connect() as conn, pytest.raises(ValueError, match="internal"):
        orgs.put(conn, SYSTEM, definition())


@pytest.mark.parametrize("how", ["admins only", "internal"])
def test_a_source_that_is_closed_later_closes_for_members_at_once(area, monkeypatch, how):
    connect, who, ids, people = area
    asked = [
        f"{V1}/series/{ids['series', 'a', 'in']}",
        f"{V1}/entities/{ids['entity', 'a', 'in']}",
        f"{V1}/events/{ids['event', 'a', 'in']}",
    ]
    assert [who["member"].get(u).status_code for u in asked] == [200] * 3  # and kept in the shared cache
    if how == "internal":
        with connect() as conn:
            conn.execute("UPDATE source SET access_class = 'internal' WHERE name = 'closed_a'")
    else:
        monkeypatch.setattr(admins_only, "NAMES", type(admins_only.NAMES)([*admins_only.NAMES, "closed_a"]))
    assert [who["member"].get(u).status_code for u in asked] == [404] * 3
    with connect() as conn:
        assert auth.for_user(conn, people["member"]).areas == ()


# ------------------------------------------------------------------ kept fresh
def test_the_lists_follow_places_events_and_portals(area, app):  # noqa: F811
    connect, who, ids, people = area
    entity, series, event = (ids[k, "a", "out"] for k in ("entity", "series", "event"))

    def seen():
        app.state.cache.clear()  # a place that moves is gone when its kept answer has run out, as for everybody
        return [
            who["member"].get(f"{V1}/{p}/{i}").status_code == 200 for p, i in (("series", series), ("events", event))
        ]

    def do(query, *args):
        with connect() as conn:
            conn.execute(query, args)

    assert seen() == [False, False]
    into, away = "ST_SetSRID(ST_MakePoint(16.05, 46.55), 4326)", "ST_SetSRID(ST_MakePoint(16.27, 46.55), 4326)"
    do(f"UPDATE entity SET geom = {into} WHERE entity_id = %s", entity)
    do(f"UPDATE event SET geom = {into} WHERE event_id = %s", event)
    assert seen() == [True, True]
    do("UPDATE event SET geom = NULL, entity_id = %s WHERE event_id = %s", entity, event)  # by the place it names
    assert seen() == [True, True]
    do(f"UPDATE entity SET geom = {away} WHERE entity_id = %s", entity)
    assert seen() == [False, False]
    with connect() as conn:  # another neighbour
        orgs.put(conn, SYSTEM, definition(neighbours=[NEXT, FAR]))
    assert seen() == [True, True]
    do(
        "UPDATE entity SET geom = ST_MakeEnvelope(16.2, 46.5, 16.26, 46.6, 4326) WHERE entity_id = %s", ids[FAR]
    )  # its border
    assert seen() == [False, False]
    with connect() as conn:
        before = auth.for_user(conn, people["member"])
        orgs.put(conn, SYSTEM, definition(grants=[]))
        after = auth.for_user(conn, people["member"])
        log = conn.execute("SELECT detail FROM audit_log WHERE action = 'org.set' ORDER BY at DESC LIMIT 1").fetchone()[
            0
        ]
    assert before.areas and not after.areas and before.cache_key != after.cache_key
    assert log["grants"] == [] and len(log["municipalities"]) == 2
    assert who["member"].get(f"{V1}/series/{ids['series', 'a', 'in']}").status_code == 404
    with connect() as conn:
        orgs.put(conn, SYSTEM, definition())
        orgs.remove(conn, SYSTEM, "example")
        assert (
            conn.execute("SELECT count(*) FROM org_place JOIN org USING (org_id) WHERE slug = 'example'").fetchone()[0]
            == 0
        )
    assert who["member"].get(f"{V1}/series/{ids['series', 'a', 'in']}").status_code == 404


def test_a_member_of_two_portals_gets_each_source_in_its_own_area(area):
    connect, who, ids, people = area
    with connect() as conn:
        far = conn.execute("SELECT group_id FROM user_group WHERE name = 'Far people'").fetchone()[0]
        auth.groups.add(conn, SYSTEM, far, people["member"])
    got = {
        (x, p): who["member"].get(f"{V1}/series/{ids['series', x, p]}").status_code == 200
        for x in "ab"
        for p in ("in", "out")
    }
    assert got == {("a", "in"): True, ("a", "out"): False, ("b", "in"): False, ("b", "out"): True}


# ------------------------------------------------------------------ the rule itself
def test_a_query_that_does_not_name_the_place_opens_nothing():
    area = auth.access.Area(7, frozenset({3}), "x")
    member = auth.Access(user_id=1, role="viewer", via="session", areas=(area,))
    plain = auth.Access(user_id=1, role="viewer", via="session")
    assert member.clause("s.access_class", "s.source_id") == plain.clause("s.access_class", "s.source_id")
    assert member.clause("e.access_class") == plain.clause("e.access_class")
    assert "org_id = 7" in member.clause("s.access_class", "s.source_id", "s.entity_id")
    assert member.without_areas() == plain and member.cache_key != plain.cache_key == "public"
    with pytest.raises(ValueError):
        member.clause("s.access_class", "s.source_id", "s.entity_id) OR (TRUE")


def test_every_query_for_series_and_events_names_the_place():
    """Not a leak if one is forgotten, but a hole in what a member sees."""
    found = []
    for path in sorted((Path(soca_fm.__file__).parent / "store").rglob("*.py")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for args in re.findall(r"\.clause\(([^)]*)\)", line):
                if re.search(r"\b(s|r|e|ev)\.source_id", args) and "entity_id" not in args and "event=" not in args:
                    found.append(f"{path.name}:{n}")
    assert [f for f in found if not f.startswith("news.py")] == []  # there ``s`` is the source


def test_the_definition_shows_in_the_list(area, capsys):
    from soca_fm.auth import cli

    assert cli.main(["org", "list"]) == 0
    assert "closed_a" in capsys.readouterr().out


def test_a_source_opened_for_the_area_is_in_the_list_of_the_portal(area):
    """Also one that has only events there; the one that is not opened is not named."""
    connection, who, ids, _ = area
    with connection() as conn:
        conn.execute("DELETE FROM series_latest WHERE series_id = ANY(%s)", [[ids["series", "a", p] for p in PLACES]])
    r = who["member"].get(f"{V1}/org/example/sources")
    (one,) = [s for s in r.json()["items"] if s["name"] == "closed_a"]
    assert one["restricted"] and one["n_events"] == len(INSIDE) and one["n_places"] == one["n_places_around"] == 0
    assert "closed_b" not in r.text


def test_a_station_without_a_position_belongs_to_the_municipality_it_names(area, app):  # noqa: F811
    """D-239: it is among the sensors and gauges of that portal, with the marks of its owner, and of no other."""
    from soca_fm.registry import entities, quantities

    connect, who, ids, _ = area
    gauge, sid = ids["entity", "a", "nowhere"], ids["series", "a", "nowhere"]

    def seen(name="member", slug="example", town=OWN):
        app.state.cache.clear()
        get = who[name].get
        sensors = get(f"{V1}/org/{slug}/sensors")
        there = {s["entity_id"]: s for s in sensors.json()["stations"]} if sensors.status_code == 200 else {}
        gauges = get(f"{V1}/rivers/travel-times", params={"municipality": ids[town]}).json()["gauges"]
        return there.get(gauge), {g["entity_id"]: g for g in gauges}.get(gauge), get(f"{V1}/series/{sid}").status_code

    with connect() as conn:
        entities.sync_types(conn)
        quantities.sync(conn)
        conn.execute("UPDATE source SET name = 'hrastnica' WHERE name = 'closed_a'")
        conn.execute(
            "UPDATE series SET period = '386 min', quantity_id = (SELECT quantity_id FROM quantity WHERE code = 'water_level'), "
            """meta = '{"raw": {"marked_levels": [{"name": "raised", "value": 40}]}}' WHERE series_id = %s""", [sid]
        )  # fmt: skip
        conn.execute(
            "UPDATE entity SET type = 'monitoring_station', attrs = attrs || jsonb_build_object('water_body', 'Brook', 'municipality', %s::text) WHERE entity_id = %s",
            [OWN, gauge],
        )
    assert seen() == (None, None, 404)  # named, not yet joined
    with connect() as conn:
        assert (entities.belong(conn), entities.belong(conn)) == (1, 0)
    station, there, status = seen()
    assert (station["lon"], station["lat"], station["municipality_id"], status) == (None, None, ids[OWN], 200)
    assert who["member"].get(f"{V1}/series/{sid}").json()["on_map"] is False  # no map can show it
    assert (station["river"], station["series"][0]["live"]) == ("Brook", False)
    assert station["series"][0]["marks"] == there["newest"][0]["marks"] == [{"name": "raised", "value": 40.0}]
    assert "source_id" not in there["newest"][0]
    assert seen("plain") == seen("other", "far", FAR) == (None, None, 404)
    credits = who["member"].get(f"{V1}/rivers/travel-times", params={"municipality": ids[OWN]}).json()["attribution"]
    assert "hrastnica" in {c["source"] for c in credits}

    with connect() as conn:  # the portal is written anew, or a border changes: it stays
        orgs.put(conn, SYSTEM, definition(neighbours=[], grants=["hrastnica"]))
        conn.execute("UPDATE entity SET geom = ST_MakeEnvelope(16.0, 46.5, 16.09, 46.6, 4326) WHERE entity_id = %s", [ids[OWN]])
    assert seen()[2] == 200
    with connect() as conn:  # it moves to another municipality
        conn.execute("UPDATE entity SET parent_id = %s WHERE entity_id = %s", [ids[FAR], gauge])
    assert seen() == (None, None, 404)
    with connect() as conn:  # and when its position is known, that decides
        conn.execute("UPDATE entity SET geom = ST_SetSRID(ST_MakePoint(16.02, 46.52), 4326) WHERE entity_id = %s", [gauge])
    assert seen()[2] == 200 and seen()[0]["lon"] == 16.02
    assert who["member"].get(f"{V1}/series/{sid}").json()["on_map"] is True
