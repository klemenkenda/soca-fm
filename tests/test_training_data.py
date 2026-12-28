"""The data set for training (D-207): the judgement of the values, the choice among series, what stands beside a target."""

import datetime as dt
import json

import numpy as np
import pytest

from soca_fm.training_data import context, sets
from soca_fm.training_data.judge import Reason, copies, judge, stretches

H, D = sets.config()["steps"]["1h"], sets.config()["steps"]["1d"]
SPLIT = sets.config()["splits"]["b"]


def noise(n, seed=0):
    return np.random.default_rng(seed).normal(10, 3, n)


# ------------------------------------------------------------------ one series
def test_a_long_hole_cuts_a_series_and_both_sides_are_used():
    y = noise(12000)
    y[4000 : 4000 + H["hole"] + 1] = np.nan
    y[8000 : 8000 + H["hole"]] = np.nan  # as long as may be: it stays a gap
    assert judge(y, H).stretches == [(0, 4000), (4000 + H["hole"] + 1, 12000)]


def test_a_stretch_shorter_than_the_floor_is_no_example():
    y = noise(H["floor"] + 500)
    y[300 : 300 + H["hole"] + 1] = np.nan
    found = judge(y, H)
    assert found.stretches == [(300 + H["hole"] + 1, len(y))]
    assert found.used.sum() == len(y) - 301 - H["hole"]
    assert judge(noise(H["floor"] - 1), H).reason.code == "too_short"
    assert judge(noise(H["floor"]), H).reason is None


def test_readings_of_a_sensor_that_stands_still_are_taken_out():
    y = noise(5000)
    y[1000 : 1000 + H["still"]] = 7.0
    found = judge(y, H)
    assert found.reason is None and not found.known[1000 : 1000 + H["still"]].any()
    y[1000:4000] = 7.0
    assert judge(y, H).reason.code == "stuck"
    dry = noise(5000)
    dry[1000:4000] = 0.0
    assert judge(dry, H, zero_is_normal=True).reason is None


def test_what_is_no_series_says_what_it_is():
    monthly = np.full(3000, np.nan)
    monthly[::30] = noise(100)
    assert judge(monthly, D).reason.code == "samples"
    assert judge(np.repeat([1.0, 2.0], 1000), D).reason.code == "constant"
    assert judge(np.full(10, np.nan), D).reason.code == "gaps"
    thin = noise(4000)
    thin[np.random.default_rng(1).random(4000) < 0.45] = np.nan
    assert judge(thin, D).reason is None
    assert stretches(np.isfinite(thin), D["hole"], D["floor"], 0.9) == []


def test_copies_are_found_by_equal_values_not_by_common_zeros():
    a = noise(1000)
    rain, other = np.zeros(1000), np.zeros(1000)
    rain[::5], other[::5] = noise(200, 2), noise(200, 3)
    wild = a.copy()
    wild[5] = 1e300  # one impossible value does not make everything equal
    assert copies([0, 100], [a, a[100:]], 0.95, 365) == [(0, 1, 1.0)]
    assert copies([0, 0], [rain, other], 0.95, 365) == []
    assert copies([0, 0], [wild, noise(1000, 5)], 0.95, 365) == []


# ------------------------------------------------------------------ all of them
def series(id_, source="arso_hydro", quantity="discharge", step="1d", first=1990, last=2026, entity=1, **more):
    """Full from the first to the last year."""
    n = 730 if step == "1h" else 30
    return sets.Series(id_, source, quantity, more.pop("variable", quantity), more.pop("statistic", "mean"), entity, step,
                       [(dt.date(first, 1, 1), dt.date(last, 12, 31))], (first - 1970) * 12, [n] * 12 * (last - first + 1), **more)  # fmt: skip


def test_length_sorts_and_does_not_throw_out():
    assert sets.sort(series(1), SPLIT) == "whole"
    assert sets.sort(series(1, last=2023), SPLIT) == "train"
    assert sets.sort(series(1, last=2024), SPLIT) == "short"
    assert sets.sort(series(1, first=2025), SPLIT) == "short"
    assert sets.sort(series(1, step="1h", first=2023), SPLIT) == "whole"
    assert sets.sort(series(1, first=2023), SPLIT) == "short"  # a year of days is little to train on
    assert sets.sort(series(1, first=2020, last=2023), SPLIT, least=5) == "left"
    year = sets.Series(1, "x", "q", "", "", 1, "1d", [(dt.date(2025, 1, 1), dt.date(2025, 12, 31))], 660, [30] * 12)
    assert sets.sort(year, SPLIT, least=1) == "short"  # 365 days are a year
    got = sets.parts(series(1, first=2023, last=2025), SPLIT)
    assert [round(got[p], 1) for p in sets.PARTS] == [1.0, 1.0, 1.0]


