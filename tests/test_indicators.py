"""Indicators (plan 16, part B): each is defined in both languages, counted right on a tiny fixture, and shown to
nobody who may not see what is behind it."""

import json
import re

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from test_api import V1, app, client, insider, twin  # noqa: E402, F401  (fixtures)

from soca_fm import indicators  # noqa: E402
from soca_fm.api import dashboards as files  # noqa: E402
from soca_fm.api import models  # noqa: E402
from soca_fm.auth import Access  # noqa: E402
from soca_fm.store.queries import indicators as queries  # noqa: E402

ALL = Access.system()
NOBODY = Access()
WIDGETS = {  # what a widget counts by itself -> the indicator behind its "i"; web/src/dashboard/about.ts has the same
    "bar": "events_counted",
    "heat_calendar": "daily_mean",
    "alert_list": "open_warnings",
    "exposure_map": "in_hazard",
    "exposure_summary": "in_hazard",
    "exposure_ranking": "in_hazard",
    "exposure_buildings": "in_hazard",
}


def test_every_indicator_is_defined_in_both_languages():
    known = indicators.load()
    for i in known.values():
        assert i.kind in indicators.KINDS and i.scope in ("", "ops"), i.code
        for text in (i.title_en, i.title_sl, i.definition_en, i.definition_sl, i.formula, i.update, i.owner):
            assert text.strip(), i.code
        assert len(i.definition_en) > 60 and i.definition_en != i.definition_sl, i.code
        assert (i.kind == "series") == bool(i.series), i.code
        re.compile(i.series)
    assert {c for c, i in known.items() if i.kind == "query"} == {*queries.VALUES, "disk_free"}


def test_every_indicator_on_a_dashboard_is_defined_and_tested():
    """What a file shows and is no plain measurement has a definition, and this file has a test that names it."""
    known, tested = indicators.load(), open(__file__, encoding="utf-8").read()
    used = set()
    for path in files.FOLDER.glob("*.json"):
        for w in json.loads(path.read_text(encoding="utf-8"))["spec"]["widgets"].values():
            code = w.get("code") or w.get("count") or WIDGETS.get(w["type"])
            if code:
                assert code in known, f"{path.name}: {code} has no definition"
                used.add(code)
            used |= {c for c, i in known.items() if i.series and re.search(i.series, w.get("series_key") or "")}
    assert used
    missing = [c for c in used if known[c].kind == "query" and f"def test_{c}" not in tested]
    assert not missing, f"no test for {missing}"


def _alert(conn, rule, cls, level, series, entity, subject, kind="threshold"):
    conn.execute(
        "INSERT INTO rule (code, class, kind, level, label_en, selector, params) VALUES (%s, %s, %s, %s, %s, '{}', '{}') ON CONFLICT DO NOTHING",
        [rule, cls, kind, level, rule],
    )
    conn.execute(
        "INSERT INTO alert (rule_id, class, level, series_id, entity_id, subject, opened_at, title) "
        "SELECT rule_id, %s, %s, %s, %s, %s, now(), %s FROM rule WHERE code = %s",
        [cls, level, series, entity, subject, subject, rule],
    )


def _series(conn, code, **by):
    return conn.execute(
        "SELECT s.series_id FROM series s JOIN quantity q USING (quantity_id) WHERE q.code = %s AND s.entity_id = %s ORDER BY 1 LIMIT 1",
        [code, by["entity"]],
    ).fetchone()[0]


@pytest.fixture
def conn(twin):  # noqa: F811
    with twin.connect() as c:
        c.execute("UPDATE alert SET state = 'closed', closed_at = now()")
        yield c


def test_open_alarms_and_open_warnings(conn):
    one, two = _series(conn, "discharge", entity=1), _series(conn, "discharge", entity=2)
    hidden = conn.execute("SELECT series_id, entity_id FROM series WHERE access_class = 'internal' LIMIT 1").fetchone()
    _alert(conn, "w", "hazard", "warning", one, 1, "a")
    _alert(conn, "a", "hazard", "alarm", two, 2, "b")
    _alert(conn, "a", "hazard", "alarm", *hidden, "c")
    _alert(conn, "f", "hazard", "warning", two, 2, "d", kind="forecast_exceedance")  # expected, not measured
    _alert(conn, "d", "data", "warning", one, 1, "e")
    assert queries.open_warnings(conn, ALL)["value"] == 1
    assert queries.open_alarms(conn, ALL)["value"] == 2
    assert queries.open_alarms(conn, NOBODY)["value"] == 1  # not that of a series one may not see


