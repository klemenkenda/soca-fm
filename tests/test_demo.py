"""The demonstration of a busy day (D-164): what is in it, who sees it, and that it writes nothing. All values invented."""

import datetime as dt

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from test_api import V1, app, client, insider, ok, twin  # noqa: E402, F401  (fixtures)

from soca_fm.api import models  # noqa: E402
from soca_fm.api.access import Access  # noqa: E402
from soca_fm.store.queries import demo as queries  # noqa: E402

URL = V1 + "/demo"
TABLES = ("alert", "event", "notification", "job", "obs")


@pytest.fixture
def flood(twin, monkeypatch):  # noqa: F811
    """Source 4: 112 with ten interventions; source 5: rain and the daily means of a river."""
    monkeypatch.setattr(queries, "_LEAST", 10)
    with twin.connect() as conn:
        conn.execute("""
        INSERT INTO event_type (code, name_en, parent) VALUES ('intervention', 'Intervention', NULL), ('traffic_accident', 'Accident', NULL),
          ('intervention_natural', 'Natural disaster', 'intervention'), ('intervention_fire', 'Fire', 'intervention') ON CONFLICT DO NOTHING;
        INSERT INTO source (name, title, domain, publisher, attribution, access_class) VALUES
          ('sos112', '112', 'events', 'URSZR', 'URSZR', 'restricted'), ('arso_meteo', 'Weather', 'meteo', 'ARSO', 'ARSO', 'public');
        INSERT INTO quantity (code, name_en, unit) VALUES ('precipitation', 'Precipitation', 'mm');
        INSERT INTO event (type, source_id, ext_id, t_start, entity_id, access_class)
          SELECT 'intervention_natural', 4, 'a' || i, '2023-08-04T00:05+02:00'::timestamptz + i * interval '1 minute', 7, 'restricted'
            FROM generate_series(1, 8) i;
        INSERT INTO event (type, source_id, ext_id, t_start, entity_id, access_class) VALUES
          ('intervention_fire', 4, 'b1', '2023-08-04T23:59+02:00', 7, 'restricted'),
          ('intervention_fire', 4, 'b2', '2023-08-04T12:00+02:00', NULL, 'restricted'),
          ('intervention_fire', 4, 'before', '2023-08-03T23:59+02:00', 7, 'restricted'),
          ('intervention_fire', 4, 'after', '2023-08-05T00:00+02:00', 7, 'restricted'),
          ('traffic_accident', 4, 'other', '2023-08-04T12:00+02:00', 7, 'restricted');
        INSERT INTO series (key, source_id, entity_id, quantity_id, unit, statistic, access_class)
          VALUES ('arso:meteo:halfhourly:1:padavine', 5, 3, 5, 'mm', 'sum', 'public');
        UPDATE series SET meta = '{"high_water": [100, 200, 300]}' WHERE key IN ('arso_live:S3:q', 'arso_live:S4:q');
        INSERT INTO series (key, source_id, entity_id, quantity_id, unit, statistic, period, time_label, official, access_class)
          SELECT 'd' || i, 5, i, 2, 'm3/s', 'mean', '1 day', 'local_day', true, 'public' FROM generate_series(3, 4) i;
        INSERT INTO obs (series_id, ts, value)
          SELECT series_id, t, v FROM series, (VALUES ('2023-08-04T00:00+02:00'::timestamptz, 9.0), ('2023-08-04T00:30+02:00', 1.5),
            ('2023-08-05T00:00+02:00', 2.5), ('2023-08-05T00:30+02:00', 9.0)) x(t, v) WHERE key LIKE 'arso:meteo%';
        INSERT INTO obs (series_id, ts, value) SELECT series_id, '2023-08-04T00:00Z', CASE key WHEN 'd3' THEN 250 ELSE 90 END
          FROM series WHERE key IN ('d3', 'd4');
        INSERT INTO obs (series_id, ts, value) SELECT series_id, '2023-08-05T00:00Z', 999 FROM series WHERE key IN ('d3', 'd4');
        """)
    return twin


def test_the_day_holds_what_was_measured_and_counted_that_day(flood):
    with flood.connect() as conn:
        got, sources = queries.day(conn, Access.system(), "flood-2023")
    assert (got["interventions"], sources) == (10, [4, 5])
    assert sum(n for p in got["places"] for _, n in p["counts"]) == 10  # none lost on the way, none of another day
    town = next(p for p in got["places"] if p["municipality_id"] == 7)
    assert town["name"] == "Velika Občina" and town["counts"] == [[0, 4], [1, 4], [143, 1]]
    assert (got["end"] - got["start"]) == dt.timedelta(days=1) and got[
        "start"
    ].isoformat() == "2023-08-04T00:00:00+02:00"
    rain = got["rain"][0]["mm"]
    assert len(rain) == 48 and (rain[0], rain[47]) == (1.5, 2.5) and rain[1:47] == [None] * 46
    # by the mean of that day only, and only above a level
    assert [(r["entity_id"], r["value"], r["level"], r["threshold"]) for r in got["rivers"]] == [(3, 250.0, 2, 200.0)]


def test_who_may_not_see_interventions_gets_no_day(flood, client, insider):  # noqa: F811
    for caller in (client, insider):  # nobody logged in; somebody with a grant on another source
        assert ok(caller.get(URL), models.DemoDays) == {"items": []}
        assert caller.get(URL + "/flood-2023").status_code == 404


def test_playing_a_day_writes_nothing_and_tells_nobody(flood, insider, monkeypatch):  # noqa: F811
    from soca_fm.api import deps

    monkeypatch.setattr(deps, "resolve", lambda *a, **k: Access(via="session", user_id=1, everything=True))

    def counts():
        with flood.connect() as conn:
            return [conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES]

    before = counts()
    assert len(ok(insider.get(URL), models.DemoDays)["items"]) == 1
    day = ok(insider.get(URL + "/flood-2023"), models.DemoDayDetail)
    assert day["interventions"] == 10 and {c["source"] for c in day["attribution"]} == {"sos112", "arso_meteo"}
    assert insider.get(URL + "/flood-1990").status_code == 404
    assert counts() == before
