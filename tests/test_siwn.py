"""Amateur stations of the Slovenia Weather Network (``ingest/siwn.py``). All values are made up: the source is restricted."""

import csv
import json

import pandas as pd
import pytest

from soca_fm import completeness, semantics
from soca_fm.ingest import common, siwn
from soca_fm.jobs import backup
from soca_fm.registry import entities, normalise
from soca_fm.registry.series_names import slovenian
from soca_fm.registry.sources import ACCESS

ASKED = pd.Timestamp("2026-12-24T18:14:00Z")  # 19:14 at home


def row(name, clock="19:10:30", t="1.5", dew="0.5", rh="90", way="V", speed="36", gust="72", rain="0.0", p="1000.0"):
    wind = f'{way}&nbsp;<img src="E.gif" alt="iz smeri {way}" />&nbsp;{speed}'
    pressure = f'<table class="RMNETtable"><tr><td>{p}</td><td></td></tr></table>'
    cells = ["Kraj", f'<a href="x">{name}</a>', '<img src="fog.png" />', t, dew, rh, wind, gust, rain, pressure]
    cells += ["Ustaljen", '<span style="display:none;">-2.5</span><span>&nbsp;Nizka&nbsp;</span>', clock]
    return "<tr>\n" + "\n".join(f'<td align="center">{c}</td>' for c in cells) + "\n</tr>"


def page(*rows, heads=siwn.COLUMNS):
    th = "".join(f'<th style="x">{h.replace(" ", "<br />", 1)}</th>' for h in heads)
    return f'<table border="0" class="sortable RMNETtable">\n<thead><tr>{th}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def read(rows, before=None, seen=None, asked=ASKED):
    got = siwn.table(page(*rows))
    seen = {k: siwn.look(c, (seen or {}).get(k), asked) for k, c in got.items()}
    out = siwn.readings({"rows": got, "seen": seen, "before": before or {}}, asked)
    return {(s, v): (f"{t:%m-%d %H:%M}", x) for s, v, t, x in out}


def test_only_our_stations_and_only_a_table_that_is_known():
    names = ["Tolmin", "Vojsko", "Bezina pri Konjicah", "Rakitna", "Vipava - Pod Gradom", "Nekje"]
    assert set(siwn.table(page(*map(row, names)))) == {"rakitna", "vipava"}
    with pytest.raises(ValueError, match="other columns"):
        siwn.table(page(row("Rakitna"), heads=siwn.COLUMNS[::-1]))
    with pytest.raises(ValueError, match="none of the stations"):
        siwn.table(page(row("Vojsko")))
    with pytest.raises(ValueError, match="cells"):
        siwn.table(page(row("Rakitna").replace('<td align="center">90</td>', "")))
    with pytest.raises(ValueError, match="no table"):
        siwn.table("<html></html>")


def test_a_reading_in_our_units():
    at = "12-24 18:10"
    assert read([row("Rakitna")]) == {
        ("rakitna", "air_temp_c"): (at, 1.5), ("rakitna", "dew_point_c"): (at, 0.5), ("rakitna", "humidity_pct"): (at, 90),
        ("rakitna", "wind_speed_ms"): (at, 10), ("rakitna", "wind_gust_ms"): (at, 20),
        ("rakitna", "wind_dir_deg"): (at, 90), ("rakitna", "pressure_msl_hpa"): (at, 1000),
    }  # fmt: skip
    calm = read([row("Rakitna", way="NULL", speed="0", gust="", t="---", p="900")])
    assert {v for _, v in calm} == {"dew_point_c", "humidity_pct", "wind_speed_ms"}
    assert ("rakitna", "wind_gust_ms") not in read([row("Rakitna", speed="8", gust="4")])
    way = {w: read([row("Rakitna", way=w)])["rakitna", "wind_dir_deg"][1] for w in ("S", "J", "Z", "SV", "SSZ")}
    assert way == {"S": 0, "J": 180, "Z": 270, "SV": 45, "SSZ": 337.5}


