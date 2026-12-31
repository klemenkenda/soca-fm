"""The portal of an organisation (D-233): who may open it, what is in it, and whether its sensors work.
The municipality and everybody in it are invented."""

import datetime as dt
import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from fastapi.testclient import TestClient  # noqa: E402
from test_api import V1, app, twin  # noqa: E402, F401  (fixtures)

from soca_fm import auth  # noqa: E402
from soca_fm.api import deps, models, sensors  # noqa: E402
from soca_fm.auth import cli, orgs  # noqa: E402
from soca_fm.store.queries import orgs as queries  # noqa: E402

SYSTEM = auth.Access.system()
OWN, NEXT = "Velika Občina", "Example Next Door"
SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 9 9">'
    b'<defs><path id="a" d="M0 0h9v9z"/></defs><use xlink:href="#a" fill="url(#g)"/></svg>'
)
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
EXAMPLE = {
    "slug": "example", "title_en": "Example", "title_sl": "Primer", "group": "Example people",
    "municipality": OWN, "neighbours": [NEXT], "modules": ["situation", "sensors"],
    "dashboards": ["closed", "open"], "boards": ["traffic", "air-noise"],
    "emblem": {"file": "example.svg", "alt_en": "A white triangle", "alt_sl": "Bel trikotnik"},
}  # fmt: skip


@pytest.fixture
def portal(twin, app, monkeypatch, tmp_path):  # noqa: F811
    """The twin with a second municipality, two dashboards and the portal; clients by who asks."""
    app.state.anonymous_per_minute = app.state.authenticated_per_minute = 100_000
    with twin.connect() as conn:
        conn.execute(
            "INSERT INTO entity (type, name, geom) VALUES ('municipality', %s, ST_MakeEnvelope(14.05, 45.95, 14.25, 46.12, 4326))",
            [NEXT],
        )
        for slug, cls in (("open", "public"), ("closed", "internal")):
            conn.execute(
                "INSERT INTO dashboard (slug, title_en, title_sl, access_class, spec) VALUES (%s, 'x', 'x', %s, %s)",
                [slug, cls, json.dumps({"layout": [], "filters": {}, "widgets": {}})],
            )
        people = {
            "member": auth.users.create(conn, SYSTEM, "member", "M", "Elsewhere"),
            "outsider": auth.users.create(conn, SYSTEM, "outsider", "O", "Elsewhere", role="operator", data_class="internal"),
            "admin": auth.users.create(conn, SYSTEM, "admin", "A", "Here", role="admin"),
            "duty": auth.users.create(conn, SYSTEM, "duty", "D", "Elsewhere", role="operator"),
        }  # fmt: skip
        (tmp_path / "example.svg").write_bytes(SVG)
        (tmp_path / "example.json").write_text(json.dumps(EXAMPLE), encoding="utf-8")
        assert orgs.put_file(conn, SYSTEM, tmp_path / "example.json") == "example"
        group = conn.execute("SELECT group_id FROM user_group WHERE name = 'Example people'").fetchone()[0]
        for who in ("member", "duty"):
            auth.groups.add(conn, SYSTEM, group, people[who])

    def resolve(conn, session_cookie=None, bearer=None, ip=None):
        name, _, narrow = bearer.partition(":")
        scopes = frozenset({"read"}) if narrow else None
        return auth.for_user(conn, people[name], via="token" if narrow else "session", scopes=scopes)

    monkeypatch.setattr(deps, "resolve", resolve)
    who = {n: TestClient(app, headers={"Authorization": f"Bearer {n}"}) for n in (*people, "member:read")}
    return twin, {**who, "nobody": TestClient(app)}, group


def ids(twin, query, *args):  # noqa: F811
    with twin.connect() as conn:
        return [r[0] for r in conn.execute(query, args).fetchall()]


def town(twin, name):  # noqa: F811
    return ids(twin, "SELECT entity_id FROM entity WHERE type = 'municipality' AND name = %s", name)[0]


# ------------------------------------------------------------------ who may open it
def test_only_members_and_admins_open_it_and_to_others_it_does_not_exist(portal):
    twin, who, group = portal  # noqa: F811
    for tail in ("", "/sensors", "/sources", "/emblem"):
        for name in ("member", "admin", "duty"):
            r = who[name].get(f"{V1}/org/example{tail}")
            assert r.status_code == 200 and "no-store" in r.headers["cache-control"], (name, tail)
        for name in ("nobody", "outsider", "member:read"):  # an operator of ours is no member; a token for public data
            r, none = (who[name].get(f"{V1}/org/{slug}{tail}") for slug in ("example", "no-such"))
            assert r.status_code == none.status_code == 404
            assert r.json() | {"instance": ""} == none.json() | {"instance": ""}
    names = {n: [o["slug"] for o in who[n].get(V1 + "/auth/me").json()["orgs"]] for n in who}
    assert {n for n, slugs in names.items() if slugs == ["example"]} == {"member", "admin", "duty"}
    assert all(names[n] == [] for n in ("nobody", "outsider", "member:read"))
    assert "example" not in who["outsider"].get(V1 + "/auth/me").text

    with twin.connect() as conn:  # who leaves the group is out at once; without a group only admins are left
        member = conn.execute("SELECT user_id FROM app_user WHERE login = 'member'").fetchone()[0]
        auth.groups.remove(conn, SYSTEM, group, member)
    assert who["member"].get(V1 + "/org/example").status_code == 404
    with twin.connect() as conn:
        auth.groups.delete(conn, SYSTEM, group)
    assert who["duty"].get(V1 + "/org/example").status_code == 404
    assert who["admin"].get(V1 + "/org/example").status_code == 200