def test_of_two_copies_the_open_one_stays_even_if_shorter():
    a, b = series(1, "entsoe", "electric_load"), series(2, "energy_charts", "electric_load", first=2015)
    sets.choose([a, b], [(1, 2, 0.99)])
    assert b.reason is None
    assert a.reason == Reason("duplicate", 0.99) and a.copy_of == 2 and a.values == 0


def test_licences_households_and_many_of_a_kind():
    water = series(1, "drinking_water", "turbidity")
    unknown = series(2, "somebody_new")
    home, load = series(3, "sunseed", "electric_energy", "1h"), series(4, "sunseed", "electric_load", "1h")
    fuel = [series(10 + i, "goriva", "fuel_price", entity=i, variable="diesel", first=2000 + i) for i in range(15)]
    twice = series(40, "goriva", "fuel_price", entity=0, variable="diesel")
    sets.choose([water, unknown, home, load, *fuel, twice], [])
    assert [s.reason.code for s in (water, unknown, home)] == ["licence", "licence", "household"]
    assert load.reason.code == "company" and load.values == 0
    kept = [s for s in [*fuel, twice] if s.reason is None]
    assert len(kept) == 10 and len({s.entity for s in kept}) == 10


def test_one_reading_of_a_thermometer_is_enough_by_the_hour():
    all_ = [
        series(i, "arso_meteo", "air_temperature", "1h", statistic=k)
        for i, k in enumerate(("max", "instant", "mean", "min"))
    ]
    daily = [series(10 + i, "arso_meteo", "air_temperature", statistic=k) for i, k in enumerate(("max", "min"))]
    sets.choose([*all_, *daily], [])
    assert [s.statistic for s in all_ if s.reason is None] == ["mean"]
    assert all(s.reason is None for s in daily)


# ------------------------------------------------------------------ beside a target
def test_a_river_gets_the_gauges_above_the_rain_nearby_and_only_issued_weather():
    river, above, below = series(1, entity=1), series(2, entity=2), series(3, entity=3)
    rain, far = series(4, "arso_meteo", "precipitation", entity=4), series(5, "arso_meteo", "precipitation", entity=5)
    short = series(6, "arso_meteo", "precipitation", entity=4, first=2020, statistic="max")
    places = {1: context.Place(46.0, 14.0), 2: context.Place(46.1, 14.0), 3: context.Place(45.9, 14.0),
              4: context.Place(46.0, 14.1), 5: context.Place(46.5, 14.9)}  # fmt: skip
    got = context.choose([river, above, below, rain, far, short], places, {1: [2], 3: [1]}, {})
    assert [(b.series, b.why) for b in got[1] if b.series] == [(2, "upstream"), (4, "near")]
    assert {b.code for b in got[1] if b.series is None} == {"calendar", "tp", "2t"}
    assert all(b.known == "past" for b in got[1] if b.series)  # what is measured is never known in advance


def test_an_amateur_station_stands_beside_only_after_all_others_within_reach():
    river = series(1, entity=1)
    near = series(2, "posocje", "precipitation", entity=2)
    official = [series(i, "arso_meteo", "precipitation", entity=i) for i in (3, 4, 5)]
    places = {1: context.Place(46.0, 14.0), 2: context.Place(46.0, 14.01), 3: context.Place(46.0, 14.1),
              4: context.Place(46.0, 14.2), 5: context.Place(46.0, 14.3)}  # fmt: skip

    def beside(*others):
        return [b.series for b in context.choose([river, near, *others], places, {}, {})[1] if b.series]

    assert beside(*official) == [3, 4, 5]
    assert beside(*official[:2]) == [3, 4, 2] and beside() == [2]


def test_no_weather_forecast_beside_what_ended_before_there_was_one():
    old = series(1, last=2010)
    got = context.choose([old], {}, {}, {})
    assert [b.code for b in got[1]] == ["calendar"]


def test_every_source_with_measured_series_has_a_licence_and_the_file_is_whole():
    from soca_fm.registry import sources

    cfg = sets.config()
    named = set(cfg["licence"]) - {"default"}
    assert not {k.split(":")[0] for k in named} - set(sources.modules()) - {"soca_rules"}
    assert set(cfg["licence"].values()) <= {"open", "inside", "no"}
    # what everybody may see on the site need not be free to pass on, but what only some may see is never passed on
    open_ = {k for k, v in cfg["licence"].items() if v == "open"}
    closed = {k for k in open_ if sources.ACCESS.get(k.split(":")[0], ("restricted",))[0] != "public"}
    assert not closed
    assert list(cfg["splits"]) == ["a", "b", "c"] and cfg["split"] in cfg["splits"]


def test_each_published_set_has_its_own_licence():
    from soca_fm.ingest import published

    listed = {k: v for k, v in sets.config()["licence"].items() if k.startswith("published")}
    known = published.credits()
    assert set(listed) == {f"published:{published.SHORT.get(k, k)}" for k in published.CONVERTERS}
    # what is free to pass on is so by the licence that the connector names, and by nothing else
    assert {k for k, v in listed.items() if v == "open"} == {k for k in listed if known[k][2] == "CC BY 4.0"}
    assert "licence field says CC BY 4.0" in known["published:telraam_nova_gorica"][2]
    assert sets.licence("published", "published:stream:TR1:P") == "open"
    assert sets.licence("published", "published:telraam_nova_gorica:1:car") == "inside"
    assert sets.licence("published", "published:somebody_new:1") == sets.licence("published") == "no"


