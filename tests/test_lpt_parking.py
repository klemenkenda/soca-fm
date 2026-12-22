"""Car parks of Ljubljana (``ingest/lpt_parking.py``). The fixture is the page's table of 2026-12-22, cut to 8 rows."""

from pathlib import Path

import pandas as pd
import pytest

from soca_fm import semantics
from soca_fm.ingest import common, lpt_parking
from soca_fm.registry import normalise

PAGE = (Path(__file__).parent / "fixtures" / "lpt_parking" / "page.html").read_text("utf-8")
ASKED = pd.Timestamp("2026-12-22 21:32:10", tz="UTC")


def test_visitors_spaces_at_the_time_of_the_page_and_only_where_a_number_is_given():
    df, metas = lpt_parking.parse(PAGE, ASKED)
    got = df.set_index("series_id")["value"]
    assert got["lpt_parking:ph-kongresni-trg:free_spaces"] == 152 and got["lpt_parking:mirje:free_spaces"] == 1
    # for tenants only, a P+R site, and one that says no more than "free"
    assert not {"komanova-ulica", "pr-barje", "tacen"} & set(df["series_id"].str.split(":").str[1])
    assert len(df) == 5 and set(df["timestamp"]) == {pd.Timestamp("2026-12-22 21:27", tz="UTC")}
    m = {m.station_id: m.record() for m in metas}
    assert m["ph-kongresni-trg"]["station_name"] == "PH Kongresni trg" and m["ph-kongresni-trg"]["capacity"] == 336
    assert m["ph-kongresni-trg"]["coord_source"] == "OpenStreetMap" and not m["bezigrad"].get("coord_source")


def test_every_series_has_a_meaning_and_a_place():
    for m in lpt_parking.parse(PAGE, ASKED)[1]:
        n = normalise.normalise("lpt_parking", {"source": "lpt_parking", **m.record()}, semantics.rows())
        assert not n.needs_review, (m.series_id, n.review)
        assert (n.place.type, n.place.scheme, n.place.code) == ("car_park", "lpt_parking", m.station_id)
        assert n.quantity_code == "vacant_spaces" and n.unit == "{count}"
    assert all(45.98 < p[0] < 46.13 and 14.4 < p[1] < 14.62 for p in lpt_parking.PLACES.values())


@pytest.mark.parametrize(
    ("clock", "asked", "at"),
    [
        ("22:27", "2026-12-22 21:32", "2026-12-22 21:27"),  # winter
        ("22:27", "2026-07-01 20:32", "2026-07-01 20:27"),  # summer
        ("23:57", "2026-12-22 23:02", "2026-12-22 22:57"),  # asked after midnight
        ("00:02", "2026-12-22 23:01", "2026-12-22 23:02"),  # the page's clock is a little ahead of ours
        ("02:40", "2026-10-25 00:42", "2026-10-25 00:40"),  # the hour that comes twice: the first time
        ("02:40", "2026-10-25 01:42", "2026-10-25 01:40"),  # and the second
    ],
)
def test_the_clock_without_a_date_gets_the_day_of_the_request(clock, asked, at):
    assert lpt_parking.moment(clock, pd.Timestamp(asked, tz="UTC")) == pd.Timestamp(at, tz="UTC")


def test_an_old_clock_and_an_unknown_table_are_errors():
    with pytest.raises(ValueError, match="stands still"):
        lpt_parking.parse(PAGE, ASKED + pd.Timedelta(hours=2))
    with pytest.raises(ValueError, match="columns"):
        lpt_parking.read(PAGE.replace(">Prosta<", ">Oddana<"))
    with pytest.raises(ValueError, match="table"):
        lpt_parking.read("<html>Vzdrževanje</html>")


def test_a_page_that_stands_still_stores_nothing(tmp_path, monkeypatch):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())

    class Answer:
        content = PAGE.encode()

        def raise_for_status(self):
            pass

    monkeypatch.setattr(lpt_parking, "fetch", lambda *a, **kw: Answer())
    p = lpt_parking.Parks(session=object())
    monkeypatch.setattr(p, "now", lambda: ASKED)
    assert p.run(once=True) == {"parks": 5}
    assert p.run(once=True) == {"parks": 0}
    Answer.content = PAGE.replace("22:27", "22:32").encode()
    assert p.run(once=True) == {"parks": 5}