def test_the_definition(portal):
    twin, who, _ = portal  # noqa: F811
    en = models.Org.model_validate(who["admin"].get(V1 + "/org/example").json())
    assert (en.title, en.municipality.name, [n.name for n in en.neighbours]) == ("Example", OWN, [NEXT])
    assert en.municipality.entity_id == town(twin, OWN) and en.modules == ["situation", "sensors"]
    assert en.bbox == (14.25, 46.10, 14.65, 46.35) and en.bbox_around == (14.05, 45.95, 14.65, 46.35)
    assert en.border["type"] == en.neighbours[0].border["type"] == "Polygon" and en.dashboards == ["closed", "open"]
    assert en.boards == ["traffic", "air-noise"]
    sl = who["member"].get(V1 + "/org/example", params={"lang": "sl"}).json()
    assert sl["title"] == "Primer" and sl["emblem"]["alt"] == "Bel trikotnik"
    assert sl["dashboards"] == ["open"]  # the other is not for a member's class: its name is not told


def test_nothing_in_the_emblem_can_run(portal):
    twin, who, _ = portal  # noqa: F811
    r = who["member"].get(who["member"].get(V1 + "/org/example").json()["emblem"]["url"])
    assert r.content == SVG and r.headers["content-type"].startswith("image/svg+xml")
    policy = r.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "sandbox" in policy and "script" not in policy
    assert r.headers["x-content-type-options"] == "nosniff"
    with twin.connect() as conn:  # the file is the whole definition: without an emblem in it there is none
        orgs.put(conn, SYSTEM, {k: v for k, v in EXAMPLE.items() if k != "emblem"})
    assert who["member"].get(V1 + "/org/example").json()["emblem"] is None
    assert who["member"].get(V1 + "/org/example/emblem").status_code == 404


def test_what_is_taken_as_an_emblem():
    assert orgs.picture(SVG) == "image/svg+xml" and orgs.picture(PNG) == "image/png"
    head = b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
    for bad in (
        b"", b"GIF89a", b"<html/>", PNG + b"0" * orgs.EMBLEM_MOST,
        head + b"<script>1</script></svg>",
        head + b"<foreignObject/></svg>",
        head + b"<image xlink:href='https://example.org/x.png'/></svg>",
        head + b"<use xlink:href='https://example.org/x.svg#a'/></svg>",
        head + b"<path onclick='x()'/></svg>",
        head + b"<path fill='url(https://example.org/#a)'/></svg>",
        head + b"<style>@import 'https://example.org/x.css';</style></svg>",
        head + b"<animate attributeName='href'/></svg>",
        b'<!DOCTYPE svg [<!ENTITY a "b">]>' + head + b"&a;</svg>",
    ):  # fmt: skip
        with pytest.raises(ValueError):
            orgs.picture(bad)


def test_a_definition_that_does_not_fit_changes_nothing(portal, tmp_path, capsys):
    twin, _who, _ = portal  # noqa: F811
    for wrong in (
        {"slug": "Not A Slug"}, {"modules": ["weather"]}, {"boards": ["weather"]}, {"boards": ["open"]}, {"municipality": "Nowhere"}, {"dashboards": ["none"]},
        {"neighbours": [OWN]}, {"neighbours": [NEXT, NEXT]}, {"title_sl": ""}, {"password": "x"}, {"emblem": {"file": "gone.svg"}},
        {"emblem": {"file": "example.svg", "alt_en": "x"}},
    ):  # fmt: skip
        path = tmp_path / "example.json"
        path.write_text(json.dumps({**EXAMPLE, "title_en": "Changed", **wrong}), encoding="utf-8")
        with pytest.raises(SystemExit, match="Nothing was changed"):
            cli.main(["org", "set", str(path)])
    assert ids(twin, "SELECT title_en FROM org") == ["Example"]
    assert cli.main(["org", "list"]) == 0 and "with 2 members, an emblem" in capsys.readouterr().out
    with twin.connect() as conn, pytest.raises(auth.Forbidden):
        orgs.put(conn, auth.Access(user_id=1, role="operator", via="session"), EXAMPLE)
    assert cli.main(["org", "remove", "example"]) == 0 and ids(twin, "SELECT slug FROM org") == []
    assert ids(twin, "SELECT action FROM audit_log WHERE action LIKE 'org.%%' ORDER BY at") == ["org.set", "org.remove"]
    assert ids(twin, "SELECT name FROM user_group") == ["Example people"]


def test_the_command_grants_nothing(portal):
    twin, _who, _ = portal  # noqa: F811
    assert ids(twin, "SELECT source_id FROM source_grant") == []