# ------------------------------------------------------------------ from space (D-219)
W = sets.config()["steps"]["1w"]


def test_a_cloudy_winter_is_a_gap_and_a_value_every_third_week_is_enough():
    y = np.full(400, np.nan)
    y[::2] = noise(200)  # like a picture of 16 days
    y[100 : 100 + W["hole"] - 1] = np.nan
    found = judge(y, W)
    assert found.reason is None and len(found.stretches) == 1
    y[::] = np.nan
    y[::4] = noise(100)
    assert judge(y, W).reason.code == "samples"


def test_what_is_left_out_by_its_key_and_how_many_days_a_value_sums_up():
    why = {"gee:mod16a2:ET:SI031": "modelled", "gee:mod17a2h:Gpp:velenje": "modelled", "gee:s1:VV:asc:SI031": "mixed_orbits",
           "cdse:s2_ndvi:SI031:ndvi:sampleCount": "pixels", "cdse:s2_ndvi:SI031:ndvi:p50": "beside_mean",
           "eo:s2:NDWI:water_1": "mirror", "cdse:s2_ndvi:SI031:ndvi:mean": None, "eo:s1:VV:r022:water_1": None,
           "gee:mod13q1:NDVI:SI031": None}  # fmt: skip
    assert {k: sets.left_from_space(k) for k in why} == why
    assert sets.days_of("gee:mod13q1:NDVI:SI031") == 16 and sets.days_of("eo:s2:NDVI:water_1") == 1


def test_of_one_patch_the_fullest_orbit_stays_and_few_of_what_is_alike():
    def space(id_, quantity, entity, **more):
        return series(id_, more.pop("source", "eo_sites"), quantity, "1w", entity=entity, origin="satellite", **more)

    radar = [space(i, "backscatter", 1, variable="VV", first=2014 + i) for i in range(3)]
    other = space(5, "backscatter", 1, variable="VH", first=2020)
    sea = [space(10 + i, "sea_temperature", 10 + i, source="cmems") for i in range(6)]
    buoy = series(30, "nib_buoy", "sea_temperature", "1h", entity=30)
    sets.choose([*radar, other, *sea, buoy], [])
    assert [s.reason for s in radar] == [
        None,
        Reason("many_alike", 1),
        Reason("many_alike", 1),
    ] and other.reason is None
    assert sum(s.reason is None for s in sea) == 4 and buoy.reason is None  # the limit is for satellites only


def test_a_satellite_never_stands_beside_what_is_measured_on_the_ground():
    ground = series(1, "arso_meteo", "air_temperature", entity=1)
    a, b = (series(i, "eo_sites", q, "1w", entity=1, origin="satellite") for i, q in ((2, "ndvi"), (3, "evi")))
    got = context.choose([ground, a, b], {1: context.Place(46.0, 14.5)}, {}, {})
    assert all(x.series is None for x in got[1])
    assert [(x.series, x.why) for x in got[2]] == [(3, "same_place")]


# ------------------------------------------------------------------ with a database
@pytest.fixture
def world(db_schema, monkeypatch):
    pytest.importorskip("fastapi")
    from soca_fm import config
    from soca_fm.store import db as store
    from soca_fm.store import maintenance

    sep = "&" if "?" in db_schema.url else "?"
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", f"{db_schema.url}{sep}options=-csearch_path%3D{db_schema.name},public")
    config.reload()
    store.close()
    now = dt.datetime(2026, 12, 20, tzinfo=dt.UTC)
    with db_schema.connect(autocommit=True) as conn:
        for name, class_ in (("arso_meteo", "public"), ("radioaktivnost", "restricted"), ("calendar", "restricted")):
            conn.execute("INSERT INTO source (name, title, domain, licence, attribution, access_class) VALUES (%s, %s, %s, 'CC BY 4.0', 'Vir', %s)",
                         [name, name.title(), {"radioaktivnost": "environment"}.get(name, "meteo"), class_])  # fmt: skip
        conn.execute(
            "INSERT INTO entity_type (code, name_en, geom_kind) VALUES ('monitoring_station', 'x', 'point') ON CONFLICT DO NOTHING"
        )
        conn.execute("INSERT INTO quantity (code, name_en, name_sl, unit, valid_min, valid_max) VALUES ('precipitation', 'Rain', 'Padavine', 'mm', 0, 500), "
                     "('dose_rate', 'Dose rate', 'Hitrost doze', 'nSv/h', 0, 10000) ON CONFLICT DO NOTHING")  # fmt: skip
        place = conn.execute("INSERT INTO entity (type, name, geom) VALUES ('monitoring_station', 'Here', ST_SetSRID(ST_MakePoint(14.5, 46), 4326)) "
                             "RETURNING entity_id").fetchone()[0]  # fmt: skip
        ids = {}
        first = now - dt.timedelta(days=100)
        for key, source, quantity, statistic, hours in (("rain", "arso_meteo", "precipitation", "sum", 2400),
                                                        ("dose", "radioaktivnost", "dose_rate", "mean", 2400),
                                                        ("young", "arso_meteo", "precipitation", "sum", 240)):  # fmt: skip
            start = now - dt.timedelta(hours=hours)
            ids[key] = conn.execute(
                """INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, time_label, kind, access_class,
                                       backend, first_ts, last_ts, n_obs)
                   SELECT %s, s.source_id, %s, q.quantity_id, %s, q.unit, %s, '1 hour', 'period_end', 'measured', s.access_class, 'db', %s, %s, %s
                     FROM source s, quantity q WHERE s.name = %s AND q.code = %s RETURNING series_id""",
                [key, place, quantity, statistic, start, now - dt.timedelta(hours=1), hours, source, quantity],
            ).fetchone()[0]  # fmt: skip
            values = np.abs(noise(hours, ids[key]))
            if key == "dose":
                values[50] = 1e9  # impossible: left out
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, %s, 0)",
                                [(ids[key], start + dt.timedelta(hours=i), float(v)) for i, v in enumerate(values)])  # fmt: skip
        maintenance.aggregates(pause_s=0, conn=conn, first_day=first.date())
        yield conn, ids, now
    store.close()
    monkeypatch.undo()
    config.reload()


