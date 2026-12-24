"""Dashboards: what a document may be, who sees and saves it, and that nobody overwrites another's."""

import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from fastapi.testclient import TestClient  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from test_api import V1, app, twin  # noqa: E402, F401  (fixtures)

from soca_fm.api import deps, models  # noqa: E402
from soca_fm.api.access import Access  # noqa: E402
from soca_fm.store.queries import dashboards as queries  # noqa: E402

CSRF = {"x-requested-with": "soca"}
SNOW = "arso:meteo:daily:1890:"  # Kredarica
MURA = "arso:hydro:surface:"


def spec(**more):
    return {
        "layout": [{"id": "w1", "x": 0, "y": 0, "w": 8, "h": 4}, {"id": "w2", "x": 8, "y": 0, "w": 4, "h": 4}],
        "filters": {"period": "7d", "quantity": "discharge"},
        "widgets": {"w1": {"type": "map", "quantity": "$quantity"}, "w2": {"type": "stat", "count": "open_alarms"}},
        **more,
    }


def body(version=0, access_class="internal", **more):
    return {"title_en": "Rivers", "title_sl": "Reke", "access_class": access_class, "version": version,
            "spec": spec(**more)}  # fmt: skip


def test_a_card_speaks_the_language_asked_for(app, people):  # noqa: F811
    told = body(about_en="Which rivers are high.", draft=True)
    assert people["analyst"].put(V1 + "/dashboards/rivers", json=told).status_code == 200
    for lang, about in (("en", "Which rivers are high."), ("sl", "Which rivers are high.")):  # there is no other
        (card,) = people["viewer"].get(f"{V1}/dashboards?lang={lang}").json()["items"]
        assert (card["about"], card["draft"], "spec" in card) == (about, True, False)
        assert card["quantities"] == ["discharge"]  # the map shows the quantity of the filter


def test_a_card_names_the_quantity_of_a_series_only_to_who_may_see_it(twin, people):  # noqa: F811
    with twin.connect() as conn:
        closed = conn.execute("SELECT source_id FROM source WHERE access_class <> 'public' LIMIT 1").fetchone()[0]
        place = conn.execute("SELECT entity_id FROM entity LIMIT 1").fetchone()[0]
        conn.execute("INSERT INTO quantity (code, name_en, unit) VALUES ('kept_back', 'x', '1') ON CONFLICT DO NOTHING")
        number = conn.execute(
            "INSERT INTO series (key, source_id, entity_id, quantity_id, access_class) SELECT 'card:closed', %s, %s, quantity_id, "
            "'restricted' FROM quantity WHERE code = 'kept_back' RETURNING series_id",
            [closed, place],
        ).fetchone()[0]
        conn.commit()
        document = spec(
            widgets={"w1": {"type": "stat", "series": number}, "w2": {"type": "map", "quantity": "discharge"}}
        )
        conn.execute(
            "INSERT INTO dashboard (slug, title_en, title_sl, access_class, version, spec) VALUES ('mixed', 'M', 'M', 'public', 1, %s)",
            [json.dumps(document)],
        )
        conn.commit()
    of = lambda who: {d["slug"]: d["quantities"] for d in people[who].get(V1 + "/dashboards").json()["items"]}["mixed"]  # noqa: E731
    assert of("admin") == ["kept_back", "discharge"]
    assert of("viewer") == ["discharge"]  # no grant for that source
    assert of("nobody") == ["discharge"]


def test_a_document_that_cannot_be_drawn_is_refused():
    models.DashboardSpec.model_validate(spec())
    place = {"id": "w1", "x": 0, "y": 0, "w": 8, "h": 4}
    for wrong in (
        {"layout": [place]},  # w2 has no place
        {"layout": [place, {"id": "w2", "x": 9, "y": 0, "w": 4, "h": 4}]},  # over the edge
        {"layout": [place, {"id": "w2", "x": 7, "y": 3, "w": 4, "h": 4}]},  # on each other
        {"filters": {"period": "7d"}},  # w1 asks for $quantity
        {"widgets": {"w1": {"type": "map", "quantity": "$quantity"}, "w2": {"type": "stat"}}},  # shows nothing
        {"widgets": {"w1": {"type": "map", "quantity": "$quantity"}, "w2": {"type": "iframe", "url": "x"}}},
    ):
        with pytest.raises(ValidationError):
            models.DashboardSpec.model_validate(spec(**wrong))


