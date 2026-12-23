"""The dashboard on natural radiation (D-155): its values and rules are for users with a grant only. All values invented."""

import datetime as dt
import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from test_api import V1, ok, twin  # noqa: F401  (fixtures)

from soca_fm import radiation
from soca_fm.api import deps, models
from soca_fm.api.access import Access
from soca_fm.api.app import create_app

PARTS = {
    "rain": models.RadiationRain,
    "snow": models.RadiationSnow,
    "nights": models.RadiationNights,
    "stations": models.RadiationStations,
    "rules": models.RadiationRules,
}
LJUBLJANA, RATECE, KREDARICA = 109770, 109775, 109765


@pytest.fixture
def network(twin):  # noqa: F811
    """Three stations of the network, restricted, and ARSO beside them, public. Gives the network's source id."""
    with twin.connect() as conn:

        def source(name, access):
            return conn.execute(
                "INSERT INTO source (name, title, domain, access_class) VALUES (%s, %s, 'environment', %s) "
                "ON CONFLICT (name) DO UPDATE SET access_class = excluded.access_class RETURNING source_id",
                [name, name, access],
            ).fetchone()[0]

        def series(key, src, entity, variable, access):
            return conn.execute(
                "INSERT INTO series (key, source_id, entity_id, variable, access_class) VALUES (%s, %s, %s, %s, %s) RETURNING series_id",
                [key, src, entity, variable, access],
            ).fetchone()[0]

        def fill(number, start, end, step, value):
            conn.execute(
                "INSERT INTO obs (series_id, ts, value) SELECT %s, t, %s FROM generate_series(%s::timestamptz, %s, %s::interval) t",
                [number, value, start, end, step],
            )

        closed, opened = source(radiation.SOURCE, "restricted"), source("arso_meteo", "public")
        conn.execute(
            "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('monitoring_station', 'x', 'x', 'point') ON CONFLICT DO NOTHING"
        )
        for entity, name, lon in (
            (LJUBLJANA, "Ljubljana (Bežigrad)", 14.51),
            (RATECE, "Rateče", 13.71),
            (KREDARICA, "Kredarica", 13.85),
        ):
            conn.execute(
                "INSERT INTO entity (entity_id, type, name, geom, access_class) OVERRIDING SYSTEM VALUE "
                "VALUES (%s, 'monitoring_station', %s, ST_SetSRID(ST_MakePoint(%s, 46.2), 4326), 'public')",
                [entity, name, lon],
            )
            dose = series(f"radioaktivnost:{entity}:DoseRate", closed, entity, "DoseRate", "restricted")
            fill(dose, "2026-08-01T00:00Z", "2026-09-18T00:00Z", "30 min", 987)
            fill(dose, "2026-06-20T11:00Z", "2026-06-20T16:59Z", "10 min", 987)
            fill(dose, "2022-12-01T00:00Z", "2022-12-01T23:59Z", "1 h", 654)
        gauge = series("arso:meteo:halfhourly:1828:padavine", opened, LJUBLJANA, "padavine", "public")
        fill(gauge, "2026-06-20T17:00Z", "2026-06-20T17:00Z", "1 h", 21.2)
        wind = series("arso:meteo:halfhourly:1820:veter_hitrost", opened, KREDARICA, "veter_hitrost", "public")
        fill(wind, "2026-10-01T10:30Z", "2026-10-01T10:30Z", "1 h", 7.5)
        depth = series("arso:meteo:daily:1899:sneg_skupni", opened, RATECE, "sneg_skupni", "public")
        fill(depth, "2022-12-01T00:00Z", "2022-12-01T00:00Z", "1 d", 40)
        conn.commit()
    return closed


def as_(monkeypatch, access):
    monkeypatch.setattr(deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: access)
    return TestClient(create_app(listen=False), headers={"Authorization": "Bearer x"})


@pytest.mark.parametrize("who", ["nobody", "without a grant", "with a grant on another source"])
def test_who_has_no_grant_sees_no_number(network, monkeypatch, who):
    access = {
        "nobody": Access(),
        "without a grant": Access(user_id=1, login="a", role="operator", via="session"),
        "with a grant on another source": Access(
            user_id=2, role="operator", via="session", restricted_sources=frozenset({network + 1})
        ),
    }[who]
    client = as_(monkeypatch, access)
    for part, model in PARTS.items():
        body = ok(client.get(f"{V1}/radiation/{part}"), model)
        assert body.pop("allowed") is False
        assert not any(body.values()), (part, body)  # no station, no rule, no credit


