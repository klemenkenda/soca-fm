"""D-204: what is due follows from what a series usually brings, and the counts say only what is known."""

import calendar
import datetime as dt

import pytest

from soca_fm.completeness import ZONE, by_day, by_month, count, feed_of, month_number, pace, rule_of, usual_day

NOW = dt.datetime(2026, 12, 23, 22, tzinfo=ZONE)
T = NOW.date().toordinal()
DAYS = list(range(T - 30, T + 1))
OLD = dt.date(2020, 1, 1).toordinal()


def states(counts, days=DAYS, **more):
    args = {"first": OLD, "end": None, "period_s": None, "now": NOW, "delay_s": 0} | more
    return [u.state for u in by_day(counts, days, **args)]


# ------------------------------------------------------------------ the rule
def test_a_day_is_judged_by_what_the_series_usually_brings():
    full = {T - i: 96 for i in range(1, 60)}
    assert states({**full, T: 80}) == ["ok"] * 30 + ["wait"]  # today is not over
    holes = {**full, T - 20: 40, T - 19: 0, T - 17: 95}
    del holes[T - 18]
    assert states(holes)[10:14] == ["short", "none", "none", "ok"]  # one of 96 is under 2 %
    # the traffic counters say 5 minutes and are fetched every 15; a period also says what is too much
    assert usual_day(full, T, 300) == 96 and usual_day(full, T, 3600) == 24
    # an outage of a week does not become the new normal
    assert usual_day({d: 20 if d > T - 8 else n for d, n in full.items()}, T, None) == 96


def test_nothing_is_due_before_the_start_after_the_end_or_before_the_provider_is_done():
    full = {T - i: 96 for i in range(1, 60)}
    assert states({T - 2: 96, T - 1: 96}, first=T - 2)[-4:] == ["off", "off", "new", "new"]
    assert states(full, end=T - 10)[19:22] == ["ok", "off", "off"]
    daily = {T - i: 1 for i in range(3, 60)}
    assert states(daily, period_s=86400, delay_s=36 * 3600)[-4:] == ["ok", "none", "wait", "wait"]
    assert states(daily, period_s=86400, delay_s=36 * 3600, season=True)[-4:] == ["ok", "off", "off", "off"]


def test_a_silent_series_is_missing_for_three_months_and_then_gone():
    silent = {"usual": 24, "step": 1}
    assert states({}, [T - 1], last=T - 40, **silent) == ["none"]
    assert states({}, [T - 1], last=T - 100, **silent) == ["off"]


def test_a_weekly_series_is_not_missing_on_the_days_between():
    weekly = {T - 7 * i - 2: 1 for i in range(8)}
    assert pace(list(weekly)) == 7 and set(states(weekly)) == {"ok", "wait"}
    stopped = {d: 1 for d in weekly if d < T - 20}
    late = [T - 30 + i for i, s in enumerate(states(stopped)) if s == "none"]
    assert late == [T - 23 + 11, T - 23 + 18]  # once a week, not each day, from a week and a half on


def test_history_by_month_tells_a_hole_from_a_season():
    def m(y, n):
        return month_number(dt.date(y, n, 1))

    full = {m(y, n): calendar.monthrange(y, n)[1] for y in range(1970, 1976) for n in range(1, 13)}
    span = {"first": dt.date(1970, 1, 10), "last": dt.date(1975, 12, 31), "period_s": 86400}
    full[m(1970, 1)] = 22
    assert {u.state for _, u in by_month(full, **span)} == {"ok"}
    hole = {k: n for k, n in full.items() if k != m(1972, 6)} | {m(1972, 7): 10}
    got = dict(by_month(hole, **span))
    assert (got[m(1972, 6)].missing, got[m(1972, 7)].missing, got[m(1972, 8)].missing) == (30, 21, 0)
    # a well once read every fourth day was complete then
    assert {u.state for _, u in by_month(dict.fromkeys(full, 8), **span)} <= {"ok", "short"}
    assert sum(u.missing for _, u in by_month(dict.fromkeys(full, 8), **span)) == 0
    # a snow gauge is not missing in the summers
    summer = {k: n for k, n in full.items() if k % 12 not in (5, 6, 7)}
    assert {got[1].state for got in by_month(summer, **span)} == {"ok", "off"}
    # yearly values are due once a year
    yearly = {m(y, 1): 1 for y in (1970, 1971, 1972, 1974, 1975)}
    assert [k for k, u in by_month(yearly, **span) if u.missing] == [m(1973, 8)]