@pytest.fixture
def people(app, monkeypatch):  # noqa: F811
    inside = frozenset({"public", "restricted", "internal"})
    who = {
        "viewer": Access(user_id=1, login="viewer", role="viewer", via="session", classes=inside),
        "analyst": Access(user_id=2, login="analyst", role="analyst", via="session", classes=inside),
        "outsider": Access(user_id=3, login="outsider", role="analyst", via="session"),
        "admin": Access(user_id=4, login="admin", role="admin", via="session", classes=inside, everything=True),
        "token": Access(user_id=2, login="analyst", role="analyst", via="token", classes=inside),
    }
    monkeypatch.setattr(
        deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: who[bearer] if bearer else None
    )
    clients = {name: TestClient(app, headers={"Authorization": f"Bearer {name}", **CSRF}) for name in who}
    return {**clients, "nobody": TestClient(app, headers=CSRF)}


def test_an_analyst_makes_a_dashboard_and_only_those_who_may_see_it_do(app, people):  # noqa: F811
    url = V1 + "/dashboards/rivers"
    assert people["nobody"].put(url, json=body()).status_code == 401
    assert people["viewer"].put(url, json=body()).status_code == 403
    assert people["token"].put(url, json=body()).status_code == 403
    bare = TestClient(app, headers={"Authorization": "Bearer analyst"})
    assert bare.put(url, json=body()).status_code == 403  # without the header of our page
    assert people["analyst"].put(V1 + "/dashboards/No Such", json=body()).status_code == 422
    assert people["analyst"].put(url, json=body(3)).status_code == 404  # nothing there to change
    r = people["analyst"].put(url, json=body(), params={"lang": "sl"})
    assert r.status_code == 200, r.text
    made = models.Dashboard.model_validate(r.json())
    assert made.title == "Reke" and made.version == 1 and made.may_edit
    assert people["analyst"].put(url, json=body()).status_code == 409  # the name is taken

    seen = people["viewer"].get(url).json()
    assert seen["spec"]["widgets"]["w1"] == {"type": "map", "quantity": "$quantity"} and not seen["may_edit"]
    listed = models.DashboardList.model_validate(people["viewer"].get(V1 + "/dashboards").json())
    assert [d.slug for d in listed.items] == ["rivers"] and not listed.may_create
    # a card needs no second request: what it answers, whether it is a draft, and what its widgets show
    (card,) = listed.items
    assert card.quantities == ["discharge"] and not card.draft
    for hidden in ("nobody", "outsider"):
        assert people[hidden].get(url).status_code == 404
        assert people[hidden].get(V1 + "/dashboards").json()["items"] == []
    assert people["outsider"].put(url, json=body(1)).status_code == 404
    # an analyst who sees only public data could not save one of their own, so none is offered
    assert people["analyst"].get(V1 + "/dashboards").json()["may_create"]
    assert not people["outsider"].get(V1 + "/dashboards").json()["may_create"]


def test_what_everybody_sees_is_an_admins_to_change(people):
    url = V1 + "/dashboards/open"
    assert people["analyst"].put(url, json=body(access_class="public")).status_code == 403
    assert people["admin"].put(url, json=body(access_class="public")).status_code == 200
    assert people["nobody"].get(url).json()["title"] == "Rivers"
    assert people["analyst"].put(url, json=body(1)).status_code == 403  # nor taken away from everybody
    assert people["outsider"].put(V1 + "/dashboards/mine", json=body()).status_code == 403  # would not see it