def test_a_series_is_named_in_slovenian_and_two_of_a_place_stay_apart():
    from soca_fm.training_data.view import Row

    def row(own, quantity=("Price", "Cena"), source="arso_hydro", alone=True):
        s = series(1)
        s.source = source
        day = dt.date(2020, 1, 1)
        return Row(
            s,
            "k",
            1,
            "A long title",
            "public",
            "water",
            None,
            own,
            quantity,
            None,
            "public",
            day,
            day,
            [],
            None,
            [],
            alone,
        )

    assert row("River discharge").name("sl") == "Pretok reke" and row("River discharge").name("en") == "River discharge"
    assert row("Net physical exchange with Croatia").name("sl") == "Fizična izmenjava elektrike s Hrvaško, neto"
    assert row("Some price").name("sl") == "Cena" and row("Some price", alone=False).name("sl") == "Cena (Some price)"
    assert row("Some price", (None, None)).name("sl") == "Some price" and row(None).name("sl") == "Cena"
    current = row("Eastward sea current component at depth (ADCP; buoy Vida)")
    current.s.variable = "current_e_12m_cms"
    assert current.name("sl") == "Morski tok proti vzhodu 12 m pod gladino (boja Vida)"
    assert current.name("en") == "Eastward sea current component 12 m below the surface (ADCP; buoy Vida)"
    assert row(None).source_name("sl") == "ARSO, reke in podzemna voda"
    assert row(None, source="nobody").source_name("sl") == "A long title"