# ------------------------------------------------------------------ what lies in a municipality
def test_answers_are_cut_to_the_municipalities(portal):
    twin, who, _ = portal  # noqa: F811
    with (
        twin.connect() as conn
    ):  # the values of the twin are of one January, and a town shows those of the last two years
        conn.execute("UPDATE series SET last_ts = now()")
    own, near = town(twin, OWN), town(twin, NEXT)
    client = who["admin"]

    def get(path, *towns, **more):
        r = client.get(V1 + path, params={"municipality": list(towns), **more})
        assert r.status_code == 200, r.text
        return r.json()

    stations = {n: {f"Station {i}" for i in some} for n, some in ((own, (3, 4, 5, 6)), (near, (1, 2)))}
    for towns in ((own,), (near,), (own, near)):
        want = set().union(*(stations[t] for t in towns))
        assert {e["name"] for e in get("/entities", *towns, type="station")["items"]} == want
        sites = get("/map/sites", *towns)
        assert {s["name"] for s in sites["sites"] if s["type"] == "station"} == want and sites["unplaced"] == []
        assert {e["name"] for e in get("/latest", *towns, quantity="air_temperature")["items"]} <= want
        counted = {t["code"]: t["n"] for t in get("/entities/types", *towns)["items"]}
        assert counted["station"] == len(want) and counted["municipality"] == len(towns)  # not the one next door
        places = {s["entity_id"] for s in get("/series", *towns, limit=1000)["items"]}
        inside = {e["entity_id"] for e in get("/entities", *towns, limit=1000)["items"]}
        assert places and places <= inside
    assert get("/entities", 10**9)["items"] == [] and get("/entities", 2**63 - 1)["items"] == []
    assert client.get(V1 + "/entities", params={"municipality": 2**63}).status_code == 422
    assert client.get(V1 + "/entities", params={"municipality": [own] * 31}).status_code == 422


def test_what_stopped_more_than_two_years_ago_is_not_in_the_lists_of_a_municipality(portal):
    twin, who, _ = portal  # noqa: F811
    with twin.connect() as conn:
        conn.execute("DELETE FROM series_latest")
        conn.execute("UPDATE series SET last_ts = NULL")
        place = {r[1]: r[0] for r in conn.execute("SELECT entity_id, name FROM entity").fetchall()}
        table = {}
        for station, days in (("Station 3", 700), ("Station 3", 735), ("Station 4", 735), ("Station 5", 700)):
            table[station, days] = conn.execute(
                "INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, kind, access_class) "
                "SELECT %s, 1, %s, quantity_id, 'air_temp_c', 'Cel', 'measured', 'public' FROM quantity WHERE code = 'air_temperature' "
                "RETURNING series_id",
                [f"test:{station}:{days}", place[station]],
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO series_latest (series_id, ts, value) VALUES (%s, now() - make_interval(days => %s), 1.5)",
                [table[station, days], days],
            )
    towns = {"municipality": town(twin, OWN)}

    def get(path, **params):
        r = who["member"].get(V1 + path, params=params)
        assert r.status_code == 200, r.text
        return r.json()

    sensors = get("/org/example/sensors")
    kept = {s["name"]: [m["series_id"] for m in s["series"]] for s in sensors["stations"]}
    assert kept == {"Station 3": [table["Station 3", 700]], "Station 5": [table["Station 5", 700]]}
    assert sensors["totals"]["stations"] == 2 == sum(n for k, n in sensors["totals"].items() if k != "stations")
    assert {s["name"]: s["n_series"] for s in get("/map/sites", **towns)["sites"]} == {"Station 3": 1, "Station 5": 1}
    latest = {"quantity": "air_temperature"}
    assert {e["name"] for e in get("/latest", **latest, **towns)["items"]} == {"Station 3", "Station 5"}
    # the lists of the whole country have them all
    assert {"Station 3", "Station 4", "Station 5"} <= {s["name"] for s in get("/map/sites")["sites"]}
    assert {"Station 3", "Station 4", "Station 5"} <= {e["name"] for e in get("/latest", **latest)["items"]}


def test_where_the_water_comes_from_is_told_to_admins_only(portal):
    twin, who, _ = portal  # noqa: F811
    own = town(twin, OWN)
    kinds = ("water_source", "water_treatment", "reservoir")
    with twin.connect() as conn:
        for kind in kinds:
            conn.execute(
                "INSERT INTO entity_type SELECT (jsonb_populate_record(t, jsonb_build_object('code', %s::text))).* "
                "FROM entity_type t WHERE code = 'station' ON CONFLICT DO NOTHING",
                [kind],
            )
            place = conn.execute(
                "INSERT INTO entity (type, name, geom) VALUES (%s, %s, ST_SetSRID(ST_MakePoint(14.3, 46.2), 4326)) RETURNING entity_id",
                [kind, f"The {kind}"],
            ).fetchone()[0]
            made = conn.execute(
                "INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, period, kind, access_class) "
                "VALUES (%s, 1, %s, 1, 'level', 'm', '10 min', 'measured', 'public') RETURNING series_id",
                [f"test:{kind}", place],
            ).fetchone()[0]
            conn.execute("INSERT INTO series_latest (series_id, ts, value) VALUES (%s, now(), 1)", [made])
    for name, told in (("admin", True), ("member", False), ("duty", False), ("nobody", False)):
        for path in (
            "/entities?limit=1000",
            "/entities/types?",
            "/map/sites?",
            "/series?limit=1000",
            "/latest?quantity=air_temperature",
        ):
            r = who[name].get(f"{V1}{path}&municipality={own}")
            assert r.status_code == 200
            text = r.text if "types" not in path else str({f"The {i['code']}" for i in r.json()["items"] if i["n"]})
            assert all((f"The {k}" in text) == told for k in kinds), (name, path)
        if name != "nobody":
            assert ("The reservoir" in who[name].get(V1 + "/org/example/sensors").text) == told