def test_nobody_overwrites_another_and_the_last_versions_are_kept(people):
    url = V1 + "/dashboards/rivers"
    assert people["analyst"].put(url, json=body()).status_code == 200
    assert people["admin"].put(url, json=body(1)).json()["version"] == 2
    assert people["analyst"].put(url, json=body(1)).status_code == 409  # edited version 1, 2 is there
    for v in range(2, queries.KEPT + 3):
        assert people["analyst"].put(url, json=body(v)).json()["version"] == v + 1
    kept = models.DashboardVersions.model_validate(people["analyst"].get(url + "/versions").json()).items
    assert len(kept) == queries.KEPT and kept[0].version == queries.KEPT + 3 and kept[0].saved_by == "analyst"
    assert people["viewer"].get(url + "/versions").status_code == 403


def test_a_hazard_widget_needs_the_hazard_filter():
    one = {"layout": [{"id": "w1", "x": 0, "y": 0, "w": 8, "h": 4}], "widgets": {"w1": {"type": "exposure_map"}}}
    models.DashboardSpec.model_validate({**one, "filters": {"hazard": "flood"}})
    with pytest.raises(ValidationError):
        models.DashboardSpec.model_validate({**one, "filters": {}})


def test_single_buildings_are_for_admins(app, people):  # noqa: F811
    url = V1 + "/exposure/buildings?municipality=999999"
    assert people["nobody"].get(url).status_code == 401
    for who in ("viewer", "analyst", "outsider", "token"):
        assert people[who].get(url).status_code == 403, who
    assert people["admin"].get(url).status_code == 404  # may ask; there is no such municipality
    assert people["admin"].get(url + "&hazard=flood&scenario=high").status_code == 422


def test_dashboards_from_files_do_not_overwrite_what_somebody_saved(app, twin, people, tmp_path):  # noqa: F811
    from soca_fm.api import dashboards as files

    for path in files.FOLDER.glob("*.json"):
        files.read(path)  # every file of the repository can be drawn
    path = tmp_path / "flood.json"
    document = {k: v for k, v in body().items() if k != "version"}
    path.write_text(json.dumps(document), encoding="utf-8")
    with twin.connect() as conn:
        assert files.sync(conn, tmp_path) == {"flood": "made"}
        assert files.sync(conn, tmp_path) == {"flood": "same"}
        path.write_text(json.dumps({**document, "title_en": "Floods"}), encoding="utf-8")
        assert files.sync(conn, tmp_path) == {"flood": "changed"}
        conn.commit()
    assert people["analyst"].put(V1 + "/dashboards/flood", json=body(2)).status_code == 200
    with twin.connect() as conn:
        assert files.sync(conn, tmp_path) == {"flood": "edited by somebody, left"}
        # force is for one dashboard that is named, and leaves the others alone
        (tmp_path / "other.json").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        with pytest.raises(ValueError, match="one dashboard"):
            files.sync(conn, tmp_path, force=True)
        with pytest.raises(ValueError, match="no file"):
            files.sync(conn, tmp_path, force=True, only="flod")
        assert files.sync(conn, tmp_path, force=True, only="other") == {"other": "made"}
        assert files.sync(conn, tmp_path) == {"flood": "edited by somebody, left", "other": "same"}
        assert files.sync(conn, tmp_path, only="flood") == {"flood": "edited by somebody, left"}
        assert files.sync(conn, tmp_path, force=True, only="flood") == {"flood": "changed"}
        # what somebody saved stays among the versions
        assert "analyst" in " ".join(str(v["saved_by"]) for v in queries.versions(conn, Access.system(), "flood")[1:])


def test_force_without_a_name_is_refused_on_the_command_line(monkeypatch, capsys):
    from soca_fm.api import dashboards as files

    monkeypatch.setattr("sys.argv", ["dashboards", "sync", "--force"])
    monkeypatch.setattr(files.db, "connect", lambda: pytest.fail("it must not reach the database"))
    with pytest.raises(SystemExit):
        files.main()
    assert "--only" in capsys.readouterr().err


