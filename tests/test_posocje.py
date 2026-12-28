"""Amateur stations of the Soča valley (``ingest/posocje.py``). All values are made up: the source is restricted."""

import csv
import datetime as dt
import json

import pandas as pd
import pytest

from soca_fm import completeness, semantics
from soca_fm.chat import notes
from soca_fm.ingest import common
from soca_fm.ingest import posocje as po
from soca_fm.ingest.contract import default_options
from soca_fm.jobs import backup
from soca_fm.registry import entities, normalise
from soca_fm.registry.doubtful import NOT_COMPARED
from soca_fm.registry.series_names import slovenian
from soca_fm.registry.sources import ACCESS
from soca_fm.training_data import sets

ASKED = pd.Timestamp("2026-12-24T18:14:00Z")  # 19:14 at home


def row(name, at="202612241910", t="1.5", dew="0.5", rain="0", speed="36", gust="72", way="90", p="1000"):
    return [name, "—", t, dew, rain, speed, gust, way, p, "9", "-9", at]


def page(*rows, heads=po.COLUMNS):
    th = "".join(f'<th scope="col"><button>{h}<span>↕</span></button></th>' for h in heads)
    tr = "".join(
        "<tr data-sortable=\"true\">" + "".join(f'<td data-sort-value="{c}">x</td>' for c in r) + "</tr>" for r in rows
    )
    return f"<table><thead><tr>{th}</tr></thead>{tr}</table>"


def read(rows, before=None, asked=ASKED):
    got = po.overview(po.table(page(*rows)), before or {}, asked)
    return {(s, v): (f"{t:%m-%d %H:%M}", x) for s, v, t, x in got}


def test_only_our_stations_and_only_a_table_that_is_known():
    names = ["bovec (pgd)", "Čadrg", "kobarid (pgd)", "nova gorica (oš frana erjavca)", "tolmin-tolminka"]
    assert set(po.table(page(*map(row, names)))) == {"cadrg", "kobarid"}
    with pytest.raises(ValueError, match="other columns"):
        po.table(page(row("kobarid (pgd)"), heads=("Postaja", *po.COLUMNS[2:], "Razmere")))
    with pytest.raises(ValueError, match="none of the stations"):
        po.table(page(row("bovec (pgd)")))
    with pytest.raises(ValueError, match="cells"):
        po.table(page(row("kobarid (pgd)")[:-1]))


def test_a_reading_has_the_stations_own_time_and_our_units():
    got = read([row("kobarid (pgd)")])
    assert got == {
        ("kobarid", "air_temp_c"): ("12-24 18:10", 1.5), ("kobarid", "dew_point_c"): ("12-24 18:10", 0.5),
        ("kobarid", "wind_speed_ms"): ("12-24 18:10", 10), ("kobarid", "wind_gust_ms"): ("12-24 18:10", 20),
        ("kobarid", "wind_dir_deg"): ("12-24 18:10", 90), ("kobarid", "pressure_msl_hpa"): ("12-24 18:10", 1000),
    }  # fmt: skip
    calm = read([row("kobarid (pgd)", speed="0", t="", way="")])
    assert ("kobarid", "wind_dir_deg") not in calm and ("kobarid", "air_temp_c") not in calm
    assert calm["kobarid", "wind_speed_ms"][1] == 0


def test_air_pressure_is_of_the_station_or_of_the_sea_and_not_shown_where_it_did_not_fit():
    def of(name, p):
        return {v: x for (_, v), (_, x) in read([row(name, p=p)]).items() if v.startswith("pressure")}

    assert of("vodil vrh", "900") == {"pressure_hpa": 900} and of("ponikve", "1000") == {"pressure_msl_hpa": 1000}
    assert of("vodil vrh", "1000") == of("ponikve", "900") == {}  # its setting has changed
    assert of("dolenja trebuša", "1000") == {}