def test_tiles_and_event_grids_of_a_municipality(portal):
    twin, who, _ = portal  # noqa: F811
    own, near = town(twin, OWN), town(twin, NEXT)
    with twin.connect() as conn:
        conn.execute(
            "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('bridge', 'a', 'a', 'any') ON CONFLICT DO NOTHING"
        )
        conn.execute(
            "INSERT INTO event_type (code, name_en) VALUES ('earthquake', 'Earthquake') ON CONFLICT DO NOTHING"
        )
        for name, x, y in conn.execute(
            "SELECT name, ST_X(ST_PointOnSurface(geom)), ST_Y(ST_PointOnSurface(geom)) FROM entity WHERE entity_id = ANY(%s)",
            [[own, near]],
        ).fetchall():
            conn.execute(
                "INSERT INTO entity (type, name, geom) VALUES ('bridge', %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326))",
                ["Bridge of " + name, x, y],
            )
            conn.execute(
                "INSERT INTO event (type, source_id, ext_id, t_start, geom, access_class, attrs) "
                "VALUES ('earthquake', 1, %s, now() - interval '1 hour', ST_SetSRID(ST_MakePoint(%s, %s), 4326), 'public', '{}')",
                [f"quake {name}", x, y],
            )

    def get(path, **params):
        r = who["member"].get(V1 + path, params=params)
        assert r.status_code == 200, r.text
        return r

    from soca_fm.store.queries import tiles

    # one address with and without the municipality, so that the cache has to tell them apart
    box = tiles.covering(8, 13.4, 45.4, 16.6, 46.9)
    found = {
        t: b"".join(
            get(f"/tiles/entities/8/{x}/{y}.mvt", types="bridge", **({"municipality": t} if t else {})).content
            for x, y in box
        )
        for t in (None, own, near)
    }
    names = {own: f"Bridge of {OWN}".encode(), near: f"Bridge of {NEXT}".encode()}
    assert all(n in found[None] for n in names.values())
    assert names[own] in found[own] and names[near] not in found[own]
    assert names[near] in found[near] and names[own] not in found[near]
    for path, params in (
        ("/events/summary", {"days": 1}),
        ("/events/density", {"type": "earthquake", "period": "month"}),
    ):
        cells = {
            t: get(path, **params, **({"municipality": t} if t else {})).json()["cells"] for t in (None, own, near)
        }
        assert len(cells[own]) == len(cells[near]) == 1 and cells[own] != cells[near]
        assert all(c in cells[None] for c in cells[own] + cells[near])


def test_events_of_a_municipality(portal):
    twin, who, _ = portal  # noqa: F811
    own, near = town(twin, OWN), town(twin, NEXT)
    station = ids(twin, "SELECT entity_id FROM entity WHERE name = 'Station 4'")[0]
    box = "ST_MakeEnvelope({}, 4326)".format
    rows = {
        "point inside": ("ST_SetSRID(ST_MakePoint(14.3, 46.2), 4326)", None),
        "point next door": ("ST_SetSRID(ST_MakePoint(14.1, 46.0), 4326)", None),
        "only the municipality known": ("NULL", own),
        "only the one next door known": ("NULL", near),
        "tied to a station": ("NULL", station),
        "warning for the region": (box("14.0, 45.9, 15.0, 46.5"), None),
        "warning for the region beyond": (box("14.65, 46.0, 15.0, 46.5"), None),  # shares the border
        "nowhere": ("NULL", None),
    }
    with twin.connect() as conn:
        conn.execute("INSERT INTO event_type (code, name_en) VALUES ('test_kind', 'Test')")
        for name, (geom, entity) in rows.items():
            conn.execute(
                "INSERT INTO event (type, source_id, ext_id, t_start, geom, entity_id, access_class, attrs) "
                f"VALUES ('test_kind', 1, %s, '2026-01-01T10:00Z', {geom}, %s, 'public', '{{}}')",
                [name, entity],
            )
    r = who["nobody"].get(V1 + "/events", params={"municipality": own, "type": "test_kind"}).json()["items"]
    assert {e["ext_id"] for e in r} == {
        "point inside", "only the municipality known", "tied to a station", "warning for the region"
    }  # fmt: skip
    # an official warning is for a region: for the municipality whose middle it holds, not for one that it only cuts
    with twin.connect() as conn:
        conn.execute("INSERT INTO event_type (code, name_en) VALUES ('warning_wind', 'Wind') ON CONFLICT DO NOTHING")
        lon, lat = conn.execute(
            "SELECT ST_X(ST_Centroid(geom)), ST_Y(ST_Centroid(geom)) FROM entity WHERE entity_id = %s", [own]
        ).fetchone()
        for name, west in (("holds the middle", lon - 0.01), ("cuts it", lon + 0.01)):
            conn.execute(
                "INSERT INTO event (type, source_id, ext_id, t_start, geom, access_class, attrs) VALUES "
                "('warning_wind', 1, %s, '2026-01-01T10:00Z', ST_MakeEnvelope(%s, %s, %s, %s, 4326), 'public', '{}')",
                [name, west, lat - 1, lon + 2, lat + 1],
            )
    told = who["nobody"].get(V1 + "/events", params={"municipality": own, "type": "warning_wind"}).json()["items"]
    assert [e["ext_id"] for e in told] == ["holds the middle"]
    alone = next(e for e in r if e["ext_id"] == "only the municipality known")
    assert alone["lon"] is None and alone["lat"] is None  # found, and still without a position