def test_judge_answer_and_export(world, tmp_path):
    import pyarrow.parquet as pq

    from soca_fm.auth import Access
    from soca_fm.training_data import Choice, NotYet, as_card, as_csv, context_page, count, export, proposal
    from soca_fm.training_data import series as page

    conn, ids, now = world
    with pytest.raises(NotYet):
        proposal(conn, Access.system(), Choice())
    assert count.run(conn, now) == {"series": 3, "taken": 2}

    everybody, all_ = Access.anonymous(), Access.system()
    body, sources = proposal(conn, all_, Choice())
    assert body["totals"] == {"whole": 0, "short": 2, "train": 0, "left": 1, "context": 1, "values": 4799}
    assert body["export"]["values"] == 2400 and body["export"]["inside_series"] == 1
    assert body["export"]["inside_command"].endswith("--inside") and "--inside" not in body["export"]["command"]
    assert {d["domain"]: [s["series"] for s in d["soon"]] for d in body["domains"]} == {
        "weather": [1],
        "radiation": [],
    }
    assert {s["code"]: s["series"] for s in body["sources"]} == {"arso_meteo": 1, "radioaktivnost": 1}
    of_one, _ = page(conn, all_, Choice(source="radioaktivnost"), "en", sort="name", cursor=None, limit=9)
    assert [i["series_id"] for i in of_one["items"]] == [ids["dose"]]
    # neither a row nor a sum tells of what the caller may not see
    body, sources = proposal(conn, everybody, Choice())
    assert body["totals"]["values"] == 2400 and [d["domain"] for d in body["domains"]] == ["weather"]
    assert [s["code"] for s in body["sources"]] == ["arso_meteo"]
    assert "dose" not in as_csv(conn, everybody, Choice(), "en")
    assert "radioaktivnost" not in as_card(conn, everybody, Choice(), "en")
    # what may not leave is in a file only when it is asked for
    assert "stays here" not in as_card(conn, all_, Choice(), "en") and "dose" not in as_csv(conn, all_, Choice(), "en")
    assert "stays here" in as_card(conn, all_, Choice(inside=True), "en")
    assert "ostane pri nas" in as_card(conn, all_, Choice(inside=True), "sl")
    assert "dose" in as_csv(conn, all_, Choice(inside=True), "en")
    assert "dose" not in as_csv(conn, everybody, Choice(inside=True), "en")
    assert body["export"]["inside_series"] == 0 and body["export"]["inside_command"] is None

    found, _ = page(conn, all_, Choice(state="taken"), "sl", sort="usable", cursor=None, limit=1)
    assert (
        found["total"] == 2
        and found["next_cursor"] == "1"
        and found["items"][0]["name"] in ("Padavine", "Hitrost doze")
    )
    left, _ = page(conn, all_, Choice(state="left"), "en", sort="name", cursor=None, limit=9)
    assert left["items"][0]["reason"]["code"] == "too_short"
    longer, _ = page(conn, all_, Choice(min_h=1), "en", sort="name", cursor=None, limit=9)
    assert {i["state"] for i in longer["items"]} == {"left"} and longer["items"][0]["reason"]["of"] == 1

    with_, _ = context_page(conn, all_, Choice(), "en", cursor=None, limit=5)
    assert with_["items"][0]["target"]["series_id"] == ids["dose"]
    assert [(b["series_id"], b["why"], b["known"]) for b in with_["items"][0]["beside"]] == [
        (ids["rain"], "same_place", "past"), (None, "calendar", "ahead"), (None, "weather_issued", "ahead")]  # fmt: skip

    out = tmp_path / "set"
    manifest = export.export(conn, out, Choice())
    rows = pq.read_table(out / "data" / "weather_1h.parquet").to_pandas()
    assert (
        manifest["series"] == 1 and set(rows["key"]) == {"rain"} and len(rows) == 2400
    )  # what may not leave is not in it
    # labelled by the end of the hour already: the time is not moved
    assert rows["time"].min() == now - dt.timedelta(hours=2400)
    assert json.loads((out / "split.json").read_text())["train_to"] == "2023-12-31"
    assert "the values are those of the database on" in (out / "README.md").read_text(encoding="utf-8")
    assert not (tmp_path / "set.unfinished").exists()
    with pytest.raises(FileExistsError):
        export.export(conn, out, Choice())
    manifest = export.export(conn, tmp_path / "inside", Choice(), inside=True)
    dose = pq.read_table(tmp_path / "inside" / "data" / "radiation_1h.parquet").to_pandas()
    assert manifest["stays_here"] and len(dose) == 2399 and dose["value"].max() < 100


def test_the_range_is_that_of_the_unit_of_the_series_and_one_without_means_stops_nothing(world):
    from soca_fm.store import maintenance
    from soca_fm.training_data import count

    conn, ids, now = world
    conn.execute(
        "INSERT INTO quantity (code, name_en, name_sl, unit, valid_min, valid_max) VALUES ('land_surface_temperature', 'x', 'x', 'K', 213.15, 353.15), "
        "('electric_current', 'x', 'x', 'A', 0, 100) ON CONFLICT (code) DO UPDATE SET unit = excluded.unit, valid_min = excluded.valid_min, "
        "valid_max = excluded.valid_max"
    )
    #          quantity, unit, its own range, what is added to values of about 10, an impossible one, are there means of it
    rows = {"cel": ("land_surface_temperature", "Cel", -60, 80, 0, 200, True),
            "kelvin": ("land_surface_temperature", "K", None, None, 273.15, 20, True),
            "ma": ("electric_current", "mA", 0, 5000, 1000, 9000, True),
            "norange": ("electric_current", "mA", None, None, 1000, None, True),
            "nomeans": ("electric_current", "A", None, None, 10, None, False)}  # fmt: skip
    for key, (quantity, unit, lo, hi, add, wrong, means) in rows.items():
        meta = {k: v for k, v in (("valid_min", lo), ("valid_max", hi)) if v is not None}
        ids[key] = conn.execute(
            """INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, time_label, kind, access_class, backend, first_ts, last_ts, n_obs, meta)
               SELECT %s, r.source_id, r.entity_id, q.quantity_id, 'v', %s, 'mean', r.period, r.time_label, r.kind, 'public', 'db', r.first_ts, r.last_ts, r.n_obs, %s
                 FROM series r, quantity q WHERE r.series_id = %s AND q.code = %s RETURNING series_id""",
            [key, unit, json.dumps(meta), ids["rain"], quantity],
        ).fetchone()[0]
        values = noise(2400, 7) + add
        if wrong is not None:
            values[50] = wrong
        if means:
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, %s, 0)",
                                [(ids[key], now - dt.timedelta(hours=2400 - i), float(v)) for i, v in enumerate(values)])  # fmt: skip
    maintenance.aggregates(pause_s=0, conn=conn, first_day=(now - dt.timedelta(days=100)).date())
    count.run(conn, now)
    got = {k: (why, sum(used)) for k, why, used in conn.execute(
        "SELECT r.key, t.reason, t.used FROM training_series t JOIN series r USING (series_id)").fetchall()}  # fmt: skip
    assert got["cel"] == got["kelvin"] == got["ma"] == (None, 2399)  # only the impossible hour is left out
    assert got["norange"] == (None, 2400)  # nothing is known of its range: nothing is thrown out
    assert got["nomeans"] == ("gaps", 0) and got["rain"][0] is None