def test_the_time_in_the_double_hour_silence_and_a_clock_that_runs_ahead(caplog):
    def at(said, asked):
        t = po.moment(said, pd.Timestamp(asked))
        return None if t is None else f"{t:%m-%d %H:%M}"

    assert at("202607011210", "2026-07-01T10:12Z") == "07-01 10:10"
    assert at("202610250210", "2026-10-25T00:12Z") == "10-25 00:10"
    assert at("202610250210", "2026-10-25T01:12Z") == "10-25 01:10"
    assert at("202603290210", "2026-03-29T01:12Z") is None  # does not exist
    assert at("202612230500", "2026-12-24T18:14Z") is None and at("", "2026-12-24T18:14Z") is None
    assert not caplog.text
    assert at("202612242010", "2026-12-24T18:14Z") is None and "ahead" in caplog.text


def test_rain_is_what_fell_between_two_readings():
    def fell(before, total, at="2026-12-24T18:10Z"):
        return po.rain(before, pd.Timestamp(at), total)[1]

    since = "2026-12-24T18:00:00+00:00"
    assert fell(None, 5) is None and fell([since, 1.2], 1.5) == 0.3 and fell([since, 1.2], 1.2) == 0
    assert po.rain([since, 1.2], pd.Timestamp(since), 1.5) == ([since, 1.2], None)  # the same reading again
    assert fell(["2026-12-24T22:58:00+00:00", 9], 0.2, at="2026-12-24T23:08Z") == 0.2  # after midnight at home
    assert fell(["2026-12-24T12:00:00+00:00", 1], 9) is None  # hours ago


def test_rain_of_a_reading_that_is_empty_otherwise_is_none():
    before = {"vodil_vrh": ["2026-12-24T18:00:00+00:00", 0.0]}
    empty = dict(t="", dew="", speed="", gust="", way="", p="")
    assert read([row("vodil vrh", **empty)], before) == {}
    # one broken instrument, or one that is left, does not stop the rain
    assert read([row("vodil vrh", t="", rain="0.4")], before)["vodil_vrh", "rain_mm"] == ("12-24 18:00", 0.4)
    for left in ({"t": "1"}, {"speed": "0"}, {"p": "900"}):
        assert read([row("vodil vrh", **empty | left)], before)["vodil_vrh", "rain_mm"][1] == 0


def day(*readings, before=None):
    """What fell at each of the (time, sum)."""
    out = []
    for at, total in readings:
        before, x = po.rain(before, pd.Timestamp(at), total)
        out.append(x)
    return out


def test_a_sum_that_falls_and_comes_back_is_not_counted_again():
    t = [f"2026-12-24T12:{m}0Z" for m in range(6)] + ["2026-12-24T13:00Z"]
    assert day((t[0], 5), (t[1], 0), (t[2], 5), (t[3], 5.4)) == [None, None, 0, 0.4]
    assert day((t[0], 5), (t[1], 0), (t[2], 0), (t[3], 6)) == [None, None, None, 1]
    # it stays low for half an hour: it has begun anew
    assert day((t[0], 5), (t[1], 0), (t[2], 0), (t[3], 0.2), (t[4], 0.2), (t[5], 0.5)) == [None, None, None, None, None, 0.3]
    # two single faults are not one long one
    assert day((t[0], 5), (t[1], 0), (t[2], 5), (t[4], 0), (t[5], 5), (t[6], 5)) == [None, None, 0, None, 0, 0]


def test_a_station_that_is_late_at_midnight_does_not_give_yesterdays_rain_again():
    late = [("2026-12-24T22:50Z", 5), ("2026-12-24T23:00Z", 5.2), ("2026-12-24T23:10Z", 0), ("2026-12-24T23:20Z", 0.3)]
    assert day(*late) == [None, 0.2, None, 0.3]


def minutes(first, n, zone=po.ZONE, **columns):
    out = []
    for i, t in enumerate(pd.date_range(first, periods=n, freq="min", tz="UTC").tz_convert(zone)):
        cells = {j: 0.0 for j in range(1, po.WIDTH)} | {int(k[1:]): v(i) for k, v in columns.items()}
        out.append(f"{t:%Y-%m-%d %H:%M}," + ", ".join(str(cells[j]) for j in range(1, po.WIDTH)))
    return "\n".join(out)


def tower(first, n, speed=3.6, way=90):
    start = int(pd.Timestamp(first, tz="UTC").timestamp())
    return "\n".join(f"{start + 60 * i},{speed},{speed * 2},{way(i) if callable(way) else way},0.0,0" for i in range(n))


