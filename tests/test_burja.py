"""The burja at Podnanos (D-150): what counts as one storm, and the course of one. All values invented."""

import datetime as dt

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from test_api import V1, ok, twin  # noqa: F401  (fixtures)

from soca_fm import burja
from soca_fm.api import models
from soca_fm.api.app import create_app

T0 = dt.datetime(2020, 1, 1, tzinfo=dt.UTC)
STEP = burja.STEP


def at(*steps, gust=25.0):
    return [(T0 + n * STEP, gust) for n in steps]


def test_a_storm_needs_six_readings_and_ends_after_six_quiet_hours():
    assert burja.group([]) == []
    assert burja.group(at(*range(5))) == []
    (one,) = burja.group(at(*range(6)))
    assert (one["hours"], one["readings"], one["start"]) == (1.0, 6, T0)
    # 36 steps are six hours: still the same storm; one step more, and there are two short ones
    assert [s["readings"] for s in burja.group(at(0, 1, 2, 38, 39, 40))] == [6]
    assert burja.group(at(0, 1, 2, 39, 40, 41)) == []


def test_the_strongest_gust_is_named_with_its_first_time():
    rows = at(0, 1, 2, 3, 4, 5)
    rows[2] = rows[4] = (rows[2][0], 41.44)
    rows[4] = (T0 + 4 * STEP, 41.44)
    (storm,) = burja.group(rows)
    assert (storm["gust"], storm["gust_at"]) == (41.4, T0 + 2 * STEP)


@pytest.fixture
def station(twin):  # noqa: F811
    """A week at Podnanos: one storm from the north-east, a gale from the south, and a hidden reading."""
    with twin.connect() as conn:
        source = conn.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES ('arso_meteo', 'x', 'environment', 'public') "
            "ON CONFLICT (name) DO UPDATE SET access_class = 'public' RETURNING source_id"
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('monitoring_station', 'x', 'x', 'point') ON CONFLICT DO NOTHING"
        )
        entity = conn.execute(
            "INSERT INTO entity (type, name, geom) VALUES ('monitoring_station', 'Podnanos', ST_SetSRID(ST_MakePoint(13.97, 45.8), 4326)) RETURNING entity_id"
        ).fetchone()[0]
        ids = {
            name: conn.execute(
                "INSERT INTO series (key, source_id, entity_id, variable, access_class) VALUES (%s, %s, %s, %s, 'public') RETURNING series_id",
                [burja.STATION + variable, source, entity, variable],
            ).fetchone()[0]
            for name, variable in burja.KEYS.items()
        }
        for n in range(7 * 144):
            blows, south = 300 <= n < 312, 600 <= n < 620
            row = {
                "mean": 15 if blows else 2,
                "gust": 30 if blows or south else 4,
                "direction": 65 if blows else 180,
                "temperature": 5,
            }
            for name, value in row.items():
                if name == "mean" and n == 305:
                    continue  # one reading is missing
                conn.execute(
                    "INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)", [ids[name], T0 + n * STEP, value]
                )
        conn.commit()
    return entity


def test_the_storms_and_the_course_of_one(station):
    client = TestClient(create_app(listen=False))
    body = ok(client.get(f"{V1}/burja/storms"), models.BurjaStorms)
    (storm,) = body["storms"]  # the gale from the south is no burja
    assert (storm["start"], storm["hours"], storm["gust"]) == ("2020-01-03T02:00:00Z", 2.0, 30)
    assert body["entity_id"] == station and body["usual"] == {"low": 4, "middle": 4, "high": 4}
    assert [c["source"] for c in body["attribution"]] == ["arso_meteo"]

    course = ok(client.get(f"{V1}/burja/storm", params={"start": storm["start"]}), models.BurjaCourse)
    assert course["first"] == "2020-01-02T20:00:00Z" and course["step_s"] == 600
    assert len({len(course[k]) for k in burja.KEYS}) == 1 and len(course["gust"]) == 36 + 12 + 36
    assert course["gust"][35:37] == [4, 30] and course["mean"][40:43] == [15, None, 15]


@pytest.mark.parametrize(
    ("start", "status"), [("2020-01-03T02:10:00Z", 404), ("2020-01-03T02:00:00", 422), ("yesterday", 422)]
)
def test_only_a_storm_has_a_course(station, start, status):
    client = TestClient(create_app(listen=False))
    assert client.get(f"{V1}/burja/storm", params={"start": start}).status_code == status


def test_without_the_station_there_is_no_storm(twin):  # noqa: F811
    client = TestClient(create_app(listen=False))
    body = ok(client.get(f"{V1}/burja/storms"), models.BurjaStorms)
    assert (body["storms"], body["usual"], body["rule"]["gust"]) == ([], None, 20)
    assert client.get(f"{V1}/burja/storm", params={"start": "2020-01-03T02:00:00Z"}).status_code == 404
