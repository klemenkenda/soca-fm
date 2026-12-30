"""The dashboard of safety of a portal (D-237). Places, incidents and numbers are invented."""

import datetime as dt
import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")

from test_api import V1, app, twin  # noqa: E402, F401  (fixtures)
from test_org import OWN, SYSTEM, portal, town  # noqa: E402, F401  (fixtures)

from soca_fm import auth  # noqa: E402
from soca_fm.api import models  # noqa: E402
from soca_fm.api import safety as F  # noqa: E402

D = dt.date


def test_only_whole_years_and_months_are_compared():
    assert F.whole_years(D(2004, 12, 31), D(2026, 12, 29)) == (2005, 2025)
    assert F.whole_years(D(2009, 1, 2), D(2025, 12, 31)) == (2009, 2025)
    rows = [{"entity_id": 1, "start": D(y, 11, 1), "n": n} for y, n in ((2026, 7), (2025, 2), (2024, 3), (2023, 90), (2022, 1))]
    found = F.months([*rows, {"entity_id": 1, "start": D(2026, 12, 1), "n": 4}, {"entity_id": 2, "start": D(2026, 11, 1), "n": 50}], 1, D(2026, 12, 29))  # fmt: skip
    assert len(found) == 24 and found[-1] == {"month": D(2026, 11, 1), "n": 7, "usual": 2}  # the storm of 2023 does not count
    assert F.months(rows, 1, D(2026, 11, 30))[-1]["month"] == D(2026, 11, 1)
    assert F.months(rows, 1, D(2026, 12, 31))[-1]["month"] == D(2026, 12, 1)
    assert F.rate([20, 18, 400, 22, 19], 2000) == 10  # the year of the storm does not lift it
    assert F.rate([20], None) is None and F.rate([20], 0) is None and F.rate([], 2000) is None


def test_the_year_that_stands_out_is_told_by_month_and_kind_but_never_by_other():
    row = lambda y, m, kind, n, town=1: {"entity_id": town, "start": D(y, m, 1), "kind": kind, "n": n}  # noqa: E731
    rows = [row(2023, 8, "natural", 60), row(2023, 8, "assistance", 30), row(2023, 2, "fire", 5), row(2024, 1, "fire", 9), row(2020, 1, "fire", 999), row(2023, 9, "fire", 999, 2)]  # fmt: skip
    found = F.peak(rows, 1, range(2021, 2026))
    assert found == {"year": 2023, "n": 95, "month": D(2023, 8, 1), "month_n": 90, "kind": "natural", "kind_n": 60}
    found = F.peak([*rows, row(2023, 8, "other", 70)], 1, range(2021, 2026))
    assert found["month_n"] == 160 and found["kind"] is None and found["kind_n"] is None
    assert F.peak(rows, 3, range(2021, 2026)) is None


def test_the_dashboard_of_a_portal(portal):  # noqa: F811
    twin, who, _ = portal  # noqa: F811
    with twin.connect() as conn:
        one = lambda q, *a: conn.execute(q, a).fetchone()[0]  # noqa: E731
        for code in ("intervention", "intervention_fire", "intervention_medical", "traffic_accident", "earthquake"):
            conn.execute("INSERT INTO event_type (code, name_en, name_sl) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", [code, code, code])  # fmt: skip
        sources = {
            n: one("INSERT INTO source (name, title, domain, publisher, access_class) VALUES (%s, %s, 'hazard', 'x', %s) ON CONFLICT (name) DO UPDATE SET access_class = EXCLUDED.access_class RETURNING source_id", n, n, c)
            for n, c in (("sos112", "restricted"), ("police_accidents", "public"), ("seismic", "public"))
        }  # fmt: skip
        own = one("SELECT municipality_id FROM org WHERE slug = 'example'")
        beside = one("SELECT neighbour_ids[1] FROM org WHERE slug = 'example'")
        n = iter(range(10_000))

        def put(source, kind, when, entity, times=1, severity=None, magnitude=None, attrs=None, point=False):
            for _ in range(times):
                conn.execute(
                    "INSERT INTO event (type, source_id, ext_id, t_start, entity_id, severity, magnitude, access_class, attrs, geom) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, CASE WHEN %s THEN ST_SetSRID(ST_MakePoint(14.45, 46.2), 4326) END)",
                    [kind, sources[source], f"t{next(n)}", when, entity, severity, magnitude, "restricted" if source == "sos112" else "public", json.dumps(attrs or {}), point],
                )  # fmt: skip

        put("sos112", "intervention_fire", "2024-01-02T10:00Z", own, 3)
        put("sos112", "intervention_medical", "2024-05-02T10:00Z", own, 2)
        put("sos112", "intervention_fire", "2025-12-30T10:00Z", beside)
        put("sos112", "intervention_fire", "2025-12-30T10:00Z", own, 4, attrs={"live": True})  # the same ones again
        put("police_accidents", "traffic_accident", "2024-01-01T10:00Z", own, 2, severity=1)
        put("police_accidents", "traffic_accident", "2024-06-01T10:00Z", own, 1, severity=4)
        put("police_accidents", "traffic_accident", "2025-06-30T10:00Z", own, 1, severity=2)
        put("seismic", "earthquake", "2020-06-30T10:00Z", None, magnitude=1.8, point=True)
        put("seismic", "earthquake", "2019-06-30T10:00Z", None, 6, magnitude=0.7, point=True)

    def ask(area="own"):
        r = who["member"].get(V1 + "/org/example/boards/safety", params={"area": area})
        assert r.status_code == 200 and "no-store" in r.headers["cache-control"], r.text
        return models.Safety.model_validate(r.json()), r.text

    closed, text = ask()
    assert closed.interventions is None and "sos112" not in text  # without a grant nothing says that it exists
    assert closed.accidents.years == [2024, 2025] and closed.accidents.rate_years == [2024, 2024]
    (crash,) = closed.accidents.towns
    assert (crash.all, crash.injured, crash.dead) == ([3, 1], [0, 1], [1, 0])
    assert closed.earthquakes.count == 7 and len(closed.earthquakes.strongest) == 5 and closed.earthquakes.strongest[0].magnitude == 1.8
    assert closed.earthquakes.first.year == 2019  # of all, not only of the strongest
    with twin.connect() as conn:
        group = conn.execute("SELECT group_id FROM user_group").fetchone()[0]
        auth.users.grant(conn, SYSTEM, "sos112", group_id=group)
    got, text = ask("around")
    calls = got.interventions
    assert calls.years == [2024, 2025] and calls.until == D(2025, 12, 30) and got.towns[0].own
    mine = next(t for t in calls.towns if t.entity_id == own)
    assert mine.kinds["fire"] == [3, 0] and mine.kinds["other"] == [2, 0] and "medical" not in text
    assert next(t for t in calls.towns if t.entity_id == beside).kinds["fire"] == [0, 1]
    assert (calls.peak.year, calls.peak.n, calls.peak.month_n, calls.peak.kind) == (2024, 5, 3, "fire")
    assert len(calls.months) == 24 and calls.months[-1].month == D(2025, 11, 1)
    assert who["outsider"].get(V1 + "/org/example/boards/safety").status_code == 404