def test_exposure_and_alerts_of_municipalities(portal):
    twin, who, _ = portal  # noqa: F811
    own, near = town(twin, OWN), town(twin, NEXT)
    with twin.connect() as conn:
        for place, n in ((own, 3), (near, 5)):
            conn.execute(
                "INSERT INTO exposure_static (hazard, scenario, municipality_id, subject, category, n, n_all, people, people_all, "
                "area_m2, area_all_m2) VALUES ('flood', 'Q100', %s, 'building', 'residential', %s, 9, 1, 2, 3, 4)",
                [place, n],
            )
        conn.execute(
            "INSERT INTO rule (code, class, kind, level, selector, params) VALUES ('test_high', 'hazard', 'threshold', 'warning', '{}', '{}')"
        )
        for i in (1, 4):
            conn.execute(
                "INSERT INTO alert (rule_id, class, level, entity_id, subject, opened_at, title) SELECT rule_id, 'hazard', 'warning', "
                "(SELECT entity_id FROM entity WHERE name = %s), %s, now(), %s FROM rule WHERE code = 'test_high'",
                [f"Station {i}", f"test:{i}", f"High at {i}"],
            )
    ask = who["nobody"].get
    for towns, n, highs in (
        ([own], 3, {"High at 4"}),
        ([near], 5, {"High at 1"}),
        ([own, near], 8, {"High at 1", "High at 4"}),
    ):
        got = ask(V1 + "/exposure", params={"municipality": towns}).json()
        assert got["items"][0]["n"] == n and got["municipality_id"] == (towns[0] if len(towns) == 1 else None)
        titles = {
            a["title"] for a in ask(V1 + "/alerts", params={"municipality": towns, "rule": "test_high"}).json()["items"]
        }
        areas = ask(V1 + "/alerts/areas", params={"municipality": towns}).json()["items"]
        assert titles == highs == {a["title"] for i in areas for a in i["alerts"] if a["rule"] == "test_high"}  # fmt: skip


# ------------------------------------------------------------------ the sensors
NOW = dt.datetime(2026, 12, 30, 12, tzinfo=dt.UTC)


def series(**more):
    return {
        "source": "arso_live", "feed": "obs", "step": 1, "usual": 48, "period_s": 600.0, "own_h": None, "season": False,
        "last_ts": NOW, "first_ts": NOW - dt.timedelta(days=400), "missing": 0, **more,
    }  # fmt: skip


def test_the_state_of_a_measurement():
    def state(hours, delay=1800.0, **more):
        got = sensors.judged(series(last_ts=NOW - dt.timedelta(hours=hours), **more), delay, NOW, NOW.date())
        return got["state"], got["reason"]

    assert state(1) == ("works", None)  # comes every 30 minutes, and is half an hour behind
    assert state(2) == ("late", None) and state(7) == ("silent", None)
    assert state(7, own_h=12) == ("late", None)  # is given longer
    assert state(7, delay=None) == ("works", None)  # of a feed nothing is known of nobody is blamed early
    assert state(60, step=3, delay=86400.0) == ("works", None)  # every third day
    assert state(24 * 40, season=True) == ("off", "season")
    assert state(24 * 91) == ("off", "ended")
    assert state(7, source="drinking_water", feed="") == ("off", "irregular")
    assert [sensors.of_station(s) for s in (["works", "off"], ["works", "silent"], ["late", "silent"], ["silent"], ["off"])] == [
        "works", "partly", "late", "silent", "off"]  # fmt: skip


def test_an_archive_that_is_not_asked_again_is_not_silent():
    daily = {"source": "arso_meteo", "feed": "daily", "usual": 1}

    def of(hours):
        return sensors.judged(series(last_ts=NOW - dt.timedelta(hours=hours), **daily), 86400.0, NOW, NOW.date())

    assert (of(24)["state"], of(24)["reason"]) == ("works", None)
    old = of(24 * 31)
    assert (old["state"], old["reason"], old["late_after_s"], old["silent_since"]) == ("off", "archive", None, None)
    assert old["share_30d"] is None and of(24)["share_30d"] is None
    handed = sensors.judged(series(last_ts=NOW - dt.timedelta(hours=1), source="hrastnica", feed=""), 1800.0, NOW, NOW.date())
    assert (handed["state"], handed["reason"]) == ("off", "archive")  # from files: not of now, however new it is
    assert sensors.of_station(["works", old["state"]]) == "works"  # beside the live series the station is not "partly"


def test_wells_that_come_a_day_after_the_others_are_not_silent(twin):  # noqa: F811
    with twin.connect() as conn:
        source = conn.execute(
            "INSERT INTO source (name, title, domain) VALUES ('arso_hydro', 'ARSO', 'hydro') "
            "ON CONFLICT (name) DO UPDATE SET title = EXCLUDED.title RETURNING source_id"
        ).fetchone()[0]
        for feed in ("wells", "other"):  # both seem to be 30 hours behind, by their newest value
            for k in range(1, 30):
                conn.execute(
                    "INSERT INTO completeness_behind (source_id, feed, at, behind_s) VALUES (%s, %s, %s, %s)",
                    [source, feed, NOW - dt.timedelta(hours=5 * k), 30 * 3600],
                )
        found = queries.delays(conn, {source: "arso_hydro"}, NOW)
    assert found[source, "wells"] == (24 + 34) * 3600 and found[source, "other"] == 30 * 3600

    def state(hours):
        well = series(source="arso_hydro", feed="wells", usual=24, last_ts=NOW - dt.timedelta(hours=hours))
        return sensors.judged(well, found[source, "wells"], NOW, NOW.date())["state"]

    assert [state(h) for h in (39, 50, 70)] == ["works", "works", "silent"]


