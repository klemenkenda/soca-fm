"""D-204: what is due follows from what a series usually brings, and the counts say only what is known."""

import calendar
import datetime as dt
import json

import pytest

from soca_fm.completeness import ZONE, Feed, by_day, by_month, count, feed_of, month_number, pace, rule_of, usual_day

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


def test_an_archive_read_once_is_judged_up_to_what_was_asked_for():
    ends = {T - i: 48 for i in range(6, 60) if i != 9} | {T - 5: 12}  # fetched in the morning of that day
    assert states(ends, delay_s=0)[-10:-4] == ["none", "ok", "ok", "ok", "short", "none"]
    assert states(ends, delay_s=0, asked=T - 5)[-10:] == ["none", "ok", "ok", "ok"] + ["wait"] * 6  # the hole stays one

    def m(y, n):
        return month_number(dt.date(y, n, 1))

    # files of a year each, the newest first: 1971 and 1972 are not here yet, June 1974 is a hole
    some = {m(y, n): 28 for y in (1970, 1973, 1974, 1975) for n in range(1, 13) if (y, n) != (1974, 6)}
    span = {"first": dt.date(1970, 1, 1), "last": dt.date(1975, 12, 31), "period_s": 86400}
    states_ = {k: u.state for k, u in by_month(some, **span, once=True)}
    assert {states_[m(y, n)] for y in (1971, 1972) for n in range(1, 13)} == {"wait"}
    assert states_[m(1974, 6)] == "none" and dict(by_month(some, **span))[m(1971, 6)].state == "none"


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
    assert feed_of("arso_meteo", "arso:meteo:daily:1:t") == "daily" and feed_of("arso_meteo", "arso:meteo") == ""
    assert rule_of("arso_meteo", "monthly").how == "once"
    assert rule_of("nap", "fcd").how == rule_of("nap", "ev").how == "hours" and rule_of("nap", "wind").how == "time"
    assert rule_of("seismic", "").how == "irregular"
    assert rule_of("posocje", "tolmin").how == "time"  # nothing said of it: by its values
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


def test_series_that_ended_long_ago_do_not_say_how_late_a_feed_is(db, store):
    store("vzorec", "vzorec:a", days=range(1, 60))
    for name in "bcd":  # an archive read today for the first time
        sid = store("vzorec", f"vzorec:{name}", days=range(700, 760))
        db.execute("UPDATE series_latest SET updated_at = %s WHERE series_id = %s", [NOW, sid])
    count.run(db, "night", NOW)
    assert db.execute("SELECT delay_s FROM completeness_feed").fetchone() == (2 * 3600,)


PARTS = {  # a series of each part: its key, and the feed it is in
    ("arso_hydro", "soca:cerknica:level:live"): "cerknica",
    ("arso_hydro", "soca:cerknica:level:daily"): "cerknica_daily",
    ("arso_hydro", "arso:hydro:ground:10061:gw_level_rel_surface_cm:hourly"): "wells",
    ("arso_hydro", "arso:hydro:ground:10061:gw_level_m_asl:daily"): "wells",
    ("arso_hydro", "arso:hydro:ground:10061:gw_level_m_asl:hourly"): "wells_copy",
    ("arso_hydro", "arso:hydro:surface:3850:water_level_cm:hourly"): "rivers",
    ("sos112", "spin:live:total:live_incidents_1h"): "live",
    ("sos112", "spin:si:fire:incidents"): "report",
    ("sos112", "events:intervention_fire:obcina:3:per_day"): "report",
    ("entsoe", "entsoe:si:load_actual"): "si",
    ("entsoe", "entsoe:si:reserve_afrr_monthly:up:price"): "si",
    ("entsoe", "entsoe:si:reserve_afrr_daily:up:price"): "reserves",
    ("entsoe", "entsoe:si:sched_AT_to_si"): "daily",
    ("entsoe", "entsoe:si:wind_solar_forecast_da:solar"): "si",
    ("entsoe", "entsoe:si:wind_solar_forecast_id:solar"): "daily",
    ("entsoe", "entsoe:si:imbalance_volume:up"): "balancing",
    ("entsoe", "entsoe:si:imbalance_price:up"): "daily",
    ("entsoe", "entsoe:si:mfrr_price:down"): "balancing",
    ("entsoe", "entsoe:si:gen_units:28W-G-0000000130"): "units",
    ("entsoe", "entsoe:si:hydro_reservoir"): "reservoir",
    ("entsoe", "entsoe:at:load_actual"): "neighbours",
    ("entsoe", "entsoe:at:price_day_ahead"): "at",
    ("entsoe", "entsoe:si:outage_line:10T-AT-SI-00001T:planned"): "outages",
    ("nap", "nap:fcd:1:travelTime"): "fcd",
    ("vzorec", "vzorec:a"): "",
}


def test_slow_and_quick_series_of_a_source_are_feeds_of_their_own_also_in_the_database(db, store):
    import json

    from psycopg.rows import dict_row

    from soca_fm import completeness
    from soca_fm.store.queries import missing as queries

    assert {k: feed_of(*k) for k in PARTS} == PARTS
    for source, key in PARTS:
        store(source, key, days=[1])
    with db.cursor(row_factory=dict_row) as cur:
        got = cur.execute(
            f"SELECT so.name, s.key, {queries._FEED} AS feed FROM series s JOIN source so USING (source_id)",
            {"split": json.dumps(completeness.split_sources()), "parts": json.dumps(completeness.parts())},
        ).fetchall()
    assert {(r["name"], r["key"]): r["feed"] for r in got} == PARTS
    names = {k: rule_of(k[0], f).how for k, f in PARTS.items()}
    assert {f for k, f in PARTS.items() if names[k] == "once"} == {"rivers", "outages"}