def test_feeds_and_what_is_not_judged():
    assert feed_of("nap", "nap:fcd:1:travelTime") == "fcd" and feed_of("gie", "gie:agsi:x") == "agsi"
    assert feed_of("ehyd", "ehyd:213801:q") == ""
    assert rule_of("nap", "fcd").how == "hours" and rule_of("nap", "ev").how == "time"
    assert rule_of("seismic", "").how == "irregular"
    names = set(count.cadence())
    assert {"nap", "eea_aq", "arso_live"} <= names  # the jobs are found by their commands


# ------------------------------------------------------------------ the job
@pytest.fixture
def store(db):
    def series(source, key, *, access="public", place=None, days=None, per_day=24, last=0, period=None):
        """Hourly values on ``days`` (days ago) of a series; returns its number."""
        db.execute(
            "INSERT INTO source (name, title, domain, access_class) VALUES (%s, %s, 'test', 'public') ON CONFLICT DO NOTHING",
            [source] * 2,
        )
        sid = db.execute(
            """INSERT INTO series (key, source_id, entity_id, period, kind, access_class)
               SELECT %s, source_id, %s, %s::interval, 'measured', %s FROM source WHERE name = %s RETURNING series_id""",
            [key, place, period, access, source],
        ).fetchone()[0]
        start = dt.datetime.combine(NOW.date(), dt.time(), ZONE).astimezone(dt.UTC)
        ts = [start - dt.timedelta(days=d) + dt.timedelta(hours=h * 24 / per_day) for d in days for h in range(per_day)]
        put(sid, ts)
        return sid

    def put(sid, ts):
        with db.cursor() as cur:
            cur.executemany(
                "INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, 1, 0)", [(sid, t) for t in ts]
            )
        db.execute(
            """INSERT INTO series_latest (series_id, ts, value, flag, updated_at)
               SELECT series_id, max(ts), 1, 0, max(ts) + interval '1 hour' FROM obs WHERE series_id = %s GROUP BY 1
               ON CONFLICT (series_id) DO UPDATE SET ts = excluded.ts, updated_at = excluded.updated_at""",
            [sid],
        )
        db.execute(
            """UPDATE series s SET first_ts = o.a, last_ts = o.b, n_obs = o.n FROM
               (SELECT min(ts) a, max(ts) b, count(*) n FROM obs WHERE series_id = %s) o WHERE series_id = %s""",
            [sid, sid],
        )

    series.put = put
    return series


def rows(db, unit="day", **where):
    q = "SELECT c.*, so.name FROM completeness c JOIN source so USING (source_id) WHERE unit = %(unit)s"
    for k in where:
        q += f" AND {k} = %({k})s"
    from psycopg.rows import dict_row

    with db.cursor(row_factory=dict_row) as cur:
        return {
            (r["name"], r["feed"], r["access_class"], r["start"]): r
            for r in cur.execute(q + " ORDER BY start", {"unit": unit} | where)
        }


def ago(n):
    return NOW.date() - dt.timedelta(days=n)


def test_a_night_counts_and_the_hours_follow_it(db, store):
    db.execute(
        "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('t', 't', 't', 'point') ON CONFLICT DO NOTHING"
    )
    place = db.execute(
        "INSERT INTO entity (type, name, access_class) VALUES ('t', 'Vzorec', 'public') RETURNING entity_id"
    ).fetchone()[0]
    a = store("vzorec", "vzorec:a", days=range(1, 95), place=place)
    b = store("vzorec", "vzorec:b", days=[d for d in range(1, 95) if d not in (3, 4)], place=place)
    c = store("vzorec", "vzorec:c", days=[d for d in range(1, 95) if d != 4], access="restricted")
    out = count.run(db, "night", NOW)
    assert out["failed"] == [] and out["series"] == 3 and out["history"] == 1
    got = rows(db)
    three, four = got["vzorec", "", "public", ago(3)], got["vzorec", "", "public", ago(4)]
    assert (three["series"], three["due"], three["came"], three["missing"], three["short"], three["silent"]) == (
        2,
        48,
        24,
        24,
        1,
        1,
    )
    assert three["places"] == 0  # the other series of the place came
    # a restricted series of a public source is counted apart, or its state would show in the public sum
    assert four["missing"] == 24 and got["vzorec", "", "restricted", ago(4)]["places"] == 0
    assert got["vzorec", "", "restricted", ago(4)]["missing"] == 24
    assert got["vzorec", "", "public", ago(0)]["due"] == 0 and got["vzorec", "", "public", ago(0)]["usual"] == 48
    gaps = db.execute(
        "SELECT series_id, start, due, came FROM completeness_gap WHERE unit = 'day' ORDER BY 1, 2"
    ).fetchall()
    assert gaps == [(b, ago(4), 24, 0), (b, ago(3), 24, 0), (c, ago(4), 24, 0)]
    assert db.execute("SELECT usual, step, best FROM completeness_series WHERE series_id = %s", [a]).fetchone() == (
        24,
        1,
        24,
    )

    # what came late closes the gap at the next count; the hourly run looks at two days only
    start = dt.datetime.combine(ago(3), dt.time(), ZONE)
    store.put(b, [start + dt.timedelta(hours=h) for h in range(24)])
    later = NOW + dt.timedelta(days=1, hours=1)
    count.run(db, "hour", later)
    got = rows(db)
    assert got["vzorec", "", "public", ago(3)]["missing"] == 24
    assert got["vzorec", "", "public", ago(0)]["missing"] == 48  # the 23rd is over now, and nothing came
    assert got["vzorec", "", "public", ago(0)]["places"] == 1
    count.run(db, "night", later)
    assert rows(db)["vzorec", "", "public", ago(3)]["missing"] == 0
    assert (b, ago(3)) not in db.execute("SELECT series_id, start FROM completeness_gap WHERE unit = 'day'").fetchall()