def test_an_archive_that_is_behind_is_no_lack_while_the_live_feed_comes():
    def states(*what):
        rows = [{"source": "arso", "feed": f, "quantity": q} for f, q, _ in what]
        found = [{"state": s, "reason": None, "silent_since": NOW if s == "silent" else None} for *_, s in what]
        sensors.not_missed(rows, found)
        return [(j["state"], j["reason"], j["silent_since"]) for j in found]

    works, gone = ("works", None, None), ("off", "elsewhere", None)
    assert states(("live", "discharge", "works"), ("hourly", "discharge", "silent")) == [works, gone]
    # of the same feed, of another quantity, of no known quantity, or when the other does not come either: it is missed
    assert states(("live", "wind", "works"), ("live", "wind", "late"))[1] == ("late", None, None)
    assert states(("live", "discharge", "works"), ("hourly", "level", "silent"))[1][0] == "silent"
    assert states(("live", None, "works"), ("hourly", None, "silent"))[1][0] == "silent"
    assert states(("live", "level", "late"), ("hourly", "level", "silent")) == [
        ("late", None, None),
        ("silent", None, NOW),
    ]


def test_pages_of_stations_what_needs_a_look_first():
    states = ("works", "off", "silent", "partly", "late", "works", "silent")
    found = [{"state": s, "name": n, "entity_id": i} for i, (s, n) in enumerate(zip(states, "gfedcba", strict=True))]
    whole = [6, 2, 4, 3, 5, 0, 1]
    for limit in range(1, 9):
        seen, after = [], None
        while True:
            part, after = sensors.page(found, None, limit, after)
            seen += [s["entity_id"] for s in part]
            if after is None:
                break
            assert len(part) == limit
        assert seen == whole
    assert [s["entity_id"] for s in sensors.page(found, ["works", "late"], 9, None)[0]] == [4, 5, 0]


def test_the_share_of_the_last_30_days():
    today = NOW.date()
    assert sensors.share(series(), today) == 1.0
    assert sensors.share(series(missing=48 * 3), today) == 0.9
    assert sensors.share(series(first_ts=NOW - dt.timedelta(days=10), missing=48), today) == 0.9  # of the days it had
    assert sensors.share(series(usual=None), today) is None
    assert sensors.share(series(last_ts=NOW - dt.timedelta(days=50)), today) == 0.0
    assert sensors.share(series(usual=1, step=3, missing=1), today) == 0.9


def test_the_sensors_of_the_municipality(portal):
    twin, who, _ = portal  # noqa: F811
    with twin.connect() as conn:
        conn.execute("DELETE FROM series_latest")
        place = {r[1]: r[0] for r in conn.execute("SELECT entity_id, name FROM entity").fetchall()}
        table = {}
        # station, source, class, hours since the last value
        for key, station, source, cls, hours in (
            ("a1", "Station 3", 1, "public", 0), ("a2", "Station 3", 1, "public", 60),
            ("b1", "Station 4", 1, "public", 60),
            ("c1", "Station 5", 3, "restricted", 0),
            ("d1", "Station 1", 1, "public", 0),
        ):  # fmt: skip
            table[key] = conn.execute(
                "INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, period, kind, access_class) "
                "VALUES (%s, %s, %s, %s, %s, 'Cel', '10 min', 'measured', %s) RETURNING series_id",
                [f"test:{key}", source, place[station], 2 if key == "a2" else 1, key, cls],
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO series_latest (series_id, ts, value) VALUES (%s, now() - make_interval(hours => %s), 1.5)",
                [table[key], hours],
            )
        conn.execute(
            "INSERT INTO rule (code, class, kind, level, selector, params) VALUES ('test_stale', 'data', 'stale', 'warning', '{}', '{}')"
        )
        conn.execute(
            "INSERT INTO alert (rule_id, class, level, series_id, entity_id, subject, opened_at, title) "
            "SELECT rule_id, 'data', 'warning', %s, %s, 'series:x', now(), 'No new values' FROM rule WHERE code = 'test_stale'",
            [table["a2"], place["Station 3"]],
        )
        for key, station, title in (("d1", "Station 1", "Next door"), ("c1", "Station 5", "SECRET")):
            conn.execute(
                "INSERT INTO alert (rule_id, class, level, series_id, entity_id, subject, opened_at, title) "
                "SELECT rule_id, 'data', 'warning', %s, %s, %s, now(), %s FROM rule WHERE code = 'test_stale'",
                [table[key], place[station], f"series:{key}", title],
            )

    def ask(name, **more):
        r = who[name].get(V1 + "/org/example/sensors", params=more)
        assert r.status_code == 200, r.text
        got = models.OrgSensors.model_validate(r.json())
        return got, {s.name: s for s in got.stations}

    got, at = ask("member")
    assert [(s.name, s.state) for s in got.stations] == [
        ("Station 4", "silent"),
        ("Station 3", "partly"),
    ] and got.next is None
    first, _ = ask("member", limit=1)
    second, _ = ask("member", limit=1, cursor=first.next)
    assert [s.name for s in (*first.stations, *second.stations)] == ["Station 4", "Station 3"] and second.next is None
    some, at_some = ask("member", state=["partly", "off"])
    assert set(at_some) == {"Station 3"} and some.totals == first.totals == got.totals  # counted over all
    for bad in ("x", "bnVsbA", "WzEsMiwzXQ", "é"):
        assert who["member"].get(V1 + "/org/example/sensors", params={"cursor": bad}).status_code == 400, bad
    assert who["nobody"].get(V1 + "/org/example/sensors", params={"cursor": "x"}).status_code == 404  # nothing is told
    assert who["member"].get(V1 + "/org/example/sensors", params={"state": "broken"}).status_code == 422
    assert got.totals.model_dump() == {"stations": 2, "works": 0, "partly": 1, "late": 0, "silent": 1, "off": 0}
    assert at["Station 4"].silent_since == at["Station 4"].last_ts and at["Station 3"].silent_since is None
    one = {s.series_id: s for s in at["Station 3"].series}
    assert (one[table["a1"]].state, one[table["a2"]].state) == ("works", "silent")
    assert one[table["a1"]].interval_s == 600 and one[table["a1"]].last_value == 1.5
    assert at["Station 3"].municipality_id == town(twin, OWN)

    # a member sees the alerts on data of the own municipality and the neighbours, here and nowhere else
    def titles(name, **more):
        got, at = ask(name, **more)
        return got.alerts_shown, {n: [a.title for s in p.series for a in s.alerts] for n, p in at.items()}

    assert titles("member") == (True, {"Station 3": ["No new values"], "Station 4": []})
    around = {"Station 1": ["Next door"], "Station 3": ["No new values"], "Station 4": []}
    assert titles("member", area="around") == (True, around)
    assert titles("duty", area="around") == (True, around)
    assert (
        who["member"].get(V1 + "/alerts", params={"rule": "test_stale", "class": "data"}).json().get("items", []) == []
    )
    # a source that is not public: only after its grant, and marked
    assert "Station 5" not in at and "Smart meters" not in who["member"].get(V1 + "/org/example/sensors").text
    with twin.connect() as conn:
        name = conn.execute("SELECT group_id FROM user_group").fetchone()[0]
        auth.users.grant(conn, SYSTEM, "sunseed", group_id=name)
    _, at = ask("member")
    assert at["Station 5"].sources[0].restricted and not at["Station 3"].sources[0].restricted
    # the neighbours only when they are asked for
    assert set(ask("member", area="around")[1]) == {"Station 1", "Station 3", "Station 4", "Station 5"}