def test_a_daily_part_waits_until_it_usually_comes_and_then_a_gap_shows(db, store):
    """The evening run brings the day before at about 20:00, the report two days later."""
    from soca_fm.api import missing
    from soca_fm.auth import Access
    from soca_fm.completeness import hours

    quick, daily = "entsoe:si:load_actual", "entsoe:si:sched_AT_to_si"
    live, report = "spin:live:total:live_incidents_1h", "spin:si:fire:incidents"
    river = "arso:hydro:surface:3850:water_level_cm:hourly"
    ids = {
        quick: store("entsoe", quick, days=range(1, 40)),
        daily: store("entsoe", daily, days=range(2, 40)),
        live: store("sos112", live, days=range(1, 40)),
        report: store("sos112", report, days=range(2, 40), per_day=1, period="1 day"),
        river: store("arso_hydro", river, days=range(4, 40)),  # the pages are not asked any more
    }
    noon = NOW.replace(hour=12)
    db.execute(
        "INSERT INTO completeness_feed SELECT source_id, '', 99999999, 'guess' FROM source WHERE name = 'arso_hydro'"
    )  # as it was before the source was divided
    count.run(db, "night", noon)
    assert db.execute("SELECT count(*) FROM completeness_feed WHERE feed = ''").fetchone() == (0,)
    usual = {"si": 1, "daily": 20, "live": 1, "report": 27, "rivers": 1}

    def night(now):
        """A night's count when it is known how late each feed is."""
        db.execute("DELETE FROM completeness_behind")
        db.execute(
            """UPDATE completeness SET seen_at = start::timestamptz,
                      done_at = CASE WHEN start < %s THEN ((start + 1)::timestamp AT TIME ZONE 'Europe/Ljubljana')
                                     + make_interval(hours => (%s::jsonb ->> feed)::int) END""",
            [ago(4), json.dumps(usual)],
        )
        assert count.run(db, "night", now)["failed"] == []
        return {(k[1], k[3]): r["missing"] for k, r in rows(db).items() if r["missing"]}

    assert night(noon) == {}  # what is not here is not due yet
    assert dict(db.execute("SELECT DISTINCT feed, delay_from FROM completeness_feed").fetchall())["daily"] == "learned"

    # the evening run fails: before its usual time nothing is said, after it the day before is missing
    evening = NOW.replace(hour=19)
    assert ("daily", ago(1)) not in night(evening)
    late = night(evening + dt.timedelta(hours=4))
    assert late[("daily", ago(1))] == 24 and ("report", ago(1)) not in late
    # the report of yesterday should be here by tomorrow noon; the rivers owe nothing
    tomorrow = night(noon + dt.timedelta(days=1))
    assert tomorrow[("report", ago(1))] == 1 and not [k for k in tomorrow if k[0] == "rivers"]

    # by the hour: a gap in the quick series shows, the slow ones only wait
    source = dict(db.execute("SELECT name, source_id FROM source").fetchall())
    to = NOW.replace(minute=0, second=0, microsecond=0)
    for key in (quick, live):
        store.put(
            ids[key],
            [to - dt.timedelta(hours=h) for h in range(1, 40) if to - dt.timedelta(hours=h) >= _midnight() and h != 5],
        )
    db.execute("DELETE FROM completeness_behind")
    for name, feed, behind in (
        ("entsoe", "si", 1),
        ("entsoe", "daily", 40),
        ("sos112", "live", 1),
        ("sos112", "report", 50),
    ):
        for h in range(1, hours.RUNS + 1):
            db.execute(
                "INSERT INTO completeness_behind VALUES (%s, %s, %s, %s)",
                [source[name], feed, NOW - dt.timedelta(hours=h), behind * 3600],
            )
    assert count.run(db, "hour", NOW)["failed"] == []
    body = missing.last_day(db, Access.system(), NOW)
    short = {(r["source"], r["feed"]): [c["start"] for c in r["cells"] if c["missing"]] for r in body["rows"]}
    assert short == {("entsoe", "si"): [to - dt.timedelta(hours=5)], ("sos112", "live"): [to - dt.timedelta(hours=5)]}


def test_the_daily_mean_of_the_lake_is_judged_by_days_only(db, store):
    """It carries the first hour of its day and is written when the day is over."""
    from soca_fm.api import missing
    from soca_fm.auth import Access
    from soca_fm.completeness import hours

    live, mean = "soca:cerknica:area:live", "soca:cerknica:level:daily"
    store("arso_hydro", live, days=range(0, 40))
    # yesterday's is here, that of the day before is not
    daily = store("arso_hydro", mean, days=[1, *range(3, 40)], per_day=1, period="1 day")
    source = db.execute("SELECT source_id FROM source WHERE name = 'arso_hydro'").fetchone()[0]

    def last_day():
        assert count.run(db, "hour", NOW)["failed"] == []
        return {r["feed"]: r["cells"] for r in missing.last_day(db, Access.system(), NOW)["rows"]}

    for feed, behind in (("cerknica", 1), ("cerknica_daily", 40)):
        for h in range(1, hours.RUNS + 1):
            db.execute(
                "INSERT INTO completeness_behind VALUES (%s, %s, %s, %s)",
                [source, feed, NOW - dt.timedelta(hours=h), behind * 3600],
            )
    shown = last_day()
    assert any(c["due"] for c in shown["cerknica"])
    assert not any(c["due"] or c["missing"] for cells in shown.values() for c in cells if cells is not shown["cerknica"])
    assert not any(c["missing"] for c in shown["cerknica"])

    count.run(db, "night", NOW)
    short = db.execute(
        "SELECT start, due, came FROM completeness_gap WHERE series_id = %s AND unit = 'day' ORDER BY start", [daily]
    ).fetchall()
    assert short == [(NOW.date() - dt.timedelta(days=2), 1, 0)]


def _midnight():
    return dt.datetime.combine(NOW.astimezone(ZONE).date(), dt.time(), ZONE)


def test_a_feed_of_passing_series_is_judged_by_its_hours(db, store):
    store("nap", "nap:fcd:1:travelTime", days=range(1, 20), access="restricted")
    store("nap", "nap:fcd:2:travelTime", days=[1, 2, 3], per_day=12, access="restricted")
    store("nap", "nap:roadworks:1:n", days=range(1, 20), access="restricted")
    count.run(db, "night", NOW)
    got = rows(db)
    assert {k[1] for k in got} == {"fcd"}  # counts of events are not judged by time
    day = got["nap", "fcd", "restricted", ago(2)]
    assert (day["series"], day["due"], day["came"]) == (1, 24, 24)