def test_a_set_that_is_not_free_stays_out_of_the_clean_export_though_its_source_is_public(world, tmp_path):
    import pyarrow.parquet as pq

    from soca_fm.store import maintenance
    from soca_fm.training_data import Choice, count, export

    conn, ids, now = world
    source = conn.execute(
        "INSERT INTO source (name, title, domain, licence, attribution, access_class) VALUES ('published', 'Published', 'mixed', 'x', 'y', 'public') RETURNING source_id"
    ).fetchone()[0]
    free, closed = "published:telraam_ljubljana:1:car", "published:telraam_nova_gorica:2:car"
    for n, key in enumerate((free, closed)):
        sid = conn.execute(
            """INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, time_label, kind, access_class, backend, first_ts, last_ts, n_obs)
               SELECT %s, %s, entity_id, quantity_id, 'car', unit, statistic, period, time_label, kind, 'public', backend, first_ts, last_ts, n_obs
                 FROM series WHERE series_id = %s RETURNING series_id""",
            [key, source, ids["rain"]],
        ).fetchone()[0]
        values = np.abs(noise(2400, 90 + n))
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO obs (series_id, ts, value, flag) VALUES (%s, %s, %s, 0)",
                            [(sid, now - dt.timedelta(hours=2400 - i), float(v)) for i, v in enumerate(values)])  # fmt: skip
    maintenance.aggregates(pause_s=0, conn=conn, first_day=(now - dt.timedelta(days=100)).date())
    count.run(conn, now)

    def keys(out):
        return {k for f in (out / "data").glob("*.parquet") for k in pq.read_table(f)["key"].to_pylist()}

    export.export(conn, tmp_path / "clean", Choice())
    assert keys(tmp_path / "clean") == {"rain", free}
    text = (tmp_path / "clean" / "README.md").read_text(encoding="utf-8")
    assert "(`published:telraam_ljubljana`) | 1 | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)" in text
    assert "nova_gorica" not in text and "(`published`)" not in text
    export.export(conn, tmp_path / "inside", Choice(), inside=True)
    assert keys(tmp_path / "inside") == {"rain", "dose", free, closed}
    text = (tmp_path / "inside" / "README.md").read_text(encoding="utf-8")
    row = next(x for x in text.splitlines() if "(`published:telraam_nova_gorica`)" in x)
    assert "CC BY-NC 4.0" in row and "stays here" in row


def test_the_api_says_so_until_there_is_a_judgement_and_follows_the_rights(world):
    from fastapi.testclient import TestClient

    from soca_fm.api import models
    from soca_fm.api.app import create_app
    from soca_fm.training_data import count

    conn, ids, now = world
    client = TestClient(create_app(listen=False))
    v1 = "/api/v1/training-data"
    assert client.get(v1).status_code == 404
    count.run(conn, now)
    body = models.TrainingData.model_validate(client.get(v1).json())
    assert body.totals.short == 1 and body.split == "b"
    rows = models.TrainingSeriesPage.model_validate(client.get(f"{v1}/series").json())
    assert {r.series_id for r in rows.items} == {ids["rain"], ids["young"]}
    models.TrainingContextPage.model_validate(client.get(f"{v1}/context").json())
    assert client.get(f"{v1}/list.csv").text.startswith("key,name,place")
    assert client.get(f"{v1}/card.md").text.startswith("# Data card")