def test_the_sources_of_a_portal(portal):
    twin, who, _ = portal  # noqa: F811
    with twin.connect() as conn:
        conn.execute("DELETE FROM series_latest")
        place = {r[1]: r[0] for r in conn.execute("SELECT entity_id, name FROM entity").fetchall()}
        quantity = conn.execute("SELECT quantity_id FROM quantity WHERE code = 'air_temperature'").fetchone()[0]
        number = {}
        for name, cls in (("here", "public"), ("beside", "public"), ("stopped", "public"), ("closed_x", "restricted"),
                          ("gurs_rpe", "public"), ("warner", "public"), ("reporter", "public"), ("register_x", "public"),
                          ("shut_register", "restricted"), ("unrelated", "public")):  # fmt: skip
            number[name] = conn.execute(
                "INSERT INTO source (name, title, domain, publisher, licence, access_class) VALUES (%s, %s, 'weather', 'An owner', 'CC BY 4.0', %s) "
                "ON CONFLICT (name) DO UPDATE SET title = excluded.title RETURNING source_id",
                [name, f"Title of {name}", cls],
            ).fetchone()[0]
        for name, station, days in (("here", "Station 3", 1), ("here", "Station 1", 2), ("beside", "Station 1", 3),
                                    ("stopped", "Station 3", 735), ("closed_x", "Station 3", 1)):  # fmt: skip
            conn.execute(
                "WITH s AS (INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, kind, access_class) "
                "SELECT %s, source_id, %s, %s, 'air_temp_c', 'Cel', 'measured', access_class FROM source WHERE name = %s RETURNING series_id) "
                "INSERT INTO series_latest (series_id, ts, value) SELECT series_id, now() - make_interval(days => %s), 1.5 FROM s",
                [f"{name}:{station}", place[station], quantity, name, days],
            )
        conn.execute(
            "INSERT INTO event_type (code, name_en, name_sl) VALUES ('warning_test', 'Test warning', 'Opozorilo'), ('fire_test', 'Fires', 'Požari') ON CONFLICT DO NOTHING"
        )
        for name, kind, lon, days in (("warner", "warning_test", 3.0, 5), ("reporter", "fire_test", 14.5, 9), ("reporter", "fire_test", 14.5, 900),
                                      ("unrelated", "fire_test", 3.0, 5)):  # fmt: skip
            conn.execute(
                "INSERT INTO event (type, source_id, ext_id, t_start, geom, access_class, attrs) "
                "VALUES (%s, %s, %s, now() - make_interval(days => %s), ST_SetSRID(ST_MakePoint(%s, 46.2), 4326), 'public', '{}')",
                [kind, number[name], f"{name}{days}", days, lon],
            )
        for name in ("register_x", "shut_register"):
            conn.execute(
                "INSERT INTO entity (type, name, geom, attrs) VALUES ('station', %s, ST_SetSRID(ST_MakePoint(14.5, 46.2), 4326), %s)",
                [f"Thing of {name}", json.dumps({"origin": f"{name}:1"})],
            )

    def ask(name, **more):
        r = who[name].get(V1 + "/org/example/sources", params=more)
        assert r.status_code == 200 and "no-store" in r.headers["cache-control"], r.text
        return [s for s in models.OrgSources.model_validate(r.json()).items]

    got = ask("member")
    at = {s.name: s for s in got}
    assert {"here", "beside", "reporter", "register_x", "gurs_rpe", "warner"} <= set(at)
    assert not {"stopped", "closed_x", "unrelated", "shut_register"} & set(at)
    assert [s.name for s in got][:2] == ["here", "beside"]  # those that measure in the municipality, then beside it
    here = at["here"]
    assert (here.n_places, here.n_places_around, here.measures) == (1, 1, ["Air temperature"])
    assert here.publisher == "An owner" and here.licence == "CC BY 4.0" and not here.restricted
    age = dt.datetime.now(dt.UTC) - here.last_ts
    assert dt.timedelta(hours=23) < age < dt.timedelta(hours=25)
    assert (at["beside"].n_places, at["beside"].n_places_around) == (0, 1)
    assert at["reporter"].n_events == 1 and at["reporter"].reports == ["Fires"]
    assert at["warner"].used_for == ["warnings"] and at["warner"].n_events == 0
    assert at["gurs_rpe"].used_for == ["map"] and at["register_x"].n_objects == 1
    assert next(s for s in ask("member", lang="sl") if s.name == "reporter").reports == ["Požari"]
    assert ask("admin")[0].name in ("closed_x", "here") and {"closed_x", "shut_register"} <= {
        s.name for s in ask("admin")
    }

    with twin.connect() as conn:  # after its grant a source is there, marked as not public
        group = conn.execute("SELECT group_id FROM user_group").fetchone()[0]
        auth.users.grant(conn, SYSTEM, "closed_x", group_id=group)
    assert next(s for s in ask("member") if s.name == "closed_x").restricted