def test_an_imbalance_is_either_up_or_down_and_a_run_that_brings_neither_is_a_gap(db, store):
    ids = [store("entsoe", f"entsoe:si:{k}", days=[]) for k in ("imbalance_volume:up", "imbalance_volume:down")]
    price = store("entsoe", "entsoe:si:mfrr_price:up", days=[])
    for d in range(1, 40):
        if d == 5:  # the evening run brought nothing
            continue
        day = dt.datetime.combine(ago(d), dt.time(), ZONE).astimezone(dt.UTC)
        quarters = [day + n * dt.timedelta(minutes=15) for n in range(96)]
        up = quarters[: 7 * (d % 5)]  # another share each day
        store.put(ids[0], up)
        store.put(ids[1], quarters[len(up) :])
        store.put(price, quarters[: 96 - 11 * (d % 3)])
    count.run(db, "night", NOW)
    got = {k[3]: (k[1], r["missing"]) for k, r in rows(db).items() if r["missing"]}
    assert got == {ago(5): ("balancing", 24)}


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


def test_the_months_of_an_archive_being_fetched_are_counted_each_night(db, store, monkeypatch):
    from soca_fm.jobs import downloads

    for name in ("arhiv", "drug"):
        store(name, f"{name}:a", days=range(1, 900), per_day=1, period="1 day")
    plan = [{"source": "arhiv", "parts": {"missing": 3}}, {"source": "drug", "parts": {"missing": 0}}]
    plan.append({"source": "drug", "parts": None})
    monkeypatch.setattr(downloads, "history", lambda: {"downloads": plan})
    assert count.run(db, "history", NOW)["history"] == 2
    tomorrow = NOW + dt.timedelta(days=1)
    assert count.run(db, "history", tomorrow)["history"] == 0  # no new file
    for name in ("arhiv", "drug"):
        db.execute(
            """INSERT INTO ingest_file (path, source_id, loaded_at, status)
               SELECT %s, source_id, %s, 'loaded' FROM source WHERE name = %s""",
            [f"{name}.parquet", NOW + dt.timedelta(hours=1), name],
        )
    assert count.run(db, "history", NOW + dt.timedelta(hours=2))["history"] == 0  # counted this night
    assert count.run(db, "history", tomorrow)["history"] == 1  # the other one waits its 30 days
    monkeypatch.setattr(downloads, "history", lambda: 1 / 0)
    assert count.being_fetched() == set() and count.run(db, "history", tomorrow)["failed"] == []


def test_a_new_rule_counts_the_months_of_a_source_from_the_beginning(db, store, monkeypatch, capsys):
    for i in range(3):  # with two whole years without a value: no file of them yet
        gone = range(3000, 4000)
        store("arhiv", f"arhiv:{i}", days=[d for d in range(1, 5000) if d not in gone], per_day=1, period="1 day")
    store("drug", "drug:a", days=range(1, 100))
    assert count.run(db, "history", NOW)["history"] == 2

    def missing():
        return sum(r["missing"] for k, r in rows(db, "month").items() if k[0] == "arhiv")

    before = missing()
    assert before > 2000
    was = db.execute("SELECT counted_at FROM completeness_history ORDER BY source_id").fetchall()
    monkeypatch.setattr(count, "rule_of", lambda source, feed: Feed("once"))
    assert count.run(db, "history", NOW)["history"] == 0 and missing() == before  # nobody asked for it
    # stopped after one part: what was counted before stays, and the next night goes on by itself
    monkeypatch.setattr(count, "MANY", 1)
    calls = iter([False, False, False, True])
    guard = count.Guard()
    monkeypatch.setattr(guard, "stop", lambda: next(calls, True))
    count.run(db, "history", NOW, source="arhiv", again=True, guard=guard)
    assert missing() == before and db.execute("SELECT count(*) FROM completeness_part").fetchone()[0] > 0
    # asked for again in the middle: from the beginning, nothing twice
    later = NOW + dt.timedelta(hours=1)
    assert count.run(db, "history", later, source="arhiv", again=True)["history"] == 1
    assert 0 < missing() < before
    assert {r["series"] for k, r in rows(db, "month").items() if k[0] == "arhiv"} <= {0, 3}
    now_ = db.execute("SELECT counted_at FROM completeness_history ORDER BY source_id").fetchall()
    assert sum(a != b for a, b in zip(was, now_, strict=True)) == 1  # the other source was left alone
    with pytest.raises(SystemExit):
        count.main(["history", "--again"])
    assert "--source" in capsys.readouterr().err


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


# ------------------------------------------------------------------ what a night must not do
def test_a_long_history_goes_on_where_it_stopped_and_blocks_nobody(db, store, monkeypatch):
    """Counted in parts that stay: each night one part of the long source, and the others get their turn."""
    for k in "abc":
        store("dolg", f"dolg:{k}", days=[d for d in range(1, 200) if d != 100], per_day=1, period="1 day")
    store("kratek", "kratek:a", days=range(1, 200), per_day=1, period="1 day")
    monkeypatch.setattr(count, "PART", 200)  # a series and no more

    class OnePart(count.Guard):
        left = 1

        def stop(self):
            self.left -= 1
            return self.left < 0

    def night(n, parts):
        g = OnePart()
        g.left = parts + 2  # before the source and before the first part it is asked as well
        return count.run(db, "history", NOW + dt.timedelta(days=n), guard=g)["history"]

    assert night(0, 1) == 0 and rows(db, "month") == {}  # nothing is shown of half a count
    assert db.execute("SELECT count(*) FROM completeness_part").fetchone()[0] > 0
    assert night(1, 1) == 1  # the short one was never tried: its turn is before the rest of the long one
    assert {k[0] for k in rows(db, "month")} == {"kratek"}
    done = [night(n, 1) for n in range(2, 6)]
    assert sum(done) == 1
    long = {k[3]: r for k, r in rows(db, "month").items() if k[0] == "dolg"}
    assert sum(r["missing"] for r in long.values()) == 3 and max(r["series"] for r in long.values()) == 3
    assert db.execute("SELECT count(*) FROM completeness_part").fetchone()[0] == 0


def test_a_history_that_fails_waits_behind_the_others(db, store, monkeypatch):
    store("a_broken", "a_broken:a", days=range(1, 200), per_day=1, period="1 day")
    store("b_good", "b_good:a", days=range(1, 200), per_day=1, period="1 day")
    order, real = [], count.count_part

    def part(conn, some, this):
        order.append(some[0].source)
        if some[0].source == "a_broken":
            conn.execute("SELECT 1/0")
        real(conn, some, this)

    monkeypatch.setattr(count, "count_part", part)
    assert count.run(db, "history", NOW)["failed"] == ["a_broken, history, 1 series"]
    store("c_new", "c_new:a", days=range(1, 200), per_day=1, period="1 day")
    count.run(db, "history", NOW + dt.timedelta(days=1))
    assert order == ["a_broken", "b_good", "c_new", "a_broken"]