def of_tolmin(text, wind, asked=ASKED):
    return {(v, f"{t:%m-%d %H:%M}"): x for _, v, t, x in po.tolmin({"minutes": text, "tower": wind}, asked)}


def test_tolmin_gives_whole_ten_minutes_only():
    text = minutes("2026-12-24T17:35", 34, c1=lambda i: i, c10=lambda i: 1 + 0.2 * (i >= 10), c17=lambda i: 7, c19=lambda i: 50)
    got = of_tolmin(text + "\n2026-12-24 19:09,1", tower("2026-12-24T17:35", 34, way=lambda i: 350 if i % 2 else 10))
    assert {t for _, t in got} == {"12-24 17:40", "12-24 17:50"}  # 17:30 and 18:00 are not whole, a cut line is left out
    assert got["air_temp_c", "12-24 17:40"] == 9.5 and got["pm25", "12-24 17:50"] == 7
    assert got["soil_wetness", "12-24 17:40"] == 0.75
    assert got["rain_mm", "12-24 17:40"] == 0.2 and got["rain_mm", "12-24 17:50"] == 0
    assert got["wind_speed_ms", "12-24 17:40"] == 1 and got["wind_gust_ms", "12-24 17:40"] == 2
    assert got["wind_dir_deg", "12-24 17:40"] == 0  # the mean of 350 and 10 is north


def test_tolmin_at_midnight_in_a_calm_and_in_the_double_hour():
    text = minutes("2026-12-23T22:50", 30, c10=lambda i: 5.0 if i < 10 else 0.4)  # 23:50 at home
    got = of_tolmin(text, tower("2026-12-23T22:50", 30, speed=0), pd.Timestamp("2026-12-23T23:20Z"))
    assert got["rain_mm", "12-23 23:00"] == 0.4 and got["rain_mm", "12-23 23:10"] == 0
    assert got["wind_speed_ms", "12-23 23:00"] == 0 and not [k for k in got if k[0] == "wind_dir_deg"]
    text = minutes("2026-10-24T23:30", 180, c1=lambda i: i)
    got = of_tolmin(text, tower("2026-10-24T23:30", 180), pd.Timestamp("2026-10-25T02:30Z"))
    assert sorted(t for v, t in got if v == "air_temp_c")[::6] == ["10-24 23:30", "10-25 00:30", "10-25 01:30"]


def test_minutes_of_tolmin_with_a_sum_that_falls_for_one_reading():
    text = minutes("2026-12-24T17:35", 34, c10=lambda i: 0 if i == 12 else 5 + 0.2 * (i >= 20))
    got = of_tolmin(text, tower("2026-12-24T17:35", 34))
    assert [got["rain_mm", f"12-24 17:{m}0"] for m in (4, 5)] == [0, 0.2]


def test_a_clock_of_tolmin_that_is_wrong_is_said(caplog):
    with pytest.raises(ValueError, match="clock"):
        of_tolmin(minutes("2026-12-24T19:00", 30), tower("2026-12-24T18:00", 30))
    of_tolmin(minutes("2026-12-24T16:40", 30), tower("2026-12-24T16:40", 30))
    assert "an hour behind" in caplog.text
    with pytest.raises(ValueError, match="other columns"):
        of_tolmin("a,b\nc,d", tower("2026-12-24T18:00", 30))


def test_every_series_has_its_words_and_every_place_is_closed():
    with semantics.TABLE.open(encoding="utf-8", newline="") as f:
        known = {r["variable"]: r["long_name"] for r in csv.DictReader(f) if r["source"] == po.NAME}
    days = dict(po.DAYS.values())
    assert set(known) == set(po.QUANTITIES) | set(days)
    assert all(slovenian(known[v]) for v in days)
    assert all(slovenian(known[v]) for v in ("soil_temp_5cm_c", "soil_temp_30cm_c", "soil_wetness", "rain_mm"))
    assert ACCESS[po.NAME][0] == "restricted" and f"raw/{po.NAME}" in backup.PRECIOUS
    places = []
    for station in po.STATIONS:
        for v in po.QUANTITIES:
            m = po.meta(station, v)
            n = normalise.normalise(po.NAME, {"source": po.NAME, **m.record()}, semantics.rows())
            assert not n.needs_review, (n.key, n.review)
            assert (n.statistic, n.time_label) == (m.statistic, m.time_label)
            places.append(n.place)
    for v, q in days.items():
        m = po.day_meta(v, q)
        n = normalise.normalise(po.NAME, {"source": po.NAME, **m.record()}, semantics.rows())
        assert not n.needs_review and (n.statistic, n.time_label) == (m.statistic, "local_day")
        assert completeness.feed_of(po.NAME, m.series_id) == "days"
        places.append(n.place)
    got = entities.clusters(places)  # the days are of the same place as the minutes
    assert len(got) == len(po.STATIONS) == 9 and {c.access() for c in got} == {"restricted"}
    assert set(po.OF_TOLMIN) == set(po.QUANTITIES) - {"pressure_hpa"}