def test_the_newest_values_are_looked_up_from_the_series_of_the_quantity(portal):
    """Not from the newest values of all series, once more for every place of the municipality: that took minutes."""
    from soca_fm.store.queries import latest, registry

    twin, _who, _ = portal  # noqa: F811
    asked = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, query, params):
            asked.append((query, params))
            return self

        def fetchall(self):
            return []

    with twin.connect() as conn:
        quantity = registry.quantity_id(conn, "air_temperature")
        fake = type("Conn", (), {"cursor": lambda self, **k: Cursor()})()
        latest.latest(fake, SYSTEM, quantity, municipalities=[town(twin, OWN)])
        conn.execute("SET LOCAL enable_seqscan = off")  # the tables of a test are small: what could go by an index does
        plan = "\n".join(r[0] for r in conn.execute("EXPLAIN " + asked[0][0], asked[0][1]).fetchall())
    assert "CTE mine" in plan and "Seq Scan on series_latest" not in plan


def test_the_companies_whose_power_cuts_are_not_here(portal):  # noqa: F811
    from soca_fm.infra import distributors
    from soca_fm.infra.utilities import DISTRIBUTION

    table = distributors.companies()
    assert len(table) == 212 and {c for of in table.values() for c in of} == set(DISTRIBUTION.values())
    assert set(distributors.CUTS) < set(DISTRIBUTION.values())
    one = next(k for k, of in table.items() if of == ("Elektro Ljubljana",))
    two = next(k for k, of in table.items() if of == ("Elektro Gorenjska", "Elektro Ljubljana"))
    celje = next(k for k, of in table.items() if of == ("Elektro Celje",))
    twin, who, group = portal  # noqa: F811

    def asked(name):
        r = who[name].get(V1 + "/org/example")
        return {d["company"]: d for d in r.json()["distributors"] or []}, r.json()["distributors"]

    with twin.connect() as conn:
        for name in ("power_cuts", "celje_cuts"):
            conn.execute(
                "INSERT INTO source (name, title, domain, access_class) VALUES (%s, 'x', 'energy', 'restricted') "
                "ON CONFLICT (name) DO UPDATE SET access_class = 'restricted'",
                [name],
            )
        own, beside = conn.execute("SELECT municipality_id, neighbour_ids[1] FROM org WHERE slug = 'example'").fetchone()
        for eid, code in ((own, one), (beside, two)):
            conn.execute(
                "UPDATE entity SET attrs = attrs || jsonb_build_object('register', jsonb_build_object('code', %s::int)) WHERE entity_id = %s",
                [code, eid],
            )
    assert asked("member")[1] is None  # who may not see cuts is told nothing of them
    with twin.connect() as conn:
        auth.users.grant(conn, SYSTEM, "power_cuts", group_id=group)
    at, _ = asked("member")
    assert at["Elektro Ljubljana"] == {"company": "Elektro Ljubljana", "municipalities": [own, beside], "part": [beside], "covered": False}  # fmt: skip
    assert at["Elektro Gorenjska"]["covered"] and at["Elektro Gorenjska"]["part"] == [beside]
    with twin.connect() as conn:
        conn.execute("UPDATE entity SET attrs = jsonb_set(attrs, '{register,code}', to_jsonb(%s::int)) WHERE entity_id = %s", [celje, own])  # fmt: skip
    # the notices of Celje are for admins only: to a member they are as those that nobody collects
    assert not asked("member")[0]["Elektro Celje"]["covered"] and asked("admin")[0]["Elektro Celje"]["covered"]