def test_places_stay_together_in_a_part(monkeypatch):
    def s(i, place, n):
        day = dt.date(2020, 1, 1)
        return count.Series(
            i,
            f"x:{i}",
            1,
            "x",
            "public",
            None,
            place,
            n,
            day,
            day,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            False,
            None,
        )

    monkeypatch.setattr(count, "PART", 10)
    own = [s(1, 7, 6), s(2, 7, 6), s(3, 8, 6), s(4, None, 6), s(5, None, 6)]
    parts, after = [], None
    while some := count.part_of(own, after, dt.date(2026, 1, 1)):
        parts.append([x.id for x in some])
        after = count._key(some[-1])
    assert sorted(sum(parts, [])) == [1, 2, 3, 4, 5] and [1, 2] in parts


def test_each_query_has_a_limit_and_a_slow_one_is_given_up(db, store, monkeypatch):
    store("vzorec", "vzorec:a", days=range(1, 40))
    seen = []
    monkeypatch.setattr(
        count,
        "count_days",
        lambda conn, *a, **k: seen.append(conn.execute("SHOW statement_timeout").fetchone()[0]) or 1,
    )
    count.run(db, "hour", NOW)
    count.run(db, "night", NOW)
    assert seen == ["1min", "10min"]
    monkeypatch.setitem(count.LIMIT, "hour", "50ms")
    monkeypatch.setattr(count, "count_days", lambda conn, *a, **k: conn.execute("SELECT pg_sleep(5)"))
    assert count.run(db, "hour", NOW)["failed"] == ["vzorec"]


def test_it_gives_way(db, store, monkeypatch):
    store("vzorec", "vzorec:a", days=range(1, 40))
    out = count.run(db, "night", NOW, guard=count.Guard(busy=lambda: "backup"))
    assert (out["series"], out["history"], out["why"]) == (0, 0, "backup is running")
    slow = count.Guard()
    slow.pulled.set()
    assert count.run(db, "night", NOW, guard=slow)["why"] == "the API got slow"
    assert "stale_means" in count.OTHERS and "backup" in count.OTHERS
    # the hourly run does nothing while the night's is at work, not even a connection
    monkeypatch.setattr(
        count, "others_running", lambda names=(): "completeness_night" if "completeness_night" in names else None
    )
    monkeypatch.setattr(count.db, "connect", lambda: pytest.fail("asked the database"))
    assert count.main(["hour"]) == 0


def test_a_failure_is_told_also_when_time_is_up_but_not_what_the_brake_cancelled(db, store, monkeypatch):
    store("vzorec", "vzorec:a", days=range(1, 40))
    monkeypatch.setitem(count.LIMIT, "night", "50ms")
    monkeypatch.setattr(count, "count_days", lambda conn, *a, **k: conn.execute("SELECT pg_sleep(5)"))
    out = count.run(db, "night", NOW, minutes=0)
    assert (out["failed"], out["why"]) == (["vzorec"], "time is up")

    def cancelled(conn, *a, **k):
        guard.pulled.set()
        conn.execute("SELECT pg_sleep(5)")

    guard = count.Guard()
    monkeypatch.setattr(count, "count_days", cancelled)
    out = count.run(db, "night", NOW, guard=guard)
    assert (out["failed"], out["why"]) == ([], "the API got slow")


def test_rows_that_are_not_made_any_more_go(db, store):
    """A series that became restricted must leave the public rows at the next count."""
    sid = store("vzorec", "vzorec:a", days=range(1, 40))
    count.run(db, "night", NOW)
    assert {k[2] for k in rows(db)} == {"public"} == {k[2] for k in rows(db, "month")}
    db.execute("UPDATE series SET access_class = 'restricted' WHERE series_id = %s", [sid])
    count.run(db, "hour", NOW)
    assert {k[2] for k in rows(db)} == {"restricted"} and rows(db, "month") == {}  # the old days and months as well
    count.run(db, "night", NOW)
    assert {k[2] for k in rows(db)} == {"restricted"} == {k[2] for k in rows(db, "month")}


# ------------------------------------------------------------------ the page of missing data
def test_the_page_counts_only_what_the_caller_may_see(db, store):
    """One source with a public and a restricted series; only the restricted one has a gap."""
    from soca_fm.api import missing, models
    from soca_fm.auth import Access

    everyone, visitor = Access.system(), Access.anonymous()

    store("vzorec", "vzorec:open", days=range(1, 60))
    store("vzorec", "vzorec:shut", days=[d for d in range(1, 60) if d != 5], access="restricted")
    count.run(db, "night", NOW)
    today = NOW.astimezone(ZONE).date()
    for span, unit in missing.SPANS.items():
        seen = {}
        for who, access in (("all", everyone), ("visitor", visitor)):
            body = missing.overview(db, access, span, NOW)
            models.OpsMissing.model_validate(body)
            assert body["unit"] == unit and body["starts"][-1] <= today < missing.next_cell(body["starts"][-1], unit)
            (row,) = body["rows"]
            assert {c["start"] for c in row["cells"]} <= set(body["starts"])
            seen[who] = row
        if span != "all":  # the month that runs is not in the history yet
            assert seen["all"]["missing"] == 24 and sum(c["whole"] for c in seen["all"]["cells"]) == 0
        assert seen["visitor"]["missing"] == 0 and seen["visitor"]["complete"]
        assert max(c["series"] for c in seen["visitor"]["cells"]) == 1

    span = ("vzorec", "", "day", today - dt.timedelta(days=10), today + dt.timedelta(days=1))
    near = missing.detail(db, everyone, *span)
    models.OpsMissingDetail.model_validate(near)
    assert [(p["name"], p["missing"], [c["start"] for c in p["cells"]]) for p in near["places"]] == [
        ("vzorec:shut", 24, [ago(5)])
    ]
    assert missing.detail(db, visitor, *span)["places"] == []
    assert missing.detail(db, everyone, "no_such", *span[1:]) is None
    db.execute("UPDATE series SET access_class = 'restricted'")
    assert missing.detail(db, visitor, *span) is None  # as if it did not exist
    assert missing.overview(db, visitor, "month", NOW)["rows"] == []