def test_a_feed_that_lost_its_stations_does_not_look_whole_again(db, store):
    store("vzorec", "vzorec:a", days=range(1, 95))
    gone = store("vzorec", "vzorec:b", days=range(60, 95))
    count.run(db, "night", NOW)
    assert rows(db)["vzorec", "", "public", ago(1)]["missing"] == 24
    much_later = NOW + dt.timedelta(days=60)
    db.execute("DELETE FROM obs WHERE series_id <> %s", [gone])
    store.put(
        db.execute("SELECT series_id FROM series WHERE key = 'vzorec:a'").fetchone()[0],
        [NOW.replace(hour=0) + dt.timedelta(days=60 - d, hours=h) for d in range(1, 100) for h in range(24)],
    )
    count.run(db, "night", much_later)
    last = rows(db)["vzorec", "", "public", ago(-59)]
    assert (last["missing"], last["usual"], last["once"]) == (0, 24, 48)


def test_the_delay_is_a_long_guess_until_it_is_learned(db, store):
    store("vzorec", "vzorec:a", days=range(1, 60))
    count.run(db, "night", NOW)
    delay = "SELECT delay_s, delay_from FROM completeness_feed"
    assert db.execute(delay).fetchone() == (2 * 3600, "guess")  # an hour late, and an hour to spare
    db.execute(
        """UPDATE completeness SET seen_at = start::timestamptz, done_at = ((start + 1)::timestamp AT TIME ZONE 'Europe/Ljubljana') + interval '30 hours'
            WHERE unit = 'day'"""
    )
    count.run(db, "night", NOW)
    assert db.execute(delay).fetchone() == (31 * 3600, "learned")


def test_a_feed_of_passing_series_is_judged_by_its_hours(db, store):
    store("nap", "nap:fcd:1:travelTime", days=range(1, 20), access="restricted")
    store("nap", "nap:fcd:2:travelTime", days=[1, 2, 3], per_day=12, access="restricted")
    store("nap", "nap:roadworks:1:n", days=range(1, 20), access="restricted")
    count.run(db, "night", NOW)
    got = rows(db)
    assert {k[1] for k in got} == {"fcd"}  # counts of events are not judged by time
    day = got["nap", "fcd", "restricted", ago(2)]
    assert (day["series"], day["due"], day["came"]) == (1, 24, 24)


def test_history_is_counted_once_and_again_only_when_files_changed(db, store):
    sid = store("arhiv", "arhiv:a", days=[d for d in range(1, 900) if not 400 <= d < 470], per_day=1, period="1 day")
    assert count.run(db, "history", NOW)["history"] == 1
    months = rows(db, "month")
    assert sum(r["missing"] for r in months.values()) == 70
    assert all(start.day == 1 for *_, start in months) and max(start for *_, start in months) == dt.date(2026, 11, 1)
    holes = db.execute(
        "SELECT count(*), sum(due - came) FROM completeness_gap WHERE series_id = %s AND unit = 'month'", [sid]
    ).fetchone()
    assert holes[0] >= 3 and holes[1] == 70
    assert count.run(db, "history", NOW)["history"] == 0
    assert count.run(db, "history", NOW + dt.timedelta(days=40))["history"] == 0  # no new file


def test_a_fault_in_one_source_does_not_stop_the_others(db, store, monkeypatch):
    store("a_broken", "a_broken:a", days=range(1, 40))
    store("b_good", "b_good:a", days=range(1, 40))
    real = count.count_days

    def one_fails(conn, source, *a, **k):
        if source == "a_broken":
            conn.execute("SELECT 1/0")
        return real(conn, source, *a, **k)

    monkeypatch.setattr(count, "count_days", one_fails)
    out = count.run(db, "night", NOW)
    assert out["failed"] == ["a_broken"] and {k[0] for k in rows(db)} == {"b_good"}