def test_a_file_names_its_series_by_key(twin, tmp_path):  # noqa: F811
    from soca_fm.api import dashboards as files

    with twin.connect() as conn:
        number, key = conn.execute("SELECT series_id, key FROM series ORDER BY series_id DESC LIMIT 1").fetchone()
        document = {k: v for k, v in body().items() if k != "version"}
        document["spec"]["widgets"]["w2"] = {"type": "stat", "series_key": key}
        (tmp_path / "one.json").write_text(json.dumps(document), encoding="utf-8")
        document["spec"]["widgets"]["w2"] = {"type": "stat", "series_key": "no:such"}
        (tmp_path / "two.json").write_text(json.dumps(document), encoding="utf-8")
        assert files.sync(conn, tmp_path) == {"one": "made", "two": "series missing, left"}
        made = queries.dashboard(conn, Access.system(), "one")
        assert made["spec"]["widgets"]["w2"] == {"type": "stat", "series": number}


@pytest.mark.parametrize(
    ("kind", "source"), [("buoy", "nib_buoy"), ("radiation", "radioaktivnost"), ("power_grid", "eles_slovenija")]
)
def test_what_is_closed_is_only_on_dashboards_that_are_not_public(kind, source):
    """No licence is stated for the buoy Vida and for the network of radiation: both are for people who were given the source."""
    from soca_fm.api import dashboards as files
    from soca_fm.registry.sources import ACCESS

    assert ACCESS[source][0] == "restricted"
    documents = [files.read(p) for p in files.FOLDER.glob("*.json")]
    shown = [d for d in documents if any(w.type == kind for w in d.spec.widgets.values())]
    assert shown and all(d.access_class != "public" for d in shown)


def _asks(widget, quantity):
    """The addresses a widget takes its data from. A new type has to be added here before it is on a public dashboard."""
    code = quantity if widget.get("quantity") == "$quantity" else widget.get("quantity")
    return {
        "map": [f"/latest?quantity={code}"],
        "ranking": [f"/latest?quantity={code}"],
        "timeseries": [f"/series/{widget.get('series')}/chart"],
        "heat_calendar": [f"/series/{widget.get('series')}/chart?days=365"],
        "stat": [f"/series/latest?id={widget.get('series')}"],
        "official_warnings": ["/events?format=geojson&type=warning_flood&type=warning_wind"],
        "indicator": [f"/indicators/{widget.get('code')}"],
        "lake": ["/lakes/cerknica/history"],
        "snow": [f"/series/days?key={SNOW}sneg_skupni&key={SNOW}sneg_novi&key={SNOW}t2m_klima"],
        "burja": ["/burja/storms"],
        "basin": ["/basin/winters", "/basin/winter?year=2023"],
        "property_market": ["/property"],
        "sun_price": ["/sun-price/day?date=2026-05-01", "/sun-price/years", "/sun-price/sun"],
        "battery": ["/battery", "/battery/days?hours=2&grid=lv"],
        "network_charge": ["/network-charge"],
        "river_bed": [
            "/series/days?"
            + "&".join(f"key={MURA}{g}:{q}:daily" for g in (1070, 1060) for q in ("water_level_cm", "discharge_m3s"))
        ],
        "river_town": [
            "/series/days?"
            + "&".join(f"key=arso:hydro:surface:7160:water_level_cm:{k}" for k in ("daily", "hourly", "live"))
        ],
        "source_arrivals": ["/arrivals"],
        "training_data": ["/training-data"],
        "text": [],
    }[widget["type"]]