def test_what_did_not_fit_is_not_shown():
    before = {s: ["2026-12-24T18:00:00+00:00", 1.0] for s in siwn.STATIONS}
    got = read([row(s.page, rain="1.2") for s in siwn.STATIONS.values()], before)
    assert {s for s, v in got if v == "rain_mm"} == set(siwn.STATIONS) - {"krcevina"}
    without = set(siwn.STATIONS) - {s for s, v in got if v == "pressure_msl_hpa"}
    assert without == {"loka_pri_mengsu", "stanezice", "okroglo", "dobrava"}
    assert got["rakitna", "rain_mm"] == ("12-24 18:00", 0.2)
    assert {f"siwn:{s}:{v}" for s, v in got} == {m.series_id for m in siwn.described()}  # all is described


def test_a_time_of_day_is_the_last_such_moment():
    def at(clock, asked):
        t = siwn.last(clock, pd.Timestamp(asked))
        return None if t is None else f"{t:%m-%d %H:%M}"

    assert (
        at("19:10:30", ASKED) == "12-24 18:10" and at("19:17:00", ASKED) == "12-24 18:17"
    )  # its clock is a little ahead
    assert at("23:58:00", "2026-12-24T23:03Z") == "12-24 22:58" and at("00:02:00", "2026-12-24T22:58Z") == "12-24 23:02"
    assert at("12:10:00", "2026-07-01T10:12Z") == "07-01 10:10"
    assert at("20:00:00", ASKED) is None and at("16:00:00", ASKED) is None  # of the day before; too old
    assert at("02:10:00", "2026-10-25T00:12Z") == "10-25 00:10" and at("02:10:00", "2026-10-25T01:12Z") == "10-25 01:10"
    assert at("", ASKED) is None and at("25:00:00", ASKED) is None and at("NA", ASKED) is None


def test_a_silent_station_does_not_come_back_a_day_later():
    cells = siwn.table(page(row("Rakitna")))["rakitna"]
    first = siwn.look(cells, None, ASKED)
    later = ASKED + pd.Timedelta(days=1)
    assert siwn.when(first, ASKED) is not None and siwn.look(cells, first, later) == first
    assert siwn.when(first, later) is None and read([row("Rakitna")], seen={"rakitna": first}, asked=later) == {}


def test_old_values_with_a_new_time_are_not_stored():
    seen, stored = None, []
    for i in range(30):  # every ten minutes the same values, then others
        asked = ASKED + pd.Timedelta(minutes=10 * i)
        clock = f"{asked.tz_convert(siwn.ZONE):%H:%M:%S}"
        cells = siwn.table(page(row("Rakitna", clock=clock, t="1.5" if i < 25 else str(i))))["rakitna"]
        seen = siwn.look(cells, seen, asked)
        stored.append(siwn.when(seen, asked) is not None)
    assert stored == [True] * 18 + [False] * 7 + [True] * 5


def test_a_sum_of_rain_that_midnight_does_not_change_adds_nothing():
    late, early = "2026-12-24T22:50:00+00:00", pd.Timestamp("2026-12-24T23:30Z")  # 0:30 at home
    assert siwn.since_midnight([late, 5.0], early, 5.0)[1] is None
    assert siwn.since_midnight([late, 5.0], early, 0.4)[1] == 0.4
    kept, _ = siwn.since_midnight([late, 5.0], early, 5.0)
    assert siwn.since_midnight(kept, early + pd.Timedelta(minutes=10), 5.0)[1] == 0


def test_rain_of_a_reading_that_is_empty_otherwise_is_none():
    before = {"rakitna": ["2026-12-24T18:00:00+00:00", 0.0]}
    empty = dict(t="---", dew="", rh="", way="NULL", speed="0", gust="", p="")
    assert ("rakitna", "rain_mm") not in read([row("Rakitna", **empty)], before)
    assert read([row("Rakitna", t="---", rain="0.4")], before)["rakitna", "rain_mm"] == ("12-24 18:00", 0.4)
    for left in ({"rh": "90"}, {"way": "V", "speed": "3"}, {"p": "1000.0"}):
        assert read([row("Rakitna", **empty | left)], before)["rakitna", "rain_mm"][1] == 0


