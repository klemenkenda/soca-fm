"""Emissions of the Šoštanj power plant (``ingest/tes_emissions.py``). All values are made up: the source is restricted."""

import html
import json

import pandas as pd
import pytest
import requests

from soca_fm import semantics
from soca_fm.infra import eic
from soca_fm.ingest import common
from soca_fm.ingest import tes_emissions as tes
from soca_fm.registry import entities, normalise, quantities, series, sources
from soca_fm.registry.series_names import slovenian
from soca_fm.rules import engine
from soca_fm.rules import table as rule_table
from soca_fm.store import flags

NOW = pd.Timestamp("2026-07-08T19:40:00Z")
TODAY = pd.Timestamp("2026-07-08")
HEAD = ["Dan", "CO", "Mejna vrednost", "Napaka", "Zagon"]


def chart(title, *days, head=HEAD, unit="mg/m3"):
    data = html.escape(json.dumps([head, *days], ensure_ascii=False))
    return f'<div class="chart" data-title="{title}" data-unit="{unit}" data-chartdata="{data}"></div>'


def day(date, value, limit=70, fault="", start=""):
    return [date, value, limit, fault, start]


def whole(*days):
    return "".join(chart(f"Blok {u} - Dnevno povprečje {s}", *days) for u in tes.UNITS for s in tes.SUBSTANCES)


def co(*days):
    return tes.read(chart("Blok 6 - Dnevno povprečje CO", *days), TODAY)


@pytest.fixture
def site(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())

    class Site:
        status, clock, asked = 200, NOW, 0
        body = whole(day("06.07.2026", 11), day("07.07.2026", 12))

        def request(self, method, url, **kw):
            assert (method, url, kw["allow_redirects"]) == ("GET", tes.PAGE, False)
            self.asked += 1
            r = requests.Response()
            r.status_code, r._content, r.url = self.status, self.body.encode(), url
            return r

        def get(self, url, **kw):
            return self.request("GET", url, **kw)

    s = Site()
    monkeypatch.setattr(tes.Emissions, "now", lambda self: s.clock)
    return s


def test_every_chart_of_both_units_and_nothing_of_the_electricity():
    power = chart("Blok 5 - Dnevna proizvodnja energije", ["07.07.2026", 999], head=["Dan", "Energija"], unit="MWh")
    df, metas = tes.read(power + whole(day("07.07.2026", 12)), TODAY)
    assert len(df) == len(metas) == 8 and set(df.value) == {12}
    assert set(df.timestamp) == {pd.Timestamp("2026-07-07T00:00Z")}  # the local day, as everywhere (D-004)
    for m in metas:
        n = normalise.normalise(tes.NAME, {"source": tes.NAME, **m.record()}, semantics.rows())
        assert not n.needs_review, (m.series_id, n.review)
        assert (n.period, n.statistic, n.time_label) == ("1 day", "mean", "local_day")
        assert n.quantity_code.startswith("stack_")  # never the quantity of the air outside
        assert n.meta["name"] == m.extra["label"] and "v dimnih plinih, TE Šoštanj" in slovenian(n.meta["name"])
    assert sources.ACCESS[tes.NAME][0] == "restricted"


def test_zero_is_kept_and_no_number_is_no_value():
    df, _ = co(day("04.07.2026", 0), day("05.07.2026", ""), day("06.07.2026", None), day("07.07.2026", 3.5))
    assert list(df.value) == [0, 3.5]


def test_today_is_not_over_and_is_left_out():
    df, _ = co(day("07.07.2026", 12), day("08.07.2026", 5))
    assert list(df.value) == [12]


def test_marks_become_flags_that_hide_nothing():
    df, _ = co(day("05.07.2026", 1, fault="x"), day("06.07.2026", 2, start="y"), day("07.07.2026", 3))
    assert list(df.quality_flag) == ["fault", "start_up", ""]
    ids = [flags.flag_of(tes.NAME, f) for f in df.quality_flag]
    assert ids == [(flags.SUSPECT, True), (flags.OTHER, True), (flags.OK, True)]


def test_a_chart_that_changed_is_left_out_and_none_at_all_is_an_error(caplog):
    other = chart("Blok 5 - Dnevno povprečje CO", day("07.07.2026", 1), unit="g/m3")
    turned = chart("Blok 5 - Dnevno povprečje NOx", day("07.07.2026", 1), head=[*HEAD[:3], "Zagon", "Napaka"])
    df, metas = tes.read(other + turned + chart("Blok 6 - Dnevno povprečje CO", day("07.07.2026", 2)), TODAY)
    assert list(df.value) == [2] and len(metas) == 1
    assert "CO [g/m3]" in caplog.text and "povprečje NOx" in caplog.text and "only 1 of 8 charts" in caplog.text
    with pytest.raises(ValueError, match="none of the charts"):
        tes.read("<p>Stran je v prenovi</p>", TODAY)


def test_once_a_day_in_the_evening_and_a_missed_day_waits_for_the_next(site):
    spec = tes.Emissions.feeds["page"]
    due = pd.Timestamp(spec.due(pd.Timestamp("2026-07-08T06:00Z").timestamp()), unit="s", tz="UTC")
    assert due == NOW
    assert pd.Timestamp(spec.due(NOW.timestamp()), unit="s", tz="UTC") == NOW + pd.Timedelta(days=1)
    assert tes.Emissions(session=site).run(once=True) == {"page": 16} and site.asked == 1
    site.status = 503
    assert tes.Emissions(session=site).run(once=True) == {"page": -1} and site.asked == 2  # not repeated
    assert not tes.Emissions(session=site).rests()


@pytest.mark.parametrize("status", [302, 403, 429])
def test_a_refusal_stops_everything_for_a_day(site, status):
    site.status = status
    assert tes.Emissions(session=site).run(once=True) == {"page": -1}
    site.clock += pd.Timedelta(hours=23)
    assert tes.Emissions(session=site).poll(["page"], {"feeds": {}}, due_only=True) == {} and site.asked == 1


def test_the_series_stand_at_the_plant_with_the_limit_as_a_line_and_no_alert(db):
    entities.sync_types(db)
    quantities.sync(db)
    db.execute("INSERT INTO entity (type, name) VALUES ('municipality', 'Šoštanj')")
    eic.run(db)
    plants = "SELECT entity_id, name, access_class FROM entity WHERE type = 'power_plant' ORDER BY 1"
    before = db.execute(plants).fetchall()
    _, metas = tes.read(whole(day("06.07.2026", 11, limit=80), day("07.07.2026", 12, limit=70)), TODAY)
    normals = series.normalised(tes.NAME, [m.record() for m in metas])
    country = [n.place for n in normals if n.place]
    entities.apply(db, entities.clusters(country))
    assert series.sync(db, tes.NAME, normals) == 8 and series.sync(db, tes.NAME, normals) == 0
    assert db.execute(plants).fetchall() == before  # no second plant, and the plant itself stays public
    got = db.execute("SELECT DISTINCT e.name, s.access_class FROM series s JOIN entity e USING (entity_id)").fetchall()
    assert got == [("TE Šoštanj", "restricted")]
    rule_table.sync(db)
    for (sid,) in db.execute("SELECT series_id FROM series").fetchall():
        (line,) = engine.series_rules(db, sid, "sl")  # the newest limit of the page
        assert (line["value"], line["level"], line["alerts"]) == (70, "info", False)
        assert line["label"] == "mejna vrednost, kot jo navaja elektrarna"
        assert engine.hazard_marks(db, [sid]) == {sid: []}