@pytest.fixture
def site(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())

    class Site:
        status = 200
        asked: list = []  # noqa: RUF012
        now = ASKED
        rain = "1.0"
        cells: dict = {}  # noqa: RUF012

    s = Site()
    s.asked = []

    def fetch(session, url, **kw):
        assert kw["attempts"] == 1 and kw["allow_redirects"] is False
        s.asked.append(url)

        class Answer:
            status_code = s.status
            content = {
                po.OVERVIEW: page(row("kobarid (pgd)", at=f"{s.now.tz_convert(po.ZONE):%Y%m%d%H%M}", rain=s.rain, **s.cells)),
                po.TEXTS["minutes"]: minutes("2026-12-24T17:30", 40),
                po.TEXTS["tower"]: tower("2026-12-24T17:30", 40),
            }[url].encode()

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise OSError(self.status_code)

        return Answer()

    monkeypatch.setattr(po, "fetch", fetch)
    monkeypatch.setattr(po.time, "sleep", lambda s: None)
    monkeypatch.setattr(po.Valley, "now", lambda self: s.now)
    return s


def test_rain_goes_on_over_a_restart(site):
    assert po.Valley(session=object()).run(once=True)["overview"] == 6
    assert site.asked == [po.OVERVIEW, *po.TEXTS.values()]
    site.now, site.rain = ASKED + pd.Timedelta(minutes=10), "1.4"
    v = po.Valley(session=object())
    df, metas = v.parse("overview", v.fetch("overview"), site.now)
    got = df[df["series_id"] == "posocje:kobarid:rain_mm"]
    assert got["value"].tolist() == [0.4] and got["timestamp"].tolist() == [ASKED]
    assert len(df) == 7


def test_an_empty_reading_does_not_move_the_sum_that_is_remembered(site):
    v = po.Valley(session=object())
    v.fetch("overview")
    before = v.sums()
    site.now, site.rain = ASKED + pd.Timedelta(minutes=10), "0"
    site.cells = dict(t="", dew="", speed="", gust="", way="", p="")
    v.fetch("overview")
    assert before["kobarid"][1] == 1 and v.sums() == before


def test_the_first_good_reading_after_an_outage_brings_no_rain_of_the_gap(site):
    v = po.Valley(session=object())

    def fell(minutes, rain, **cells):
        site.now, site.rain, site.cells = ASKED + pd.Timedelta(minutes=minutes), rain, cells
        df, _ = v.parse("overview", v.fetch("overview"), site.now)
        return df.loc[df["series_id"] == "posocje:kobarid:rain_mm", "value"].tolist()

    v.fetch("overview")
    v.parse("overview", v.fetch("overview"), site.now)  # the series are described
    assert fell(10, "1.2") == [0.2]
    empty = dict(t="", dew="", speed="", gust="", way="", p="")
    assert [fell(m, "0", **empty) for m in range(20, 210, 10)] == [[]] * 19
    assert fell(210, "6") == [] and fell(220, "6.4") == [0.4]


def test_what_was_noted_of_vodil_vrh_before_the_mend_is_not_trusted(site):
    v = po.Valley(session=object())
    v._note(rain={"vodil_vrh": [ASKED.isoformat(), 0.0], "kobarid": [ASKED.isoformat(), 1.0]})
    assert set(v.sums()) == {"kobarid"}
    site.now, site.rain = ASKED + pd.Timedelta(minutes=10), "1.4"
    df, _ = v.parse("overview", v.fetch("overview"), site.now)
    assert df.loc[df["series_id"] == "posocje:kobarid:rain_mm", "value"].tolist() == [0.4]  # the others lose nothing
    v._note(sums=v.sums() | {"vodil_vrh": [ASKED.isoformat(), 0.2]})
    assert "vodil_vrh" in v.sums()  # only once