def test_every_series_has_its_words_and_every_place_is_closed():
    with semantics.TABLE.open(encoding="utf-8", newline="") as f:
        known = {r["variable"]: r["long_name"] for r in csv.DictReader(f) if r["source"] == siwn.NAME}
    assert set(known) == set(siwn.QUANTITIES) and len(set(known.values())) == len(known)
    # these three go by the name of their quantity: Temperatura zraka, Rosišče, Smer vetra
    assert {v for v, n in known.items() if not slovenian(n)} == {"air_temp_c", "dew_point_c", "wind_dir_deg"}
    assert ACCESS[siwn.NAME][0] == "restricted" and f"raw/{siwn.NAME}" in backup.PRECIOUS
    places = []
    for m in siwn.described():
        n = normalise.normalise(siwn.NAME, {"source": siwn.NAME, **m.record()}, semantics.rows())
        assert not n.needs_review, (n.key, n.review)
        assert (n.statistic, n.time_label) == (m.statistic, m.time_label)
        places.append(n.place)
        quality = "settlement" if m.station_id == "ziri" else "exact"
        assert normalise.position(siwn.NAME, m.record())[2] == quality
    got = entities.clusters(places)
    assert len(got) == len(siwn.STATIONS) == 12 and {c.access() for c in got} == {"restricted"}
    assert completeness.feed_of(siwn.NAME, "siwn:rakitna:air_temp_c") is not None


@pytest.fixture
def site(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())

    class Site:
        def __init__(self):
            self.status, self.asked, self.now, self.rain = 200, [], ASKED, "1.0"
            self.cells = {}

    s = Site()

    def fetch(session, url, **kw):
        assert kw["attempts"] == 1 and kw["allow_redirects"] is False
        s.asked.append(url)

        class Answer:
            status_code = s.status
            clock = f"{s.now.tz_convert(siwn.ZONE):%H:%M:%S}"
            content = page(row("Rakitna", clock=clock, rain=s.rain, **s.cells)).encode("iso-8859-2")

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise OSError(self.status_code)

        return Answer()

    monkeypatch.setattr(siwn, "fetch", fetch)
    monkeypatch.setattr(siwn.Network, "now", lambda self: s.now)
    return s


def test_rain_goes_on_over_a_restart_and_all_is_described_at_once(site):
    assert siwn.Network(session=object()).run(once=True) == {"page": 7} and site.asked == [siwn.PAGE]
    site.now, site.rain = ASKED + pd.Timedelta(minutes=10), "1.4"
    n = siwn.Network(session=object())
    kept = n.fetch("page")
    df, metas = n.parse("page", kept, site.now)
    got = df[df["series_id"] == "siwn:rakitna:rain_mm"]
    assert got["value"].tolist() == [0.4] and got["timestamp"].tolist() == [ASKED] and len(df) == 8
    assert "siwn:senovo:rain_mm" in {m.series_id for m in metas}
    assert json.loads(kept)["rows"]["rakitna"][siwn.PRESSURE] == "1000.0"  # the raw file has it as it came


def test_an_empty_reading_does_not_move_the_sum_that_is_remembered(site):
    n = siwn.Network(session=object())
    n.fetch("page")
    before = n._notes()["rain"]
    site.now, site.rain = ASKED + pd.Timedelta(minutes=10), "0.0"
    site.cells = dict(t="", dew="", rh="", way="NULL", speed="0", gust="", p="")
    n.fetch("page")
    assert before["rakitna"][1] == 1 and n._notes()["rain"] == before


@pytest.mark.parametrize("status", [302, 401, 403, 404, 429])
def test_a_refusal_ends_a_day_of_asking(site, status):
    site.status = status
    assert siwn.Network(session=object()).run(once=True)["page"] == -1
    assert siwn.Network(session=object()).run(once=True) == {} and site.asked == [siwn.PAGE]