def test_open_warnings(conn):
    _alert(conn, "w", "hazard", "warning", _series(conn, "discharge", entity=1), 1, "a")
    assert queries.open_warnings(conn, NOBODY)["value"] == 1
    conn.execute("UPDATE alert SET state = 'acknowledged' WHERE subject = 'a'")
    assert queries.open_warnings(conn, NOBODY)["value"] == 1
    conn.execute("UPDATE alert SET state = 'closed' WHERE subject = 'a'")
    assert queries.open_warnings(conn, NOBODY)["value"] == 0


def test_stations_above_threshold(conn):
    one, two = _series(conn, "discharge", entity=1), _series(conn, "discharge", entity=2)
    _alert(conn, "w", "hazard", "warning", one, 1, "a")
    _alert(conn, "a", "hazard", "alarm", one, 1, "b")  # the same station again
    _alert(conn, "w", "hazard", "warning", two, 2, "c")
    _alert(conn, "w", "hazard", "warning", _series(conn, "pm10", entity=1), 1, "d")
    found = queries.stations_above_threshold(conn, NOBODY)
    assert [(i["name_en"], i["value"], i["level"]) for i in found["items"]] == [
        ("Discharge", 2, "alarm"), ("PM10", 1, "warning"),
    ]  # fmt: skip
    assert found["value"] == 3 and len(found["sources"]) == 2


def test_river_state(conn):
    levels = json.dumps({"raw": {"high_water": [10, 20, 30]}})
    for entity, value, hours in (
        (1, 35, 1),
        (2, 20, 1),
        (3, 5, 1),
        (4, 99, 9),
    ):  # 20 is on the second level, not above it
        s = _series(conn, "discharge", entity=entity)
        conn.execute("UPDATE series SET meta = %s WHERE series_id = %s", [levels, s])
        conn.execute(
            "UPDATE series_latest SET value = %s, flag = 0, ts = now() - make_interval(hours => %s) WHERE series_id = %s",
            [value, hours, s],
        )
    found = queries.river_state(conn, NOBODY)
    assert [(i["entity_id"], i["value"], i["level"]) for i in found["items"]] == [
        (1, 3, "alarm"), (2, 1, "warning"), (3, 0, None),
    ]  # fmt: skip
    assert (found["value"], found["of"]) == (2, 3)  # the reading of 9 hours ago does not count
    assert found["items"][1]["share"] == 2


def test_aq_exceedance_days(conn):
    """Station 1: a day above the limit, a day below it and one with too few hours. The clock of the test is the
    database's, so its days are the first of this year."""
    s = _series(conn, "pm10", entity=1)
    conn.execute("UPDATE series SET official = true WHERE series_id = %s", [s])
    conn.execute("DELETE FROM obs WHERE series_id = %s", [s])
    for day, value, hours in ((0, 60, 24), (1, 50, 24), (2, 90, 17)):
        conn.execute(
            "INSERT INTO obs (series_id, ts, value) SELECT %s, (date_trunc('year', now() AT TIME ZONE 'Europe/Ljubljana') "
            "+ make_interval(days => %s, hours => h)) AT TIME ZONE 'Europe/Ljubljana', %s FROM generate_series(0, %s) h",
            [s, day, value, hours - 1],
        )
    found = queries.aq_exceedance_days(conn, NOBODY)
    (row,) = [i for i in found["items"] if i["entity_id"] == 1]
    assert (row["value"], row["of"]) == (1, 2)
    assert found["value"] == 0  # no station above 35 days
    # stamped with the end of the hour, the first value is of last year, and the day of 24 hours keeps 23
    conn.execute("UPDATE series SET time_label = 'period_end' WHERE series_id = %s", [s])
    (row,) = [i for i in queries.aq_exceedance_days(conn, NOBODY)["items"] if i["entity_id"] == 1]
    assert (row["value"], row["of"]) == (2, 2)  # the first hour at 50 of the second day is now the last of the first


def _watch(conn):
    conn.execute(
        "INSERT INTO rule (code, class, kind, level, selector, params) VALUES ('stale', 'data', 'stale', 'warning', "
        """'{"sources": ["arso_live", "sunseed"]}', '{"value": 3, "max_age": "6h"}')"""
    )
    conn.execute("UPDATE series_latest SET ts = now() - interval '60 days'")
    first = [
        r[0] for r in conn.execute("SELECT series_id FROM series WHERE source_id = 1 ORDER BY 1 LIMIT 4").fetchall()
    ]
    for n, hours in zip(first, (1, 5, 5, 8), strict=True):
        conn.execute(
            "UPDATE series_latest SET ts = now() - make_interval(hours => %s) WHERE series_id = %s", [hours, n]
        )
    return first