def test_the_page_tells_when_the_last_count_ran(db, store):
    from soca_fm.api import missing
    from soca_fm.auth import Access

    at = lambda who: missing.overview(db, who, "month", NOW)["counted_at"]  # noqa: E731
    everyone, visitor = Access.system(), Access.anonymous()
    store("vzorec", "vzorec:shut", days=range(1, 60), access="restricted")
    assert at(everyone) is None
    count.run(db, "night", NOW)
    assert at(everyone) == NOW
    later = NOW + dt.timedelta(hours=1)
    count.run(db, "hour", later)  # the same days, counted again
    assert at(everyone) == later and at(visitor) is None


def test_the_axis_has_no_holes():
    from soca_fm.api.missing import axis

    d = dt.date
    assert axis(d(2026, 3, 28), d(2026, 3, 31), "day") == [d(2026, 3, 28), d(2026, 3, 29), d(2026, 3, 30)]
    assert axis(d(2026, 12, 30), d(2027, 1, 5), "week") == [d(2026, 12, 28), d(2027, 1, 4)]
    assert axis(d(2025, 11, 9), d(2026, 2, 1), "month") == [d(2025, 11, 1), d(2025, 12, 1), d(2026, 1, 1)]
    assert len(axis(d(1500, 1, 1), d(2026, 1, 1), "year")) == 400


def test_a_source_for_admins_only_is_nowhere_for_an_operator(db, store, caplog):
    """D-202: not in the rows, the sums, the axis, the time of the last count or the log of the job (operators read it)."""
    from soca_fm import admins_only
    from soca_fm.api import missing
    from soca_fm.auth import Access

    (name,) = admins_only.NAMES
    store("vzorec", "vzorec:a", days=range(1, 60))
    admin, operator = (
        Access.system(),
        Access(user_id=1, role="operator", scopes=frozenset({"read", "ops"}), via="session"),
    )
    today = NOW.astimezone(ZONE).date()
    near = ("", "day", today - dt.timedelta(days=10), today)
    count.run(db, "night", NOW)
    before = [missing.overview(db, operator, span, NOW) for span in missing.SPANS]

    store(name, f"{name}:shut", days=[d for d in range(1, 900) if d != 5], access="internal")
    sid = db.execute("SELECT source_id FROM source WHERE name = %s", [name]).fetchone()[0]
    db.execute("UPDATE source SET access_class = 'internal' WHERE source_id = %s", [sid])
    with caplog.at_level("INFO"):
        count.run(db, "night", NOW)
    assert "a source for admins only" in caplog.text and name not in caplog.text
    after = [missing.overview(db, operator, span, NOW) for span in missing.SPANS]
    for a, b in zip(before, after, strict=True):
        assert {k: v for k, v in a.items() if k != "counted_at"} == {k: v for k, v in b.items() if k != "counted_at"}
    assert missing.detail(db, operator, name, *near) is None
    # nor does the token of an admin show it
    token = Access(
        user_id=2, role="admin", via="token", classes=admin.classes, everything=True, left_out=frozenset({sid})
    )
    assert name not in str(missing.overview(db, token, "all", NOW)) and missing.detail(db, token, name, *near) is None
    assert name in str(missing.overview(db, admin, "month", NOW)) and missing.detail(db, admin, name, *near)["places"]


# ------------------------------------------------------------------ why data are missing
@pytest.mark.parametrize(
    ("counts", "runs", "code"),
    [
        ((9, 1, 0, 0), (24, 24, 0), "not_loaded"),  # ours, whatever the download did
        ((0, 9, 0, 0), (24, 10, 0), "not_run"),
        ((0, 9, 0, 0), (24, 24, 12), "failed"),
        ((0, 9, 0, 0), (24, 24, 1), "not_given"),
        ((0, 9, 0, 0), None, "not_in_files"),
        ((0, 0, 0, 9), (24, 24, 0), "unknown"),  # nobody looked into the files: no guess
        ((0, 0, 0, 9), None, "unknown"),
        ((1, 3, 0, 9), (24, 24, 0), "unknown"),
        ((0, 4, 9, 0), (24, 24, 0), "unreadable"),  # the provider is not blamed for a file we cannot read
    ],
)
def test_a_reason_is_only_what_our_records_prove(counts, runs, code):
    from soca_fm.completeness.reasons import why

    assert why(*counts, runs)["code"] == code


def test_the_runs_of_a_day_are_counted_from_the_journal():
    from soca_fm.completeness.reasons import runs_of

    day = dt.date(2026, 12, 20)
    begin = dt.datetime.combine(day, dt.time(), ZONE).timestamp()
    journal = [{"job": "vzorec", "started": begin + 3600 * h, "exit": int(h == 3)} for h in range(-2, 30) if h != 5]
    journal += [{"job": "other", "started": begin + 60, "exit": 1}]
    now = NOW
    assert runs_of(journal, "vzorec", 3600, day, 0, now) == (24, 23, 1)
    assert runs_of(journal, "vzorec", 3600, day, 2 * 3600, now) == (26, 25, 1)  # due two hours after the day
    assert runs_of(journal, "vzorec", 3600, day - dt.timedelta(days=1), 0, now) is None  # before the journal begins
    assert runs_of([], "vzorec", 3600, day, 0, now) is None