def test_who_has_a_grant_sees_all(network, monkeypatch):
    client = as_(monkeypatch, Access(user_id=3, role="viewer", via="session", restricted_sources=frozenset({network})))
    got = {part: ok(client.get(f"{V1}/radiation/{part}"), model) for part, model in PARTS.items()}
    assert all(
        body["allowed"] and radiation.SOURCE in {c["source"] for c in body["attribution"]} for body in got.values()
    )
    (case,) = got["rain"]["cases"]
    # ARSO labels a half hour by its end: what it calls 17:00 fell from 16:30 on
    assert (case["start"], case["rain"][11], case["rain"][12]) == ("2026-06-20T11:00:00Z", 21.2, None)
    assert case["dose"][:2] == [987, 987] and case["usual"]["middle"] == 987 and case["factor"] == 13
    winter = next(w for w in got["snow"]["winters"] if w["year"] == 2022 and w["name"] == "Rateče")
    day = (dt.date(2022, 12, 1) - dt.date.fromisoformat(winter["first"])).days
    assert (winter["dose"][day], winter["depth"][day], winter["dose"][day + 1]) == (654, 40, None)
    assert [(s["name"], s["elevation_m"]) for s in got["stations"]["stations"]] == [
        ("Rateče", 864), ("Kredarica", 2513), ("Ljubljana (Bežigrad)", 299)]  # fmt: skip
    (peak,) = got["nights"]["places"]
    assert (peak["name"], peak["wind"][:2]) == ("Kredarica", [7.5, None])
    places = {p["name"]: p for p in got["rules"]["places"]}
    assert places["Rateče"]["still"] is None and len(places["Ljubljana (Bežigrad)"]["still"]) == 24
    assert [c["up_to_h"] for c in got["rules"]["courses"]] == [1, 2.5, 5, 10]


def test_the_page_itself_is_closed(network, twin, monkeypatch):  # noqa: F811
    """Without the class for restricted things it is neither listed nor opened; the grant alone decides on the values."""
    from soca_fm.api import dashboards as files

    with twin.connect() as conn:
        files.sync(conn)
        conn.commit()
    inside, grant = frozenset({"public", "restricted"}), frozenset({network})
    for access, page, values in (
        (Access(), False, False),
        (Access(user_id=1, role="viewer", via="session"), False, False),
        (Access(user_id=2, role="viewer", via="session", restricted_sources=grant), False, True),
        (Access(user_id=3, role="viewer", via="session", classes=inside, restricted_sources=frozenset({network + 1})), True, False),
        (Access(user_id=4, role="viewer", via="session", classes=inside, restricted_sources=grant), True, True),
    ):  # fmt: skip
        client = as_(monkeypatch, access)
        listed = {d["slug"] for d in client.get(f"{V1}/dashboards").json()["items"]}
        assert ("radioactivity" in listed) is page
        assert client.get(f"{V1}/dashboards/radioactivity").status_code == (200 if page else 404)
        assert client.get(f"{V1}/radiation/rules").json()["allowed"] is values


def test_an_answer_for_one_is_not_given_to_another(network, monkeypatch):
    app = create_app(listen=False)
    granted = Access(user_id=3, role="viewer", via="session", restricted_sources=frozenset({network}))
    for access, sees in ((granted, True), (Access(), False), (granted, True)):
        monkeypatch.setattr(deps, "resolve", lambda conn, access=access, **_: access)
        body = TestClient(app, headers={"Authorization": "Bearer x"}).get(f"{V1}/radiation/stations").json()
        assert body["allowed"] is sees and ("987" in json.dumps(body)) is sees


def test_the_examples_hold_no_measured_value():
    """The repository is public and the source states no licence: stations, hours and our own rules, nothing else."""
    e = radiation.examples()
    assert set(e) == {"rain", "snow", "night", "front", "height", "rules"}
    allowed = {"entity", "name", "from", "to", "rain", "snow", "wind", "why", "winters", "shows", "stations"}
    for part in ("rain", "snow", "night", "front"):
        assert all(set(row) <= allowed for row in e[part]), part