def test_the_weather_goes_out_as_it_was_issued_at_the_nearest_point(world, tmp_path):
    import pyarrow.parquet as pq

    from soca_fm.store import maintenance
    from soca_fm.training_data import Choice, count, export

    conn, _, now = world
    conn.execute(
        "INSERT INTO source (name, title, domain, access_class) VALUES ('ecmwf_opendata', 'ECMWF', 'nwp', 'public')"
    )
    model = conn.execute("INSERT INTO model (name, version, kind) VALUES ('ecmwf_opendata:ifs/0p25', 'provider', 'nwp') RETURNING model_id").fetchone()[0]  # fmt: skip
    points = {}
    for point in ("46.00_14.50", "45.00_13.00"):
        points[point] = conn.execute(
            "INSERT INTO series (key, source_id, variable, kind, backend, access_class) SELECT %s, source_id, 'tp', 'forecast', 'forecast', 'public' "
            "FROM source WHERE name = 'ecmwf_opendata' RETURNING series_id",
            [f"ecmwf:{point}:tp"],
        ).fetchone()[0]
    for back in (2, 1):
        issued = now - dt.timedelta(days=back)
        run = conn.execute("INSERT INTO forecast_run (model_id, issue_time, status) VALUES (%s, %s, 'done') RETURNING run_id", [model, issued]).fetchone()[0]  # fmt: skip
        for n, sid in enumerate(points.values()):
            conn.execute("INSERT INTO forecast_value (run_id, series_id, valid_ts, q, value) VALUES (%s, %s, %s, -1, %s)",
                         [run, sid, now + dt.timedelta(hours=6), 10 * back + n])  # fmt: skip
    count.run(conn, now)
    export.export(conn, tmp_path / "set", Choice())
    rows = pq.read_table(tmp_path / "set" / "weather_issued.parquet").to_pandas()
    # both runs for the same hour, each with its own issue time: never only the newest
    assert list(rows["value"]) == [20, 10] and set(rows["point"]) == {"46.00_14.50"}
    assert rows["issue_time"].nunique() == 2 and rows["valid_time"].nunique() == 1
    near = pq.read_table(tmp_path / "set" / "weather_points.parquet").to_pandas()
    assert list(near["target"]) == ["rain"] and list(near["point"]) == ["46.00_14.50"]


def test_a_stopped_export_leaves_nothing_and_the_backup_does_not_take_it(world, tmp_path, monkeypatch):
    from soca_fm.jobs import backup
    from soca_fm.store import maintenance
    from soca_fm.training_data import Choice, count, export

    conn, _, now = world
    count.run(conn, now)
    monkeypatch.setattr(export, "FREE", float("inf"))
    with pytest.raises(export.DiskFull):
        export.export(conn, tmp_path / "set", Choice())
    assert not list(tmp_path.iterdir())
    monkeypatch.undo()
    assert backup.skipped("corpus/v1/data/water_1d.parquet")


@pytest.fixture
def lake_of_space(world, monkeypatch):
    """Two series of satellites whose values come from the files: weeks with a pass on Wednesday, and pictures of 16 days."""
    import pandas as pd

    from soca_fm.training_data import count

    conn, ids, now = world
    conn.execute("INSERT INTO source (name, title, domain, licence, attribution, access_class) VALUES "
                 "('cmems', 'Sea', 'marine', 'x', 'y', 'public'), ('gee', 'Earth', 'earth_observation', 'x', 'y', 'restricted')")  # fmt: skip
    conn.execute("INSERT INTO quantity (code, name_en, name_sl, unit, valid_min, valid_max) VALUES ('ndvi', 'Green', 'Zelenje', '1', -1, 2), "
                 "('sea_temperature', 'Sea', 'Morje', 'Cel', -2, 40) ON CONFLICT (code) DO UPDATE SET unit = excluded.unit, "
                 "valid_min = excluded.valid_min, valid_max = excluded.valid_max")  # fmt: skip
    days = pd.date_range("2016-01-06", "2026-12-16", freq="7D", tz="UTC")  # Wednesdays
    pictures = pd.date_range("2016-01-04", "2026-11-30", freq="16D", tz="UTC")
    values = {}
    for key, source, quantity, unit, at, meta in (
        ("cmems:sst:1", "cmems", "sea_temperature", "K", days, {"valid_min": 271, "valid_max": 308}),
        ("gee:mod13q1:NDVI:SI031", "gee", "ndvi", "1", pictures, {}),
    ):
        ids[key] = conn.execute(
            """INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, time_label, kind, access_class, backend, first_ts, last_ts, n_obs, meta)
               SELECT %s, s.source_id, e.entity_id, q.quantity_id, 'v', %s, 'instant', 'instant', 'satellite', s.access_class, 'lake', %s, %s, %s, %s
                 FROM source s, quantity q, entity e WHERE s.name = %s AND q.code = %s LIMIT 1 RETURNING series_id""",
            [key, unit, at[0], at[-1], len(at), json.dumps(meta), source, quantity],
        ).fetchone()[0]
        base = noise(len(at), 3)
        values[ids[key]] = pd.DataFrame(
            {"series_id": ids[key], "ts": at, "value": base + 280 if unit == "K" else base / 30}
        )
    values[ids["cmems:sst:1"]].loc[5, "value"] = 10.0  # ice: outside the range in kelvin
    monkeypatch.setattr(count.read, "read_series", lambda some, *a, **k: pd.concat([values[i] for i in some]))
    return conn, ids, now, days


