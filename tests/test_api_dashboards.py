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
        assert files.sync(conn, tmp_path, force=True) == {"flood": "changed"}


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