def test_a_public_dashboard_holds_nothing_from_a_source_that_is_not_public(app, twin, people, monkeypatch):  # noqa: F811
    """Plan 16's check, over what the widgets of every public file ask for, as somebody who is not logged in."""
    from soca_fm import battery
    from soca_fm.api import dashboards as files
    from soca_fm.infra import cerknica

    documents = {p: json.loads(p.read_text(encoding="utf-8")) for p in files.FOLDER.glob("*.json")}
    public = {p: d for p, d in documents.items() if d["access_class"] == "public"}
    assert public
    with twin.connect() as conn:
        opened = conn.execute(
            "SELECT source_id FROM source WHERE access_class = 'public' ORDER BY 1 LIMIT 1"
        ).fetchone()[0]
        closed = conn.execute(
            "SELECT source_id FROM source WHERE access_class <> 'public' ORDER BY 1 LIMIT 1"
        ).fetchone()[0]
        place = conn.execute(
            "SELECT entity_id FROM entity WHERE access_class = 'public' ORDER BY 1 LIMIT 1"
        ).fetchone()[0]
        for kind in ("warning_flood", "warning_wind"):
            conn.execute("INSERT INTO event_type (code, name_en) VALUES (%s, %s) ON CONFLICT DO NOTHING", [kind, kind])
        conn.execute(
            "INSERT INTO event (type, source_id, ext_id, t_start, geom, access_class) VALUES ('warning_wind', %s, "
            "'SECRET-warning', now(), ST_SetSRID(ST_MakePoint(14.5, 46.05), 4326), 'restricted')",
            [closed],
        )
        for key, access, value in (("daily", "public", 300), ("live", "restricted", 987654)):  # the level of the lake
            conn.execute(
                "WITH s AS (INSERT INTO series (key, source_id, entity_id, access_class) VALUES (%s, %s, %s, %s) RETURNING series_id) "
                "INSERT INTO obs (series_id, ts, value) SELECT series_id, now() - interval '1 day', %s FROM s",
                [cerknica.LEVEL + cerknica.FROM[key][0][0], opened, place, access, value],
            )
        for part, access, value in (("sneg_skupni", "public", 55), ("sneg_novi", "restricted", 987654)):  # Kredarica
            conn.execute(
                "WITH s AS (INSERT INTO series (key, source_id, entity_id, access_class) VALUES (%s, %s, %s, %s) RETURNING series_id) "
                "INSERT INTO obs (series_id, ts, value) SELECT series_id, now() - interval '1 day', %s FROM s",
                [SNOW + part, opened, place, access, value],
            )
        for part, access, value in (
            ("1070:water_level_cm", "public", 139),
            ("1070:discharge_m3s", "restricted", 987654),
        ):
            conn.execute(
                "WITH s AS (INSERT INTO series (key, source_id, entity_id, access_class) VALUES (%s, %s, %s, %s) RETURNING series_id) "
                "INSERT INTO obs (series_id, ts, value) SELECT series_id, now() - interval '1 day', %s FROM s",
                [f"{MURA}{part}:daily", opened, place, access, value],
            )
        for part, access, value in (("daily", "public", 113), ("hourly", "restricted", 987654)):  # the Krka
            conn.execute(
                "WITH s AS (INSERT INTO series (key, source_id, entity_id, access_class) VALUES (%s, %s, %s, %s) RETURNING series_id) "
                "INSERT INTO obs (series_id, ts, value) SELECT series_id, now() - interval '1 day', %s FROM s",
                [f"arso:hydro:surface:7160:water_level_cm:{part}", opened, place, access, value],
            )
        conn.execute(  # the battery: its answer is stored, and shown to whom the price it comes from is
            "INSERT INTO series (key, source_id, entity_id, access_class) VALUES (%s, %s, %s, 'public')",
            [battery.PRICE, opened, place],
        )
        about = {
            "first_day": "2026-01-01",
            "last_day": "2026-12-31",
            "days": 0,
            "missing": [],
            "whole_year": False,
            "cases": [],
        }
        rules = {"rules": "2024", "rules_since": "2024-10-01", "prices_of": 2026}
        assumed = {"round_trip": 0.88, "cycles_a_day": 2, "smallest_power": 0.15, "smallest_kw": 8.6, "fee": 11}
        for part, stored in (("about", {**about, **rules, "battery": assumed}), ("days:lv:2", [])):
            conn.execute("INSERT INTO battery_result (part, body) VALUES (%s, %s)", [part, json.dumps(stored)])
        for document in public.values():
            spec = document["spec"]
            for widget in spec["widgets"].values():
                if key := widget.get("series_key"):
                    conn.execute(
                        "INSERT INTO series (key, source_id, entity_id, access_class) VALUES (%s, %s, %s, 'public') "
                        "ON CONFLICT (key) DO NOTHING",
                        [key, opened, place],
                    )
                code = (
                    spec["filters"].get("quantity") if widget.get("quantity") == "$quantity" else widget.get("quantity")
                )
                if code:  # a value of the same quantity that is nobody's to see
                    conn.execute(
                        "INSERT INTO quantity (code, name_en, unit) VALUES (%s, %s, '1') ON CONFLICT DO NOTHING",
                        [code, code],
                    )
                    number = conn.execute(
                        "INSERT INTO series (key, source_id, entity_id, quantity_id, access_class) SELECT %s, %s, %s, quantity_id, "
                        "'restricted' FROM quantity WHERE code = %s ON CONFLICT (key) DO UPDATE SET key = excluded.key RETURNING series_id",
                        [f"SECRET:{code}", closed, place, code],
                    ).fetchone()[0]
                    conn.execute(
                        "INSERT INTO series_latest (series_id, ts, value) VALUES (%s, now(), 987654) ON CONFLICT DO NOTHING",
                        [number],
                    )
        conn.commit()
        done = files.sync(conn)
        conn.commit()
        assert {done[p.stem] for p in public} == {"made"}
        names = {r[0] for r in conn.execute("SELECT name FROM source WHERE access_class = 'public'")}
    # all the pages at once, which no single visitor opens; the limit itself has its test in test_api.py
    monkeypatch.setattr(people["nobody"].app.state, "anonymous_per_minute", 10_000)
    asked = 0
    for path in public:
        shown = people["nobody"].get(f"{V1}/dashboards/{path.stem}").json()["spec"]
        for widget in shown["widgets"].values():
            for address in _asks(widget, shown["filters"].get("quantity")):
                answer = people["nobody"].get(V1 + address)
                assert answer.status_code == 200, (address, answer.text)
                assert "SECRET" not in answer.text and "987654" not in answer.text, address
                body = answer.json()
                credits = body.get("attribution") or body.get("data", {}).get("attribution") or []
                assert {c["source"] for c in credits} <= names, address
                asked += 1
    assert asked >= 5


