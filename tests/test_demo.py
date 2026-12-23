"""The demonstration of a busy day (D-165): what is in it, who sees it, and that it writes nothing. All values invented."""

import datetime as dt

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from test_api import V1, app, client, insider, ok, twin  # noqa: E402, F401  (fixtures)

from soca_fm.api import models  # noqa: E402
from soca_fm.api.access import Access  # noqa: E402
from soca_fm.store.queries import demo as queries  # noqa: E402

URL = V1 + "/demo/days"
DAY = dt.date(2023, 8, 4)
TABLES = ("alert", "event", "notification", "job", "obs")


@pytest.fixture
def flood(twin, monkeypatch):  # noqa: F811
    """Source 4: 112 with ten interventions; source 5: the daily means of a river."""
    monkeypatch.setattr(queries, "_LEAST", 10)
    said = (dt.date(2023, 8, 5), 0.6, 120.0, 100.0)
    monkeypatch.setattr(
        queries, "WARNED", {DAY: (("d3", dt.date(2023, 8, 3), *said), ("d4", DAY, *said), ("gone", DAY, *said))}
    )
    with twin.connect() as conn:
        conn.execute("""
        INSERT INTO event_type (code, name_en, parent) VALUES ('intervention', 'Intervention', NULL), ('traffic_accident', 'Accident', NULL),
          ('intervention_natural', 'Natural disaster', 'intervention'), ('intervention_fire', 'Fire', 'intervention') ON CONFLICT DO NOTHING;
        INSERT INTO source (name, title, domain, publisher, attribution, access_class) VALUES
          ('sos112', '112', 'events', 'URSZR', 'URSZR', 'restricted'), ('arso_hydro', 'Rivers', 'hydro', 'ARSO', 'ARSO', 'public');
        INSERT INTO event (type, source_id, ext_id, t_start, entity_id, access_class)
          SELECT 'intervention_natural', 4, 'a' || i, '2023-08-04T00:05+02:00'::timestamptz + i * interval '1 minute', 7, 'restricted'
            FROM generate_series(1, 8) i;
        INSERT INTO event (type, source_id, ext_id, t_start, entity_id, access_class) VALUES
          ('intervention_fire', 4, 'b1', '2023-08-04T23:59+02:00', 7, 'restricted'),
          ('intervention_fire', 4, 'b2', '2023-08-04T12:00+02:00', NULL, 'restricted'),
          ('intervention_fire', 4, 'before', '2023-08-03T23:59+02:00', 7, 'restricted'),
          ('intervention_fire', 4, 'after', '2023-08-05T00:00+02:00', 7, 'restricted'),
          ('traffic_accident', 4, 'other', '2023-08-04T12:00+02:00', 7, 'restricted');
        UPDATE series SET meta = '{"high_water": [100, 200, 300]}' WHERE key IN ('arso_live:S3:q', 'arso_live:S4:q');
        INSERT INTO series (key, source_id, entity_id, quantity_id, unit, statistic, period, time_label, official, access_class)
          SELECT 'd' || i, 5, i, 2, 'm3/s', 'mean', '1 day', 'local_day', true, 'public' FROM generate_series(3, 4) i;
        INSERT INTO obs (series_id, ts, value) SELECT series_id, '2023-08-04T00:00Z', CASE key WHEN 'd3' THEN 250 ELSE 90 END
          FROM series WHERE key IN ('d3', 'd4');
        INSERT INTO obs (series_id, ts, value) SELECT series_id, '2023-08-05T00:00Z', 999 FROM series WHERE key IN ('d3', 'd4');
        """)
    return twin


def test_the_day_holds_what_the_board_draws_and_the_gauges_by_the_mean_of_that_day(flood):
    with flood.connect() as conn:
        got, sources = queries.day(conn, Access.system(), DAY)
    assert sources == [4, 5]
    e = got["events"]
    assert {len(column) for column in e.values()} == {11}  # not the police's accident, and none of the day after
    assert e["minute"][:3] == [-1, 6, 7] and e["minute"][-1] == 24 * 60 - 1  # from the day before: the board looks back
    assert [got["types"][k] for k in e["type"]].count("intervention_natural") == 8
    assert e["entity_id"].count(7) == 10 and e["entity_id"].count(None) == 1
    assert (got["end"] - got["start"]) == dt.timedelta(days=1) and got[
        "start"
    ].isoformat() == "2023-08-04T00:00:00+02:00"
    # by the mean of that day only, and only above a level; the second level is a warning, as in rules.csv
    assert [(g["entity_id"], g["value"], g["passed"], g["level"], g["threshold"]) for g in got["gauges"]] == [
        (3, 250.0, 2, "warning", 200.0)
    ]
    # the model's warnings: one from the day before stands from midnight, one of the day itself from the morning
    assert sorted((x["entity_id"], x["minute"], x["threshold"]) for x in got["expected"]) == [
        (3, 0, 100.0),
        (4, 600, 100.0),
    ]


def test_the_models_warnings_are_those_that_stood_on_that_day():
    for day, said in queries.WARNED.items():
        assert day in queries.DAYS
        for _, issued, expected, probability, median, threshold in said:
            assert issued <= day <= expected and probability >= 0.5 and median > threshold


def test_who_may_not_see_interventions_gets_no_day(flood, client, insider):  # noqa: F811
    for caller in (client, insider):  # nobody logged in; somebody with a grant on another source
        assert ok(caller.get(URL), models.DemoDays) == {"items": []}
        assert caller.get(URL + "/2023-08-04").status_code == 404


def test_playing_a_day_writes_nothing_and_tells_nobody(flood, insider, monkeypatch):  # noqa: F811
    from soca_fm.api import deps

    monkeypatch.setattr(deps, "resolve", lambda *a, **k: Access(via="session", user_id=1, everything=True))

    def counts():
        with flood.connect() as conn:
            return [conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES]

    before = counts()
    assert len(ok(insider.get(URL), models.DemoDays)["items"]) == 1
    day = ok(insider.get(URL + "/2023-08-04"), models.DemoDay)
    assert len(day["events"]["type"]) == 11 and {c["source"] for c in day["attribution"]} == {"sos112", "arso_hydro"}
    assert insider.get(URL + "/1990-08-04").status_code == 404
    assert counts() == before
