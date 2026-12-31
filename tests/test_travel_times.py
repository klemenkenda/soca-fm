"""How long high water takes from gauge to gauge (D-235)."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("psycopg")

from test_api import V1, app, client, insider, twin  # noqa: E402, F401  (fixtures)

from soca_fm.api import models  # noqa: E402
from soca_fm.infra import travel_times as travel  # noqa: E402
from soca_fm.registry import entities, quantities  # noqa: E402
from soca_fm.rules import table  # noqa: E402

T0 = pd.Timestamp("2026-11-01", tz="UTC")
NOW = dt.datetime(2026, 12, 30, tzinfo=dt.UTC)


def course(lag_steps, waves=10, every_days=4):
    """A gauge with a wave every few days, each later by the lag; each wave is of another size."""
    index = pd.date_range(T0, periods=48 * every_days * (waves + 1), freq="30min")
    x, flow = np.arange(len(index), dtype=float), np.full(len(index), 5.0)
    for i in range(waves):
        since = x - (48 * every_days * (i + 0.7) + (lag_steps[i % len(lag_steps)] if np.ndim(lag_steps) else lag_steps))
        flow += (20 + 5 * i) * np.where(since < 0, np.exp(-((since / 8) ** 2)), np.exp(-((since / 24) ** 2)))
    return pd.Series(flow, index)


def test_the_shift_of_the_course_is_the_travel_time():
    hours = travel.shifts(course(0), course(5))
    assert hours == [2.5] * 10
    s = travel.summary(hours)
    assert (s["median_h"], s["low_h"], s["high_h"], s["below_h"], s["waves"]) == (2.5, 2.5, 2.5, None, 10)


def test_below_an_hour_only_that_is_told_and_few_waves_tell_nothing():
    s = travel.summary(travel.shifts(course(0), course(1)))
    assert s["below_h"] == 1 and s["median_h"] is None and s["lower_first"] is None and s["waves"] == 10
    few = travel.summary(travel.shifts(course(0, waves=4), course(5, waves=4)))
    assert few["waves"] == 4 and few["median_h"] is None and few["below_h"] is None


def test_a_wave_that_the_lower_gauge_saw_first_is_counted_as_such():
    s = travel.summary(travel.shifts(course(0), course([4, 4, 4, -2, 4])))
    assert s["lower_first"] == 2 and s["median_h"] == 2


def test_a_quiet_river_has_no_waves_and_spans_part_at_a_long_gap():
    flat = pd.Series(5.0, pd.date_range(T0, periods=48 * 30, freq="30min"))
    assert travel.shifts(flat, flat) == []
    days = pd.date_range("2020-05-23", "2020-09-15").append(pd.date_range("2026-11-18", "2026-12-30"))
    assert travel.spans(days) == [["2020-05-23", "2020-09-15"], ["2026-11-18", "2026-12-30"]]


@pytest.fixture
def gauges(db):
    entities.sync_types(db)
    quantities.sync(db)
    source = db.execute(
        "INSERT INTO source (name, title, domain) VALUES ('arso_live', 'ARSO', 'hydro') RETURNING source_id"
    ).fetchone()[0]
    ids = {}
    for code, lag in {"4222": 0, "4230": 6, "4200": 7}.items():
        ids[code] = db.execute(
            "INSERT INTO entity (type, name, attrs) VALUES ('monitoring_station', %s, jsonb_build_object('origin', %s::text)) "
            "RETURNING entity_id",
            [f"gauge {code}", f"arso_hydro:{code}"],
        ).fetchone()[0]
        series = db.execute(
            "INSERT INTO series (key, source_id, entity_id, quantity_id, unit, statistic, kind, access_class) SELECT %s, %s, %s, "
            "quantity_id, 'm3/s', 'instant', 'measured', 'public' FROM quantity WHERE code = 'discharge' RETURNING series_id",
            [f"flow:{code}", source, ids[code]],
        ).fetchone()[0]
        flow = course(lag)
        with db.cursor() as cur:
            cur.executemany("INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)",
                            [(series, t.to_pydatetime(), float(v)) for t, v in flow.items()])  # fmt: skip
    return ids


def test_the_job_fills_the_table_anew_and_the_query_keeps_to_what_the_caller_may_see(db, gauges):
    from soca_fm.auth import Access
    from soca_fm.store.queries import rivers

    for _ in range(2):
        assert travel.run(db, NOW) == {"pairs": 2, "waves": 20, "told": 1}
    admin, nobody = Access.system(), Access.anonymous()
    rows = rivers.travel_times(db, admin)
    assert [(r["from_name"], r["to_name"], r["median_h"], r["below_h"]) for r in rows] == [
        ("gauge 4222", "gauge 4230", 3.0, None),
        ("gauge 4230", "gauge 4200", None, 1.0),
    ]
    assert rows[0]["spans"][0][0] == "2026-11-01"
    db.execute("UPDATE source SET access_class = 'public'")
    db.execute("UPDATE entity SET access_class = 'public'")
    assert len(rivers.travel_times(db, nobody)) == 2
    db.execute("UPDATE series SET access_class = 'restricted' WHERE key = 'flow:4222'")
    assert [r["from_name"] for r in rivers.travel_times(db, nobody)] == ["gauge 4230"]


def test_the_api_gives_the_gauges_above_those_of_a_municipality_with_their_newest_values(twin, client, monkeypatch):  # noqa: F811
    from soca_fm.auth import Access
    from soca_fm.store.queries import rivers

    recent = dt.datetime.now(dt.UTC).replace(microsecond=0) - dt.timedelta(minutes=40)
    with twin.connect() as conn:
        entities.sync_types(conn)
        quantities.sync(conn)
        conn.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES ('arso_live', 'ARSO', 'hydro', 'public') ON CONFLICT DO NOTHING"
        )
        town = conn.execute(
            "INSERT INTO entity (type, name, geom, access_class) VALUES ('municipality', 'Example Town', "
            "ST_MakeEnvelope(13.0, 45.0, 13.2, 45.2, 4326), 'public') RETURNING entity_id"
        ).fetchone()[0]
        ids = []
        for i, lon in enumerate((12.5, 13.1, 13.7)):  # above the town, in it, below it
            ids.append(
                conn.execute(
                    "INSERT INTO entity (type, name, geom, access_class, attrs) VALUES ('monitoring_station', %s, "
                    "ST_SetSRID(ST_MakePoint(%s, 45.1), 4326), 'public', '{\"water_body\": \"Example River\"}') RETURNING entity_id",
                    [f"gauge {i}", lon],
                ).fetchone()[0]
            )
            series = conn.execute(
                "INSERT INTO series (key, source_id, entity_id, quantity_id, unit, statistic, kind, access_class) "
                "SELECT %s, c.source_id, %s, q.quantity_id, 'm3/s', 'instant', 'measured', 'public' FROM source c, quantity q "
                "WHERE c.name = 'arso_live' AND q.code = 'discharge' RETURNING series_id",
                [f"travel:flow:{i}", ids[-1]],
            ).fetchone()[0]
            if i < 2:  # the last gauge is silent
                conn.execute(
                    "INSERT INTO series_latest (series_id, ts, value) VALUES (%s, %s, %s)", [series, recent, 7.5 + i]
                )
        for place, (a, b, median) in enumerate(((ids[0], ids[1], 3.5), (ids[1], ids[2], None))):
            conn.execute(
                "INSERT INTO river_travel (place, from_id, to_id, waves, lower_first, median_h, low_h, high_h, below_h, spans, reckoned_at) "
                "VALUES (%s, %s, %s, 17, %s, %s, %s, %s, %s, %s, %s)",
                [place, a, b, 3 if median else None, median, median and 2, median and 4, None if median else 1,
                 '[["2020-05-23", "2020-09-15"]]', NOW],
            )  # fmt: skip
    body = client.get(f"{V1}/rivers/travel-times").json()
    assert [(i["hours"], i["below_hours"], i["lower_first"]) for i in body["items"]] == [
        ({"median": 3.5, "low": 2.0, "high": 4.0}, None, 3),
        (None, 1.0, None),
    ]
    assert body["items"][1]["to_gauge"]["newest"] == [] and body["step_minutes"] == 30
    (above,) = client.get(f"{V1}/rivers/travel-times", params={"municipality": town}).json()["items"]
    assert (above["from_gauge"]["name"], above["to_gauge"]["name"]) == ("gauge 0", "gauge 1")
    asked = client.get(f"{V1}/rivers/travel-times", params={"municipality": town}).json()
    (there,) = models.TravelTimes.model_validate(asked).gauges  # with or without a pair, but only those that lie there
    assert (there.name, there.river, there.newest[0].value) == ("gauge 1", "Example River", 8.5) and body[
        "gauges"
    ] == []
    (value,) = above["from_gauge"]["newest"]
    assert (value["quantity"], value["value"], value["unit"]) == ("discharge", 7.5, "m3/s")
    assert dt.datetime.fromisoformat(value["ts"]) == recent
    assert value["live"] is True
    monkeypatch.setattr(rivers, "BY_HAND", ("arso_live",))  # as if the values came from files handed over
    with twin.connect() as conn:
        assert [v["live"] for v in rivers.newest(conn, Access.anonymous(), ids[:1])[ids[0]]] == [False]


def test_many_gauges_are_told_at_once_and_each_reader_gets_an_answer_of_the_own(twin, client, insider):  # noqa: F811
    """The marks of high water, the newest value and the one two hours before it; what a reader may not see is left out."""
    now = dt.datetime.now(dt.UTC).replace(microsecond=0)
    with twin.connect() as conn:
        entities.sync_types(conn)
        quantities.sync(conn)
        table.sync(conn)
        open_source, closed_source = (
            conn.execute(
                "INSERT INTO source (name, title, domain, access_class) VALUES (%s, %s, 'hydro', %s) "
                "ON CONFLICT (name) DO UPDATE SET title = EXCLUDED.title RETURNING source_id",
                values,
            ).fetchone()[0]
            for values in (("arso_live", "ARSO", "public"), ("sunseed", "Closed", "internal"))
        )
        place = conn.execute(
            "INSERT INTO entity (type, name, access_class) VALUES ('monitoring_station', 'gauge', 'public') RETURNING entity_id"
        ).fetchone()[0]
        ids = []
        for key, source, cls, meta in (
            ("now:flow", open_source, "public", '{"raw": {"high_water": [320, 489, 557]}}'),
            ("now:closed", closed_source, "internal", "{}"),
            ("now:empty", open_source, "public", "{}"),
        ):
            ids.append(
                conn.execute(
                    "INSERT INTO series (key, source_id, entity_id, quantity_id, unit, statistic, kind, access_class, official, meta) "
                    "SELECT %s, %s, %s, quantity_id, 'm3/s', 'instant', 'measured', %s, true, %s FROM quantity "
                    "WHERE code = 'discharge' RETURNING series_id",
                    [key, source, place, cls, meta],
                ).fetchone()[0]
            )
        for series in ids[:2]:
            for hours, value in ((0.5, 30.0), (1.5, 20.0), (2.5, 12.0), (5, 9.0), (11, 1.0)):
                conn.execute(
                    "INSERT INTO obs (series_id, ts, value) VALUES (%s, %s, %s)",
                    [series, now - dt.timedelta(hours=hours), value],
                )

    def ask(who):
        r = who.get(f"{V1}/rivers/now", params={"series_id": [*ids, 2**40]})
        assert r.status_code == 200, r.text
        return {i["series_id"]: i for i in models.RiversNow.model_validate(r.json()).model_dump()["items"]}

    for _ in range(2):  # the second time from the cache, and still to each what is theirs
        everything, open_only = ask(insider), ask(client)
        assert set(everything) == set(ids) and set(open_only) == {ids[0], ids[2]}
    flow = open_only[ids[0]]
    assert (flow["value"], flow["before_value"]) == (30.0, 12.0)
    assert flow["ts"] - flow["before_ts"] == dt.timedelta(hours=2)
    empty = open_only[ids[2]]
    assert (empty["ts"], empty["value"], empty["before_ts"]) == (None, None, None)
    assert flow["marks"] == [320, 489, 557] and empty["marks"] == [320, 489, 557]  # said once for the station
    assert client.get(f"{V1}/rivers/now").status_code == 422
    assert client.get(f"{V1}/rivers/now", params={"series_id": list(range(1, 202))}).status_code == 422