def test_the_night_looks_a_gap_up_in_the_files(db, store, monkeypatch, tmp_path):
    """Gaps of the day before yesterday: in a file the loader refused, nowhere, and beside files nobody can read."""
    import os

    import pyarrow as pa
    import pyarrow.parquet as pq

    from soca_fm.api import missing, models
    from soca_fm.auth import Access
    from soca_fm.completeness import reasons
    from soca_fm.store import loader

    monkeypatch.setattr(loader, "data_dir", lambda: tmp_path)
    day = ago(2)
    begin = dt.datetime.combine(day, dt.time(), ZONE)
    whole = [d for d in range(1, 40) if d != 2]
    ids = {k: store("vzorec", f"vzorec:{k}", days=whole) for k in ("in", "out")}
    broken = store("okvara", "okvara:a", days=whole)
    store("stara", "stara:a", days=whole)

    def file(source, rows, status, name="a", late=30):
        sid = db.execute("SELECT source_id FROM source WHERE name = %s", [source]).fetchone()[0]
        path = f"raw/{source}/{name}.parquet"
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        if rows is None:
            (tmp_path / path).write_bytes(b"no parquet")
        else:
            pq.write_table(
                pa.table(dict(zip(("series_id", "timestamp", "value"), zip(*rows, strict=True), strict=True))),
                tmp_path / path,
            )
        at = begin + dt.timedelta(hours=late)
        os.utime(tmp_path / path, (at.timestamp(), at.timestamp()))
        if status is None:  # it waits for the loader
            return
        span = [begin, begin + dt.timedelta(hours=23)] if status == "loaded" else [None, None]
        db.execute(
            """INSERT INTO ingest_file (path, source_id, sha256, status, first_ts, last_ts, loaded_at, mtime, bytes, host)
               VALUES (%s, %s, 'x', %s, %s, %s, now(), %s, %s, 'test')""",
            [path, sid, status, *span, at, (tmp_path / path).stat().st_size],
        )

    hours = [begin.astimezone(dt.UTC) + dt.timedelta(hours=h) for h in range(24)]
    twice = [("vzorec:in", t, 1.0) for t in hours] * 2  # the same instant twice is one value
    file(
        "vzorec",
        [*twice, ("vzorec:out", hours[0], None), ("vzorec:out", hours[0] - dt.timedelta(hours=1), 2.0)],
        "failed",
    )
    file("okvara", None, "failed")
    file("stara", None, "loaded")  # what was loaded is in the database: nothing is hidden in it
    file("stara", None, "failed", "b", late=-10)  # older than the day
    monkeypatch.setattr(reasons, "job_of", lambda name: ("vzorec", 3600.0) if name == "vzorec" else None)
    journal = [{"job": "vzorec", "started": begin.timestamp() + 3600 * h, "exit": 0} for h in range(-30, 90)]
    monkeypatch.setattr(reasons, "_journal", lambda: journal)
    out = count.run(db, "night", NOW)
    assert out["failed"] == [] and out["explained"] == 4
    got = dict(db.execute("SELECT series_id, in_files FROM completeness_check WHERE start = %s", [day]).fetchall())
    assert (got[ids["in"]], got[ids["out"]], got[broken]) == (24, 0, None)

    everyone = Access.system()
    body = missing.overview(db, everyone, "month", NOW)
    models.OpsMissing.model_validate(body)
    whys = {r["source"]: next(c["why"] for c in r["cells"] if c["start"] == day) for r in body["rows"]}
    assert whys["okvara"]["code"] == "unreadable" and whys["stara"]["code"] == "not_in_files"
    near = missing.detail(db, everyone, "vzorec", "", "day", day, day + dt.timedelta(days=1))
    models.OpsMissingDetail.model_validate(near)
    assert {p["name"]: p["cells"][0]["why"]["code"] for p in near["places"]} == {
        "vzorec:in": "not_loaded",
        "vzorec:out": "not_given",
    }
    # a file that came later and waits for the loader is found the next night
    file("vzorec", [("vzorec:out", t, 1.0) for t in hours], None, "c")
    count.run(db, "night", NOW)
    assert db.execute("SELECT in_files FROM completeness_check WHERE series_id = %s", [ids["out"]]).fetchone()[0] == 24
    # nobody learns of a gap, or of the runs, of a source they may not see
    db.execute("UPDATE series SET access_class = 'restricted'")
    db.execute("UPDATE source SET access_class = 'restricted'")
    from soca_fm.store.queries import missing as queries

    span = (day, day + dt.timedelta(days=1))
    assert queries.lookups(db, Access.anonymous(), *span) == [] and queries.runs(db, Access.anonymous(), *span) == {}


def test_a_place_tells_what_is_missing_of_its_series(db, store):
    from soca_fm.api import missing, models
    from soca_fm.auth import Access

    day = ago(3)
    whole = [d for d in range(1, 40) if d != 3]
    good, bad = store("vzorec", "vzorec:good", days=range(1, 40)), store("vzorec", "vzorec:bad", days=whole)
    db.execute(
        "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('t', 't', 't', 'point') ON CONFLICT DO NOTHING"
    )
    place = db.execute(
        "INSERT INTO entity (type, name, access_class) VALUES ('t', 'Vzorec', 'public') RETURNING entity_id"
    ).fetchone()[0]
    db.execute("UPDATE series SET entity_id = %s WHERE series_id = ANY(%s)", [place, [good, bad]])
    assert count.run(db, "night", NOW)["failed"] == []

    body = missing.at_place(db, Access.system(), place, NOW)
    models.OpsMissingAt.model_validate(body)
    assert body["judged"] == 2 and [s["series_id"] for s in body["series"]] == [bad]
    assert [(c["start"], c["missing"]) for c in body["series"][0]["cells"]] == [(day, 24)]
    assert day not in body["series"][0]["waiting"]
    assert missing.at_place(db, Access.system(), 987654321, NOW) is None

    db.execute("UPDATE series SET access_class = 'restricted' WHERE series_id = %s", [bad])
    seen = missing.at_place(db, Access.anonymous(), place, NOW)
    assert seen["judged"] == 1 and seen["series"] == []  # not even that there is another one
    db.execute("UPDATE entity SET access_class = 'restricted' WHERE entity_id = %s", [place])
    assert missing.at_place(db, Access.anonymous(), place, NOW) is None


def test_a_feed_that_is_one_place_has_its_name(db, store, monkeypatch):
    from soca_fm import completeness
    from soca_fm.api import missing, models
    from soca_fm.auth import Access

    monkeypatch.setattr(completeness, "split_sources", lambda: {"vzorec": 2})
    db.execute(
        "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('t', 't', 't', 'point') ON CONFLICT DO NOTHING"
    )
    place = {
        name: db.execute(
            "INSERT INTO entity (type, name, access_class) VALUES ('t', %s, %s) RETURNING entity_id", [name, access]
        ).fetchone()[0]
        for name, access in (("Prvi", "public"), ("Drugi", "public"), ("Zaprti", "restricted"))
    }
    at = {"one:a": "Prvi", "one:b": "Prvi", "two:a": "Prvi", "two:b": "Drugi", "half:a": "Prvi", "half:b": None}
    at |= {"none:a": None, "closed:a": "Zaprti"}
    for key, name in at.items():
        series = store("vzorec", f"vzorec:{key}", days=range(1, 40))
        db.execute("UPDATE series SET entity_id = %s WHERE series_id = %s", [place.get(name), series])
    store("cel", "cel:a", days=range(1, 40))
    assert count.run(db, "night", NOW)["failed"] == []

    def names(who):
        body = missing.overview(db, who, "month", NOW)
        models.OpsMissing.model_validate(body)
        return {r["feed"] or r["source"]: r["place_name"] for r in body["rows"]}

    nameless = {"two": None, "half": None, "none": None, "cel": None}
    assert names(Access.system()) == {**nameless, "one": "Prvi", "closed": "Zaprti"}
    assert names(Access.anonymous()) == {**nameless, "one": "Prvi", "closed": None}  # the series is public, its place is not