def test_every_series_is_described_from_the_first_round_on(site):
    def keys(feed):
        return {m.series_id for m in po.described(feed)}

    v = po.Valley(session=object())
    df, metas = v.parse("overview", v.fetch("overview"), site.now)  # one station, no rain yet
    assert "posocje:kobarid:rain_mm" not in set(df["series_id"])
    assert {m.series_id for m in metas} == keys("overview") >= {f"posocje:{s}:rain_mm" for s in po.STATIONS if s != "tolmin"}
    assert "posocje:sentviska_gora:wind_dir_deg" in keys("overview")
    assert not [k for k in keys("overview") if k.startswith("posocje:dolenja_trebusa:pressure")]
    # nothing can come that is not described
    names = [s.page for s in po.STATIONS.values() if s.page]
    before = {s: ["2026-12-24T18:00:00+00:00", 0.0] for s in po.STATIONS}
    for p in ("900", "1000"):
        assert {f"posocje:{s}:{v}" for s, v in read([row(n, p=p) for n in names], before)} <= keys("overview")
    got = v.parse("tolmin", v.fetch("tolmin"), site.now)[0]
    assert set(got["series_id"]) == keys("tolmin")


@pytest.mark.parametrize("status", [302, 401, 403, 404, 429])
def test_a_refusal_ends_a_day_of_asking(site, status):
    site.status = status
    assert po.Valley(session=object()).run(once=True)["overview"] == -1
    assert po.Valley(session=object()).run(once=True) == {} and site.asked == [po.OVERVIEW]


def test_the_raw_answer_is_kept_as_it_came(site):
    v = po.Valley(session=object())
    kept = json.loads(v.fetch("overview"))
    assert kept["rows"]["kobarid"][8] == "1000" and kept["before"] == {}


def monthly(month="NOV. 2026", days=("01", "02"), rain="12.4", unit="mm"):
    rule = "-" * 104
    head = "DAY   TEMP    HIGH   TIME     LOW    TIME      DAYS     DAYS    RAIN   SPEED   HIGH    TIME      DIR"
    rows = [f"{d}    09.0    13.0   14:31   -03.0   05:48     09.2     00.0    {rain}   05.4     55.5    21:33      S " for d in days]
    top = f"<PRE>\n      MONTHLY CLIMATOLOGICAL SUMMARY for {month}\n\n   TEMPERATURE ( \xb0C), RAIN ({unit}), WIND SPEED (kmh)\n"
    return "\r\n".join([top, head, rule, *rows, rule, "05.0 (5.0)   13.0  day 01", "12 whatever", "</PRE>"])


def test_a_monthly_report_gives_local_days():
    df = po.report(monthly(), dt.date(2026, 11, 1))
    got = {(k.split(":", 2)[2], f"{t:%Y-%m-%d %H:%M %Z}"): x for k, t, x in df.itertuples(index=False)}
    first = "2026-11-01 00:00 UTC"
    assert got["tolmin:air_temp_day_c", first] == 9 and got["tolmin:air_temp_day_max_c", first] == 13
    assert got["tolmin:air_temp_day_min_c", first] == -3 and got["tolmin:rain_day_mm", first] == 12.4
    assert len(got) == 8  # no wind, and nothing from below the table
    assert len(po.report(monthly(rain="---"), dt.date(2026, 11, 1))) == 6
    for text in (monthly("OCT. 2026"), monthly(unit="in"), monthly().replace("RAIN   SPEED", "SPEED  RAIN"), "<html>"):
        with pytest.raises(ValueError, match="the report of 2026-11"):
            po.report(text, dt.date(2026, 11, 1))


def options(**kw):
    return default_options(po.SPEC, **{"today": dt.date(2026, 12, 24), "start": dt.date(2026, 7, 1), **kw})