def test_satellites_are_judged_by_the_week_and_never_exported_unasked(lake_of_space, tmp_path):
    import pyarrow.parquet as pq

    from soca_fm.auth import Access
    from soca_fm.training_data import Choice, as_card, as_csv, count, export, proposal
    from soca_fm.training_data import series as page

    conn, ids, now, days = lake_of_space
    sst, green = "cmems:sst:1", "gee:mod13q1:NDVI:SI031"
    count.run(conn, now)
    stored = {k: (step, why, sum(used), spans) for k, step, why, used, spans in conn.execute(
        "SELECT r.key, t.step, t.reason, t.used, t.stretches FROM training_series t JOIN series r USING (series_id) WHERE r.kind = 'satellite'"
    ).fetchall()}  # fmt: skip
    assert stored[sst] == ("1w", None, len(days) - 1, [["2016-01-04", "2026-12-20"]])  # Monday to Sunday
    # a picture that begins on Monday 4 January 2016 ends on the 19th: it counts in the week of the 18th
    assert stored[green][3][0][0] == "2016-01-18"

    all_, everybody = Access.system(), Access.anonymous()
    body, _ = proposal(conn, all_, Choice())
    assert {o["code"]: o["series"] for o in body["origins"]} == {"measured": 2, "satellite": 2}
    assert body["export"]["satellite_series"] == 2 and "--satellite" in body["export"]["satellite_command"]
    assert "--satellite" not in body["export"]["command"] + body["export"]["inside_command"]
    # the counts are those of what is measured on the ground, unless the caller asks for the others: never one sum
    assert body["origin"] == "measured" and body["totals"]["short"] == 2 and body["totals"]["whole"] == 0
    assert {d["domain"] for d in body["domains"]} == {"weather", "radiation"}
    space, _ = proposal(conn, all_, Choice(origin="satellite"))
    assert space["origin"] == "satellite" and space["origins"] == body["origins"]
    assert space["totals"]["whole"] == 2 and space["totals"]["values"] == body["origins"][1]["values"]
    assert {d["domain"] for d in space["domains"]} == {"water", "earth"}
    assert {q["code"] for q in space["quantities"]} == {"ndvi", "sea_temperature"}
    assert space["export"]["command"] is None and space["export"]["values"] == 0  # none is open
    assert space["export"]["inside_series"] == 2
    assert space["export"]["inside_command"].endswith("--inside --origin satellite")
    assert body["export"]["values"] == 2400 and body["export"]["inside_series"] == 1  # as without satellites
    assert body["rule"]["floor_w"] == 2.99 and body["rule"]["enough"]["train_w"] == 1
    body, _ = proposal(conn, everybody, Choice())
    assert {o["code"]: o["series"] for o in body["origins"]} == {"measured": 1, "satellite": 1}
    # this caller sees no closed measured series, but the satellite is closed: without --inside it would not be written
    assert body["export"]["inside_series"] == 0
    assert body["export"]["satellite_command"].endswith("--inside --satellite")

    found, _ = page(conn, all_, Choice(origin="satellite"), "en", sort="name", cursor=None, limit=9)
    assert {(i["origin"], i["step_s"]) for i in found["items"]} == {("satellite", 604800)} and found["total"] == 2
    assert next(i for i in found["items"] if i["series_id"] == ids[sst])["share"] == 99.8
    found, _ = page(conn, all_, Choice(origin="measured"), "en", sort="name", cursor=None, limit=9)
    assert {i["origin"] for i in found["items"]} == {"measured"}
    found, _ = page(conn, all_, Choice(origin="satellite", min_w=20), "en", sort="name", cursor=None, limit=9)
    assert {i["state"] for i in found["items"]} == {"left"}

    # in no file unasked, not even with those that stay here
    assert sst not in as_csv(conn, all_, Choice(inside=True), "en")
    assert "from space" not in as_card(conn, all_, Choice(inside=True), "en")
    assert sst in as_csv(conn, all_, Choice(inside=True, satellite=True), "en")
    assert green not in as_csv(conn, everybody, Choice(inside=True, satellite=True), "en")
    assert "Merjeno iz vesolja" in as_card(conn, all_, Choice(inside=True, origin="satellite"), "sl")

    def keys(out):
        return {k for f in (out / "data").glob("*.parquet") for k in pq.read_table(f)["key"].to_pylist()}

    export.export(conn, tmp_path / "clean", Choice())
    assert keys(tmp_path / "clean") == {"rain"}
    export.export(conn, tmp_path / "inside", Choice(), inside=True)
    assert keys(tmp_path / "inside") == {"rain", "dose"}
    export.export(conn, tmp_path / "space", Choice(origin="satellite"), inside=True)
    assert keys(tmp_path / "space") == {sst, green}
    manifest = export.export(conn, tmp_path / "all", Choice(satellite=True), inside=True)
    assert keys(tmp_path / "all") == {"rain", "dose", sst, green} and manifest["satellite"] == 2
    marks = pq.read_table(tmp_path / "all" / "series.parquet").to_pandas().set_index("key")["origin"]
    assert marks.to_dict() == {"rain": "measured", "dose": "measured", sst: "satellite", green: "satellite"}
    sea = pq.read_table(tmp_path / "all" / "data" / "water_1w.parquet").to_pandas()
    assert sea["time"].min() == dt.datetime(2016, 1, 11, tzinfo=dt.UTC)  # known when the week is over
    assert len(sea) == len(days) - 1 and sea["value"].min() > 200