def test_a_dashboard_for_everybody_may_not_name_a_series_that_is_not(twin, people, tmp_path):  # noqa: F811
    from soca_fm.api import dashboards as files

    def with_series(number, access_class="public"):
        document = body(access_class=access_class)
        document["spec"]["widgets"]["w2"] = {"type": "stat", "series": number}
        return document

    with twin.connect() as conn:
        opened = conn.execute(
            "SELECT s.series_id FROM series s JOIN source so USING (source_id) WHERE s.access_class = 'public' "
            "AND so.access_class = 'public' ORDER BY 1 LIMIT 1"
        ).fetchone()[0]
        closed, key = conn.execute(
            "SELECT series_id, key FROM series WHERE access_class <> 'public' ORDER BY 1 LIMIT 1"
        ).fetchone()
        assert queries.hidden_from(conn, Access(), [opened, closed, 999999]) == [closed, 999999]
        conn.execute(
            "UPDATE source SET access_class = 'restricted' WHERE source_id = (SELECT source_id FROM series WHERE series_id = %s)",
            [opened],
        )
        assert queries.hidden_from(conn, Access(), [opened]) == [opened]  # a public series of a source that is not
        conn.rollback()
        document = {k: v for k, v in with_series(1).items() if k != "version"}
        document["spec"]["widgets"]["w2"] = {"type": "stat", "series_key": key}
        (tmp_path / "all.json").write_text(json.dumps(document), encoding="utf-8")
        assert files.sync(conn, tmp_path) == {"all": "not public, left"}
    url = V1 + "/dashboards/all"
    assert people["admin"].put(url, json=with_series(closed)).status_code == 422
    assert people["admin"].put(url, json=with_series(opened)).status_code == 200
    assert people["admin"].put(V1 + "/dashboards/some", json=with_series(closed, "internal")).status_code == 200