# ------------------------------------------------------------------ the last 24 hours
def test_the_last_hours_are_judged_by_the_same_hours_of_the_week_before(db, store):
    from soca_fm.api import missing, models
    from soca_fm.auth import Access
    from soca_fm.completeness import hours

    to = NOW.replace(minute=0, second=0, microsecond=0)
    ids = {k: store("vzorec", f"vzorec:{k}", days=[]) for k in ("gap", "night", "whole")}
    back = range(8 * 24)  # hours before the last whole hour
    values = {
        "whole": back,
        "gap": [h for h in back if h not in (5, 6)],
        "night": [h for h in back if (to - dt.timedelta(hours=h + 1)).hour >= 12],  # never brings anything before noon
    }
    for name, some in values.items():
        for h in some:
            at = to - dt.timedelta(hours=h + 1) + dt.timedelta(minutes=10)
            db.execute("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, 1, 0)", [ids[name], at])
        db.execute(
            "UPDATE series SET first_ts = %s, last_ts = %s, n_obs = 1 WHERE series_id = %s",
            [to - dt.timedelta(days=9), to, ids[name]],
        )

    everyone = Access.system()
    assert count.run(db, "hour", NOW)["failed"] == []
    assert missing.last_day(db, everyone, NOW)["rows"] == []  # nobody knows yet how late the feed is
    source = db.execute("SELECT source_id FROM source WHERE name = 'vzorec'").fetchone()[0]

    def seen(behind_h):
        db.execute("DELETE FROM completeness_behind")
        for h in range(1, hours.RUNS + 1):
            db.execute(
                "INSERT INTO completeness_behind VALUES (%s, '', %s, %s)",
                [source, NOW - dt.timedelta(hours=h), behind_h * 3600],
            )

    seen(1)
    assert count.run(db, "hour", NOW)["failed"] == []
    body = missing.last_day(db, everyone, NOW)
    models.OpsMissingHours.model_validate(body)
    (row,) = body["rows"]
    short = {
        (to - c["start"]) // dt.timedelta(hours=1) - 1: (c["missing"], c["silent"])
        for c in row["cells"]
        if c["missing"]
    }
    assert short == {5: (1, 1), 6: (1, 1)}  # not the silent mornings of the second series
    assert [c["due"] for c in row["cells"]][-1] == 0  # the last hour may still come
    near = missing.last_day_of(db, everyone, "vzorec", "", NOW)
    models.OpsMissingHoursOf.model_validate(near)
    assert [(p["name"], p["missing"], len(p["cells"])) for p in near["places"]] == [("vzorec:gap", 2, 2)]
    assert missing.last_day_of(db, everyone, "nobody", "", NOW) is None

    seen(30)  # a feed that comes once a day: only its days are judged
    assert count.run(db, "hour", NOW)["failed"] == []
    assert missing.last_day(db, everyone, NOW)["rows"] == []

    seen(1)
    db.execute("UPDATE series SET access_class = 'restricted'")
    db.execute("UPDATE source SET access_class = 'restricted'")
    assert count.run(db, "hour", NOW)["failed"] == []
    assert missing.last_day(db, everyone, NOW)["rows"] != []
    assert missing.last_day(db, Access.anonymous(), NOW)["rows"] == []
    assert missing.last_day_of(db, Access.anonymous(), "vzorec", "", NOW) is None


def test_the_end_of_an_archive_read_once_is_white_and_said_so(db, store):
    from soca_fm.api import missing, models
    from soca_fm.auth import Access

    for name, end in (("a", 6), ("b", 5), ("c", 4)):  # the stations were asked one after another
        store(
            "arso_meteo", f"arso:meteo:halfhourly:{name}:x", days=[d for d in range(end, 60) if (name, d) != ("a", 9)]
        )
    assert count.run(db, "night", NOW)["failed"] == []
    body = missing.overview(db, Access.system(), "month", NOW)
    models.OpsMissing.model_validate(body)
    (row,) = body["rows"]
    assert (row["delay_from"], row["delay_h"]) == ("once", None)
    assert [c["start"] for c in row["cells"] if c["missing"]] == [ago(9)]  # the real hole, and nothing after the ends
    assert [c["why"]["code"] for c in row["cells"] if c["start"] > ago(4)] == ["not_asked"] * 4


def test_an_archive_has_a_row_for_each_of_its_steps_and_says_that_it_is_still_being_fetched(db, store):
    from soca_fm.api import missing, models
    from soca_fm.auth import Access

    everyone = Access.system()
    store("arso_meteo", "arso:meteo:halfhourly:a:x", days=[d for d in range(5, 60) if d != 9], per_day=48)
    store("arso_meteo", "arso:meteo:daily:a:x", days=range(5, 60), per_day=1, period="1 day")
    store("arhiv", "arhiv:a", days=range(1, 60))
    assert count.run(db, "night", NOW)["failed"] == []

    def download(command, here, total, activity="working", hours=0):
        return {
            "command": command,
            "source": command.split()[0],
            "activity": activity,
            "last_part": NOW.timestamp() - hours * 3600,
            "parts": here and {"missing": total - here, "total": total},
        }

    going = [
        download("arso_meteo --dataset daily --station-types 3", 50, 50),
        download("arso_meteo --dataset daily --station-types 1,2", 10, 100),
        download("arso_meteo --dataset monthly", 1, 70),
        download("arso_meteo --stations", 1, 9),  # of which step cannot be told
        download("arhiv --stations", None, 0),  # nobody knows how many parts there are
        download("not_here", 1, 5),  # the caller sees nothing of it
    ]
    for span in missing.SPANS:
        body = missing.overview(db, everyone, span, NOW, going)
        models.OpsMissing.model_validate(body)
        of = {(r["source"], r["feed"]): r for r in body["rows"]}
        assert set(of) == {("arhiv", ""), *(("arso_meteo", f) for f in ("daily", "halfhourly", "monthly"))}
        assert of["arso_meteo", "daily"]["fetching"] == {"missing": 90, "total": 150, "paused": False}
        assert of["arso_meteo", "monthly"]["fetching"] == {"missing": 69, "total": 70, "paused": False}
        assert of["arso_meteo", "monthly"]["first"] is None and of["arso_meteo", "monthly"]["cells"] == []
        assert of["arso_meteo", "halfhourly"]["fetching"] is None and of["arhiv", ""]["fetching"] is None
        assert not of["arso_meteo", "daily"]["complete"] and not of["arso_meteo", "monthly"]["complete"]
    held = "arso_meteo --dataset daily"
    for hours, more, paused in ((5, [], True), (1, [], False), (5, [download(held + " --end 2014", 1, 2)], False)):
        rows_ = missing.overview(db, everyone, "month", NOW, [download(held, 1, 9, "paused", hours), *more])["rows"]
        assert [r["fetching"]["paused"] for r in rows_ if r["feed"] == "daily"] == [paused]
    of = {r["feed"]: r for r in missing.overview(db, everyone, "month", NOW)["rows"] if r["source"] == "arso_meteo"}
    assert (of["daily"]["missing"], of["halfhourly"]["missing"]) == (0, 48) and of["daily"]["complete"]
    span = ("day", ago(20), ago(0))
    assert len(missing.detail(db, everyone, "arso_meteo", "halfhourly", *span)["places"]) == 1
    assert missing.detail(db, everyone, "arso_meteo", "daily", *span)["places"] == []
    assert missing.detail(db, everyone, "arso_meteo", "monthly", *span) is None
    assert missing.detail(db, everyone, "arso_meteo", "", *span) is None


