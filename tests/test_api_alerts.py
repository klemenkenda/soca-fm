"""The API of alerts (plan 11, part E): who sees which alert, acknowledging, thresholds, CAP."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")
xmlschema = pytest.importorskip("xmlschema")

from fastapi.testclient import TestClient  # noqa: E402
from test_api import V1, app, insider, twin  # noqa: E402, F401  (fixtures)

from soca_fm.api import models  # noqa: E402
from soca_fm.rules import cap, table  # noqa: E402

CAP_XSD = Path(__file__).parent / "fixtures" / "cap" / "CAP-v1.2.xsd"
NS = {"cap": cap.NS}
PUBLIC_PM10 = 13  # eea_aq:S1:pm10, made official below
INTERNAL = 25  # a smart meter: only who holds a grant on sunseed sees it
TWINS_OWN = "High temperature"  # the small twin's own alert, on a public series


@pytest.fixture
def alerts(twin):  # noqa: F811
    """Six alerts: a public hazard, its higher step, an ended one, a hazard on a hidden series, a data and a system alert."""
    with twin.connect() as conn:
        table.sync(conn)
        conn.execute("UPDATE series SET official = true WHERE series_id = %s", [PUBLIC_PM10])
        rule = dict(conn.execute("SELECT code, rule_id FROM rule").fetchall())

        def add(code, cls, level, series, entity, title, state="open", closed=None, evidence=None, subject=None):
            return conn.execute(
                "INSERT INTO alert (rule_id, class, level, series_id, entity_id, subject, state, opened_at, closed_at, "
                "peak_value, last_value, last_ts, evidence, title) VALUES "
                "(%s, %s, %s, %s, %s, %s, %s, %s, %s, 61, 58, '2026-12-16T12:00Z', %s, %s) RETURNING alert_id",
                [rule[code], cls, level, series, entity, subject or f"series:{series}", state, "2026-12-16T09:00Z",
                 closed, json.dumps({"threshold": 50, **(evidence or {})}), title],
            ).fetchone()[0]  # fmt: skip

        ids = {}
        ids["warning"] = add(
            "pm10_1d_warning", "hazard", "warning", PUBLIC_PM10, 1, "S1: PM10 above the information threshold"
        )
        ids["alarm"] = add("pm10_1d_alarm", "hazard", "alarm", PUBLIC_PM10, 1, "S1: PM10 above the alert threshold",
                           evidence={"threshold": 100, "escalated_from": ids["warning"]})  # fmt: skip
        ids["ended"] = add("pm10_1d_warning", "hazard", "warning", 14, 2, "S2: PM10 above the information threshold",
                           state="closed", closed="2026-12-16T20:00Z")  # fmt: skip
        ids["internal"] = add("pm10_1d_warning", "hazard", "warning", INTERNAL, 9, "SECRET-alert-internal")
        ids["values"] = add("range", "values", "warning", 1, 1, "SECRET-alert-values")
        ids["silent"] = add("stale", "data", "warning", 1, 1, "SECRET-alert-silent")
        ids["system"] = add(
            "scheduler_alarm", "system", "alarm", None, None, "SECRET-alert-system", subject="scheduler:disk"
        )
    return ids


def titles(r):
    assert r.status_code == 200, r.text
    return {a["title"] for a in r.json()["items"]}


def test_everybody_sees_the_hazards_of_what_they_may_see(app, alerts):  # noqa: F811
    anybody = TestClient(app)
    seen = titles(anybody.get(V1 + "/alerts"))
    assert seen == {"S1: PM10 above the information threshold", "S1: PM10 above the alert threshold", TWINS_OWN}
    assert "S2: PM10 above the information threshold" in titles(anybody.get(V1 + "/alerts", params={"state": "all"}))
    assert titles(anybody.get(V1 + "/alerts", params={"class": "system"})) == set()  # asked, and not given
    item = anybody.get(V1 + "/alerts", params={"min_level": "alarm"}).json()["items"][0]
    assert item["level"] == "alarm" and item["threshold"] == 100 and item["label"] == "alert threshold"
    sl = anybody.get(V1 + "/alerts", params={"min_level": "alarm", "lang": "sl"}).json()["items"][0]
    assert sl["label"] != "alert threshold"
    # the title in Slovenian too, from the place, the quantity's Slovenian name and the label; no English text
    names = {q["code"]: q["name"] for q in anybody.get(V1 + "/quantities", params={"lang": "sl"}).json()["items"]}
    assert sl["title"] == f"{item['place']}: {names['pm10']}: {sl['label']}" and sl["text"] is None
    assert item["class"] == "hazard" and item["quantity"] == "pm10" and item["place"] and item["lon"] is not None
    for hidden in ("internal", "values", "silent", "system"):
        assert anybody.get(V1 + f"/alerts/{alerts[hidden]}").status_code == 404, hidden
    assert anybody.get(V1 + f"/alerts/{alerts['warning']}").json()["evidence"]["threshold"] == 50


def test_operators_see_system_and_data_alerts_and_nobody_shares_their_answers(app, alerts, insider):  # noqa: F811
    operator = TestClient(app, headers={"Authorization": "Bearer ops"})
    r = operator.get(V1 + "/alerts")
    assert r.headers["cache-control"] == "no-store"
    assert {"SECRET-alert-values", "SECRET-alert-silent", "SECRET-alert-system"} <= titles(
        r
    ) and "SECRET-alert-internal" not in titles(r)
    assert titles(insider.get(V1 + "/alerts", params={"class": "hazard"})) >= {"SECRET-alert-internal"}  # the grant
    assert "SECRET-alert-system" not in titles(insider.get(V1 + "/alerts"))  # a grant on data is not the scope ops
    assert "SECRET" not in TestClient(app).get(V1 + "/alerts").text  # after the operator: nothing of theirs came back


def test_paging_goes_through_every_alert_once(app, alerts):  # noqa: F811
    anybody, seen, cursor = TestClient(app), [], None
    while True:
        page = anybody.get(
            V1 + "/alerts", params={"state": "all", "limit": 1, **({"cursor": cursor} if cursor else {})}
        ).json()
        seen += [a["alert_id"] for a in page["items"]]
        cursor = page["next"]
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == 4 and {alerts["warning"], alerts["alarm"], alerts["ended"]} < set(seen)
    assert anybody.get(V1 + "/alerts", params={"cursor": "nonsense"}).status_code == 400


def test_an_operator_acknowledges_once(app, alerts, insider):  # noqa: F811
    url = V1 + f"/alerts/{alerts['alarm']}/ack"
    assert TestClient(app).post(url, json={}).status_code == 401
    assert insider.post(url, json={}).status_code == 403  # sees the meters, may not operate
    operator = TestClient(app, headers={"Authorization": "Bearer ops"})
    assert operator.post(url, json={"note": "on it"}).status_code == 403  # a session without the header of our page
    csrf = {"x-requested-with": "soca"}
    r = operator.post(url, json={"note": "on it"}, headers=csrf)
    assert r.status_code == 200 and r.json()["state"] == "acknowledged" and r.json()["acknowledged_at"]
    assert operator.post(url, json={}, headers=csrf).status_code == 409
    assert operator.post(V1 + f"/alerts/{alerts['internal']}/ack", json={}, headers=csrf).status_code == 404
    assert operator.post(V1 + "/alerts/999999/ack", json={}, headers=csrf).status_code == 404
    assert (
        TestClient(app).get(V1 + "/alerts", params={"min_level": "alarm"}).json()["items"][0]["state"] == "acknowledged"
    )


def test_a_series_lists_its_thresholds_in_both_languages(app, alerts):  # noqa: F811
    anybody = TestClient(app)
    r = anybody.get(V1 + f"/series/{PUBLIC_PM10}/rules")
    assert r.status_code == 200, r.text
    by = {i["rule"]: i for i in r.json()["items"]}
    assert by["pm10_1d_warning"]["value"] == 90 and by["pm10_1d_warning"]["compared"] == "the mean of a day"
    assert by["pm10_1d_alarm"]["compared"] == "the mean of a day, 3 periods on end"
    assert by["pm10_1d_warning"]["alerts"] and by["pm10_1d_warning"]["unit"] == "ug/m3"
    assert not all(i["alerts"] for i in by.values())  # the limit of level info is a line, not an alert
    sl = {i["rule"]: i for i in anybody.get(V1 + f"/series/{PUBLIC_PM10}/rules", params={"lang": "sl"}).json()["items"]}
    assert sl["pm10_1d_warning"]["compared"] == "dnevno povprečje"
    unofficial = anybody.get(V1 + "/series/14/rules").json()["items"]  # the same lines; none of them alerts
    assert {i["rule"] for i in unofficial} == set(by) and not any(i["alerts"] for i in unofficial)
    assert anybody.get(V1 + f"/series/{INTERNAL}/rules").status_code == 404


def _cap(client, alert_id):
    r = client.get(V1 + f"/cap/{alert_id}")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith(cap.MEDIA_TYPE)
    xmlschema.XMLSchema(CAP_XSD).validate(r.content)  # raises when the message breaks the standard
    return ET.fromstring(r.content)


def test_cap_messages_follow_the_standard(app, alerts, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SOCA_FM_SITE_URL", "https://twin.example.org")
    monkeypatch.setenv("SOCA_FM_RULES_OUTBOUND", "")
    anybody = TestClient(app)
    first = _cap(anybody, alerts["warning"])
    assert (
        first.findtext("cap:status", namespaces=NS) == "Test"
        and first.findtext("cap:msgType", namespaces=NS) == "Alert"
    )
    assert first.findtext("cap:sender", namespaces=NS) == "twin.example.org"
    infos = first.findall("cap:info", NS)
    assert [i.findtext("cap:language", namespaces=NS) for i in infos] == ["sl-SI", "en-US"]
    assert infos[1].findtext("cap:severity", namespaces=NS) == "Moderate"
    assert infos[1].findtext("cap:web", namespaces=NS) == f"https://twin.example.org/alerts/{alerts['warning']}"
    assert infos[1].find("cap:area/cap:circle", NS).text.endswith(" 5")
    higher = _cap(anybody, alerts["alarm"])
    assert higher.findtext("cap:msgType", namespaces=NS) == "Update"
    assert f".alert.{alerts['warning']}.alert," in higher.findtext("cap:references", namespaces=NS)
    ended = _cap(anybody, alerts["ended"])
    assert ended.findtext("cap:msgType", namespaces=NS) == "Cancel"
    assert ended.find("cap:info", NS).findtext("cap:urgency", namespaces=NS) == "Past"
    for not_cap in ("values", "silent", "system", "internal"):
        assert anybody.get(V1 + f"/cap/{alerts[not_cap]}").status_code == 404, not_cap


def test_cap_is_actual_once_outbound_is_approved():
    import datetime as dt

    t = dt.datetime(2026, 12, 16, 9, tzinfo=dt.UTC)
    a = {"alert_id": 1, "class": "hazard", "level": "alarm", "state": "open", "opened_at": t, "closed_at": None,
         "evidence": {"threshold": 500}, "label_en": "alarm level", "label_sl": "alarmna raven", "quantity": "dose_rate",
         "quantity_en": "Dose rate", "unit": "nSv/h", "place": None, "lat": None, "lon": None}  # fmt: skip
    doc = cap.message(a, {"sl": ("naslov", "besedilo"), "en": ("headline", "text")}, "", actual=True)
    xmlschema.XMLSchema(CAP_XSD).validate(doc)
    root = ET.fromstring(doc)
    assert root.findtext("cap:status", namespaces=NS) == "Actual" and root.find("cap:note", NS) is None
    assert root.findtext("cap:sender", namespaces=NS) == "soca-dt.invalid"  # no site: a name that says so
    assert root.findtext("cap:sent", namespaces=NS) == "2026-12-16T10:00:00+01:00"  # local, with its offset, no Z
    info = root.find("cap:info", NS)
    assert (
        info.findtext("cap:category", namespaces=NS) == "CBRNE"
        and info.findtext("cap:urgency", namespaces=NS) == "Immediate"
    )
    assert info.findtext("cap:area/cap:areaDesc", namespaces=NS) == "Slovenia"


def test_warnings_from_forecasts_have_their_own_address(app, alerts, twin):  # noqa: F811
    """They have not happened: the list of alerts, and who counts it, leaves them out."""
    said = {
        "threshold": 50,
        "expected": {"rule": "x", "label_en": "daily limit", "label_sl": "dnevna meja", "from": "2026-12-22T00:00:00+00:00",
                     "peak": 61.5, "peak_ts": "2026-12-22T09:00:00+00:00", "probability": 0.62,
                     "issued": "2026-12-21T12:20:00+00:00", "model": "chronos2", "group": "air", "skill": 0.3},
    }  # fmt: skip
    with twin.connect() as conn:
        rule = conn.execute("SELECT rule_id FROM rule WHERE code = 'forecast_threshold'").fetchone()[0]
        made = conn.execute(
            "INSERT INTO alert (rule_id, class, level, series_id, entity_id, subject, opened_at, title, evidence) "
            "SELECT %s, class, 'warning', series_id, entity_id, subject, opened_at, title || ' (forecast)', %s FROM alert "
            "WHERE alert_id = ANY(%s) RETURNING alert_id, title",
            [rule, json.dumps(said), [alerts["warning"], alerts["internal"]]],
        ).fetchall()
    assert len(made) == 2
    app.state.cache.clear()
    anybody = TestClient(app)
    assert not any("forecast" in t for t in titles(anybody.get(V1 + "/alerts", params={"state": "all"})))
    (one,) = models.AlertPage.model_validate(
        anybody.get(V1 + "/forecasts/warnings").json()
    ).items  # not the hidden series'
    assert one.kind == "forecast_exceedance" and one.expected.probability == 0.62 and one.label == "daily limit"
    assert one.expected.from_.isoformat() == "2026-12-22T00:00:00+00:00"
    assert anybody.get(V1 + f"/cap/{one.alert_id}").status_code == 404


@pytest.fixture
def land(twin, alerts):  # noqa: F811
    """A region with two municipalities: "West" around place 1, "East" around place 2, which gets an open alert."""
    with twin.connect() as conn:
        conn.execute(
            "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('statistical_region', 'r', 'r', 'polygon'), "
            "('municipality', 'm', 'm', 'polygon') ON CONFLICT DO NOTHING"
        )
        x1, y1 = conn.execute("SELECT ST_X(geom), ST_Y(geom) FROM entity WHERE entity_id = 1").fetchone()

        def add(kind, name, parent, box, access="public"):
            return conn.execute(
                "INSERT INTO entity (type, name, parent_id, geom, access_class) "
                "VALUES (%s, %s, %s, ST_MakeEnvelope(%s, %s, %s, %s, 4326), %s) RETURNING entity_id",
                [kind, name, parent, *box, access],
            ).fetchone()[0]

        region = add("statistical_region", "Region", None, (x1 - 0.2, y1 - 0.1, x1 + 0.2, y1 + 0.1))
        west = add("municipality", "West", region, (x1 - 0.1, y1 - 0.1, x1 + 0.1, y1 + 0.1))
        east = add("municipality", "East", region, (x1 + 0.1, y1 - 0.1, x1 + 0.2, y1 + 0.1))
        conn.execute(
            "UPDATE entity SET geom = ST_SetSRID(ST_MakePoint(%s, %s), 4326) WHERE entity_id = 2", [x1 + 0.15, y1]
        )
        conn.execute("UPDATE alert SET state = 'open', closed_at = NULL WHERE alert_id = %s", [alerts["ended"]])
    return {"region": region, "west": west, "east": east}


def _areas(client, **params):
    r = client.get(V1 + "/alerts/areas", params=params)
    assert r.status_code == 200, r.text
    page = models.AlertAreas.model_validate(r.json())
    return {(i.quantity, i.area): i for i in page.items}


def test_open_hazards_are_grouped_by_quantity_and_area(app, alerts, land, insider):  # noqa: F811
    anybody = TestClient(app)
    pm10 = _areas(anybody)[("pm10", "Region")]
    assert pm10.area_id == land["region"] and pm10.level == "alarm"
    assert pm10.places == 2 and len(pm10.alerts) == 3  # a place with two steps of the ladder counts once
    by = _areas(anybody, by="municipality")
    assert by[("pm10", "West")].places == 1 and by[("pm10", "East")].level == "warning"
    assert set(_areas(anybody, by="municipality", min_level="alarm")) == {("pm10", "West")}
    every = [a.alert_id for i in _areas(anybody).values() for a in i.alerts]
    assert len(every) == len(set(every)) == len(anybody.get(V1 + "/alerts").json()["items"])  # none lost or doubled
    # the list's own rules: nothing hidden, and no data or system alerts even for operators
    assert "SECRET" not in anybody.get(V1 + "/alerts/areas").text
    assert "SECRET-alert-internal" in insider.get(V1 + "/alerts/areas").text
    operator = TestClient(app, headers={"Authorization": "Bearer ops"}).get(V1 + "/alerts/areas")
    assert operator.headers["cache-control"] == "no-store" and "SECRET" not in operator.text


def test_a_place_outside_every_municipality_is_a_group_without_an_area(app, alerts):  # noqa: F811
    (pm10,) = [i for (q, _), i in _areas(TestClient(app)).items() if q == "pm10"]
    assert pm10.area is None and pm10.area_id is None and pm10.places == 1


def test_cap_has_the_outline_of_the_municipality(app, alerts, land):  # noqa: F811
    root = _cap(TestClient(app), alerts["warning"])
    sl, en = root.findall("cap:info/cap:area", NS)
    assert sl.findtext("cap:areaDesc", namespaces=NS).endswith(", občina West")
    assert en.findtext("cap:areaDesc", namespaces=NS).endswith(", municipality of West")
    assert en.find("cap:circle", NS) is None
    points = en.findtext("cap:polygon", namespaces=NS).split()
    assert len(points) == 5 and points[0] == points[-1]  # closed
    lat, lon = map(float, points[0].split(","))
    assert 40 < lat < 50 and 10 < lon < 20  # latitude first