def test_months_are_asked_for_when_they_have_ended():
    def names(**kw):
        return [c.name for c in po.plan("days", options(**kw))]

    assert names()[0] == "days_202611" and names(start=None)[-1] == "days_201502" and len(names(start=None)) == 142
    assert names(today=dt.date(2027, 1, 2))[0] == "days_202611" and names(today=dt.date(2027, 1, 3))[0] == "days_202612"


@pytest.fixture
def reports(site, monkeypatch):
    class Reports:
        asked: list = []  # noqa: RUF012
        status: dict = {}  # noqa: RUF012
        empty: set = set()  # noqa: RUF012

    r = Reports()
    r.asked, r.status, r.empty = [], {}, set()

    def fetch(session, url, **kw):
        assert kw["attempts"] == 1 and kw["allow_redirects"] is False and kw["limiter"].min_interval >= 20
        m = url.removeprefix("https://www.vremetolmin.si/data/noaa/dailynoaareport").removesuffix(".htm")
        r.asked.append(m)

        class Answer:
            status_code = r.status.get(m, r.status.get("all", 200))
            content = b"" if m in r.empty else monthly(f"{po.MONTHS[int(m[:-4]) - 1]}. {m[-4:]}").encode("latin-1")

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise OSError(self.status_code)

        return Answer()

    monkeypatch.setattr(po, "fetch", fetch)
    monkeypatch.setattr(po, "get_session", lambda **kw: object())
    return r


def test_a_report_is_asked_for_once(reports):
    reports.status = {"92026": 404}
    assert po.run("days", options()) == ["days_202611", "days_202610", "days_202608", "days_202607"]
    assert reports.asked == ["112026", "102026", "92026", "82026", "72026"]
    assert po.run("days", options()) == [] and len(reports.asked) == 5  # also not the one that is not there
    common.out_path(po.NAME, "days_202610").unlink()
    assert po.run("days", options()) == ["days_202610"] and len(reports.asked) == 5  # from the raw file


def test_a_refusal_ends_the_download_and_the_live_feed_too(reports):
    reports.status = {"102026": 403}
    assert po.run("days", options()) == ["days_202611"]
    assert po.run("days", options()) == [] and reports.asked == ["112026", "102026"]
    assert po.Valley(session=object()).run(once=True) == {}


def test_an_address_that_has_changed_marks_nothing_as_empty(reports):
    reports.status = {"all": 404}
    opts = options(start=dt.date(2025, 1, 1))
    assert po.run("days", opts) == [] and len(reports.asked) == po.MISSING
    assert not po.Valley(session=object()).rests()
    reports.status = {}
    assert len(po.run("days", opts)) == 23


def test_an_empty_report_is_no_report(reports):
    reports.empty = {"82026", "112026"}
    assert po.run("days", options()) == ["days_202610", "days_202609", "days_202607"] and len(reports.asked) == 5
    reports.asked.clear()
    assert po.run("days", options()) == [] and reports.asked == ["112026"]  # just ended: it may still be written
    # an empty file that an earlier run has kept
    common.out_path(po.NAME, "days_202609").unlink()
    (common.source_dir(po.NAME) / "files" / "days_202609.htm").write_bytes(b"")
    reports.empty.clear()
    assert po.run("days", options()) == ["days_202611"]
    reports.asked.clear()
    assert po.run("days", options()) == [] and reports.asked == []


def test_many_empty_reports_mark_nothing(reports):
    opts = options(start=dt.date(2025, 1, 1))
    reports.empty = {f"{m}{y}" for m in range(1, 13) for y in (2025, 2026)}
    assert po.run("days", opts) == [] and len(reports.asked) == po.MISSING
    reports.empty = set()
    assert len(po.run("days", opts)) == 23


def test_ponikve_is_not_compared_nor_learned_from_and_its_page_says_why():
    ponikve = {m.series_id for m in po.described("overview") if ":ponikve:" in m.series_id}
    assert len(ponikve) == 7
    assert ponikve == {k for k in NOT_COMPARED if k.startswith(po.NAME)}
    assert ponikve == {k for k in sets.config()["doubtful_keys"] if k.startswith(po.NAME)}
    assert {notes.code_of(po.NAME, k) for k in ponikve} == {"posocje_ponikve"}
    assert notes.code_of(po.NAME, "posocje:veternik:rain_mm") == po.NAME