def test_monthly_values_of_an_archive_are_not_missing_on_the_days_between(db, store):
    """The first of each month, but one."""
    sid = store("arso_meteo", "arso:meteo:monthly:a:x", days=[], per_day=1, period="1 mon")
    months = [dt.datetime(y, m, 1, tzinfo=dt.UTC) for y in (2023, 2024, 2025, 2026) for m in range(1, 13)]
    store.put(sid, [m for m in months if m < NOW and m != dt.datetime(2025, 5, 1, tzinfo=dt.UTC)])
    count.run(db, "night", NOW, days=60)
    assert sum(r["missing"] for r in rows(db).values()) == 0
    count.run(db, "history", NOW)
    assert [k[-1] for k, r in rows(db, "month").items() if r["missing"]] == [dt.date(2025, 5, 1)]


# ------------------------------------------------------------------ stations that are silent
def test_silent_stations_are_listed_until_they_speak_or_end(db, store, monkeypatch, tmp_path):
    import gzip

    from soca_fm.api import models, silent
    from soca_fm.auth import Access
    from soca_fm.ingest import common

    monkeypatch.setattr(common, "DATA_DIR", tmp_path)
    everyone = Access.system()
    db.execute(
        "INSERT INTO entity_type (code, name_en, name_sl, geom_kind) VALUES ('t', 't', 't', 'point') ON CONFLICT DO NOTHING"
    )

    def station(name, key, hours, *, source="arso_live", access="public", **more):
        place = db.execute(
            "INSERT INTO entity (type, name, access_class) VALUES ('t', %s, %s) RETURNING entity_id", [name, access]
        ).fetchone()[0]
        sid = store(source, key, place=place, days=[400], per_day=1, access=access)
        db.execute("UPDATE series SET official = true, meta = %s WHERE series_id = %s", [json.dumps(more), sid])
        db.execute("UPDATE series_latest SET ts = %s WHERE series_id = %s", [NOW - dt.timedelta(hours=hours), sid])
        return place

    def listed(access=everyone):
        body = silent.stations(db, access, NOW)
        models.OpsSilent.model_validate(body)
        return {s["name"]: s for s in body["stations"]}

    station("Reports", "arso:obs:GOOD:t", 1)
    gone = station("Gone", "arso:obs:GONE_X:t", 24 * 20)  # longer than the alerts wait, and never judged
    station("Mute", "arso:obs:MUTE:t", 30)
    station("Loads badly", "arso:obs:OURS:t", 30)
    station("Read once a day", "arso:hydro:groundwater:1:level", 30, silent_after_h=36)
    station("Reports river", "arso:hydro:surface:7:level", 1)
    station("Closed", "arso:obs:SHUT:t", 30, access="restricted")
    for n in (1, 2):
        station(f"Wind {n}", f"nap:wind:{n}:speed", 24 * n + 10, source="nap", access="restricted")
    station("An archive", "arso:meteo:daily:1:t", 9999, source="arso_meteo")

    seen = listed()
    assert list(seen) == ["Closed", "Loads badly", "Mute", None, "Gone"]  # the latest first
    assert {s["why"] for s in seen.values()} == {None}  # no file of the provider is here: nothing is claimed
    assert (seen[None]["silent"], seen[None]["of"], seen[None]["since"]) == (2, 2, NOW - dt.timedelta(hours=34))
    assert set(listed(Access.anonymous())) == {
        "Loads badly",
        "Mute",
        "Gone",
    }  # neither the closed ones nor their number

    old, new = ((NOW - dt.timedelta(hours=h)).astimezone(dt.UTC).strftime("%d.%m.%Y %H:%M UTC") for h in (30, 2))
    blocks = "".join(
        f"<metData><domain_meteosiId>{code}_</domain_meteosiId><valid_UTC>{at}</valid_UTC><t>{t}</t></metData>"
        for code, at, t in (("MUTE", new, ""), ("MUTE", old, "3"), ("OURS", new, "4"))
    )
    folder = tmp_path / "raw/arso_live/files/meteo/day"
    folder.mkdir(parents=True)
    for n in range(silent.ENOUGH):
        if n == silent.ENOUGH - 1:
            assert listed()["Gone"]["why"] is None  # too few files to say that it is in none
        at = (NOW - dt.timedelta(hours=n + 1)).astimezone(dt.UTC)
        (folder / f"meteo_{at:%Y%m%dT%H%M}.xml.gz").write_bytes(gzip.compress(f"<data>{blocks}</data>".encode()))
    assert {n: s["why"] for n, s in listed().items() if s["feed"] == "obs"} == {
        "Gone": "absent",
        "Mute": "empty",
        "Loads badly": None,  # it did bring values: the fault may be ours
        "Closed": "absent",
    }
    db.execute("UPDATE entity SET valid_to = %s WHERE entity_id = %s", [NOW.date() - dt.timedelta(days=3), gone])
    assert "Gone" not in listed()