def test_feed_health(conn):
    _watch(conn)
    found = queries.feed_health(conn, NOBODY)
    assert found["value"] == 75 and [i["name"] for i in found["items"]] == [
        "arso_live"
    ]  # silent for a month: not judged
    conn.execute(
        "UPDATE series_latest SET ts = now() WHERE series_id IN (SELECT series_id FROM series WHERE source_id = 3)"
    )
    assert [i["name"] for i in queries.feed_health(conn, NOBODY)["items"]] == ["arso_live"]
    assert {i["name"] for i in queries.feed_health(conn, ALL)["items"]} == {"arso_live", "sunseed"}


def test_silent_series(conn):
    late = _watch(conn)[3]
    (row,) = queries.silent_series(conn, ALL)["items"]
    assert row["series_id"] == late and 7.9 < row["value"] < 8.1


def test_a_series_read_once_a_day_is_late_by_its_own_pace(conn):
    """A well that reports once a day says how long to wait for it; the rule ``stale`` waits as long."""
    late = _watch(conn)[3]
    conn.execute("UPDATE series SET meta = meta || '{\"silent_after_h\": 36}' WHERE series_id = %s", [late])
    assert queries.silent_series(conn, ALL)["items"] == [] and queries.feed_health(conn, NOBODY)["value"] == 100
    conn.execute("UPDATE series_latest SET ts = now() - interval '37 hours' WHERE series_id = %s", [late])
    assert [i["series_id"] for i in queries.silent_series(conn, ALL)["items"]] == [late]


def test_data_alerts(conn):
    one = _series(conn, "discharge", entity=1)
    _alert(conn, "range", "values", "warning", one, 1, "a")
    _alert(conn, "range", "values", "warning", _series(conn, "discharge", entity=2), 2, "b")
    _alert(conn, "gap", "data", "warning", one, 1, "c")
    found = queries.data_alerts(conn, ALL)
    assert found["value"] == 3 and [i["value"] for i in found["items"]] == [2, 1]
    assert queries.data_alerts(conn, NOBODY)["value"] == 0


def test_system_alerts(conn):
    _alert(conn, "s", "system", "warning", None, None, "disk")
    _alert(conn, "t", "system", "alarm", None, None, "feed")
    assert [i["name"] for i in queries.system_alerts(conn, ALL)["items"]] == ["feed", "disk"]
    assert queries.system_alerts(conn, NOBODY)["value"] == 0


def test_loader_lag(conn):
    conn.execute("UPDATE ingest_file SET loaded_at = now() - interval '20 minutes'")
    found = queries.loader_lag(conn, ALL)
    assert 19.9 < found["value"] < 20.2 and found["level"] == "warning"
    conn.execute("UPDATE ingest_file SET loaded_at = now() - interval '2 minutes'")
    assert queries.loader_lag(conn, ALL)["level"] is None
    conn.execute("DELETE FROM ingest_file")
    assert queries.loader_lag(conn, ALL)["value"] is None


def test_rows_loaded(conn):
    conn.execute("UPDATE ingest_file SET loaded_at = now()")
    conn.execute("INSERT INTO ingest_file (path, source_id, status, rows_loaded, loaded_at) VALUES ('b', 1, 'failed', 0, now()), "
                 "('c', 1, 'loaded', 5, now() - interval '2 days')")  # fmt: skip
    (row,) = queries.rows_loaded(conn, ALL)["items"]
    assert (row["value"], row["detail"], row["level"]) == (10, "1 / 2", "warning")


def test_disk_free(insider, monkeypatch):  # noqa: F811
    from soca_fm.api.routers import indicators as router

    monkeypatch.setattr(router.report, "snapshot", lambda: {"free_gb": 150.0})
    r = insider.get(f"{V1}/indicators/disk_free", headers={"Authorization": "Bearer ops"})
    assert r.status_code == 200 and (r.json()["value"], r.json()["level"]) == (150, "warning")


def test_the_endpoints(client, insider):  # noqa: F811
    listed = models.IndicatorList.model_validate(client.get(f"{V1}/indicators?lang=sl").json()).items
    assert len(listed) == len(indicators.load())
    assert next(i for i in listed if i.code == "river_state").title == "Stanje rek"
    for i in listed:
        r = client.get(f"{V1}/indicators/{i.code}")
        assert r.status_code == (404 if i.kind != "query" else 403 if i.scope else 200), i.code
        ops = insider.get(f"{V1}/indicators/{i.code}", headers={"Authorization": "Bearer ops"})
        assert ops.status_code == (404 if i.kind != "query" else 200), (i.code, ops.text)
        if i.kind == "query":
            shown = models.Indicator.model_validate(ops.json())
            assert shown.definition and shown.items_total >= len(shown.items)
    assert client.get(f"{V1}/indicators/no_such").status_code == 404
