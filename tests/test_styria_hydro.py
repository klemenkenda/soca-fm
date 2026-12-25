"""Wells in Styria along the border Mura (``ingest/styria_hydro.py``)."""

import copy
import json
import logging

import pandas as pd
import pytest

from soca_fm import completeness, semantics
from soca_fm.ingest import common, styria_hydro
from soca_fm.registry import normalise
from soca_fm.registry.series_names import slovenian
from soca_fm.registry.sources import ACCESS

KEY = "styria_hydro:6002691:gw_level_m_asl"
NOW = pd.Timestamp("2026-12-25T17:15:00Z")


def well(number, *values, unit="m.ü.A.", day="2026-12-25"):
    return {
        "messstellen": [
            {
                "eigenschaften": {
                    "arbeitsgebiet": "Grundwasser",
                    "dbmsNr": number,
                    "erstellungsZeitpunkt": "2026-12-25T18:15:35.232412",
                    "hinweis": "Achtung - ungeprüfte Rohdaten!",
                    "messstellenBezeichnung": "Dietzen, Bl  39116",
                    "zustaendig": "Hydrografischer Dienst",
                },
                "geometrie": {"koordinaten": {"breite": 46.703, "laenge": 15.9315}, "typ": "punkt"},
                "typ": "messstelle",
                "werte": [{"datum": f"{day}T{h}:00", "wert": v} for h, v in values],
                "einheiten": {"grundwasserstand": unit},
            }
        ],
        "typ": "messstellenSammlung",
    }


def answer(*parts):
    return json.dumps(parts).encode()


@pytest.fixture
def poller(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())

    def one(*answers, at=NOW):
        got = []
        for a in answers:  # a new one each time, as after a restart
            p = styria_hydro.Wells(session=object())
            monkeypatch.setattr(p, "fetch", lambda feed, a=a: a)
            monkeypatch.setattr(p, "now", lambda: at)
            got.append(p.run(once=True)["level"])
        return got

    return one


def parse(payload, at=NOW):
    df, metas = styria_hydro.Wells(session=object()).parse("level", payload, at)
    return [(k, f"{t:%d %H:%M}", v) for k, t, v in df.itertuples(index=False)], metas


def test_a_value_its_time_and_its_place(poller):
    got, (m,) = parse(answer(well(6002691, ("13:00", 210.88451), ("14:00", None)), well(1, ("13:00", 5.0))))
    assert got == [(KEY, "25 12:00", 210.885)]  # not the well that is far away
    assert (m.station_name, m.unit, m.period) == ("Dietzen, Bl 39116", "m a.s.l.", "1 hour")
    summer = answer(well(6002691, ("13:00", 210.0), day="2026-07-01"))
    assert parse(summer)[0] == [(KEY, "01 12:00", 210.0)]  # UTC+1 all year


def test_another_unit_or_none_of_our_wells_is_an_error():
    with pytest.raises(ValueError, match="not known"):
        parse(answer(well(6002691, unit="cm")))
    with pytest.raises(ValueError, match="none of our wells"):
        parse(answer(well(1)))


def test_values_ahead_of_us_are_left_out_and_reported(poller, caplog):
    with caplog.at_level(logging.ERROR):
        assert parse(answer(well(6002691, ("18:00", 1.0), ("19:00", 2.0))))[0] == [(KEY, "25 17:00", 1.0)]
    assert "time zone" in caplog.text


def test_only_what_is_new_late_or_changed_is_stored(poller):
    first = answer(well(6002691, ("11:00", 1.0), ("14:00", 1.1)))
    late = answer(well(6002691, ("11:00", 1.0), ("12:00", 1.2), ("14:00", 1.1)))
    changed = answer(well(6002691, ("11:00", 1.0), ("12:00", 1.2), ("14:00", 1.3)))
    assert poller(first, first, late, changed, changed) == [2, 0, 1, 1, 0]


def test_what_could_not_be_stored_comes_again(poller, monkeypatch):
    a = answer(well(6002691, ("11:00", 1.0)))
    with monkeypatch.context() as m:
        m.setattr(styria_hydro.Wells, "_stage", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
        assert poller(a) == [-1]
    assert poller(a) == [1]


def test_what_is_long_past_is_forgotten(poller):
    poller(answer(well(6002691, ("11:00", 1.0))))
    poller(answer(well(6002691, ("11:00", 2.0), day="2026-12-30")), at=NOW + pd.Timedelta(days=5))
    held = json.loads((common.RAW_DIR / "styria_hydro" / "_polls" / "held.json").read_text("utf-8"))
    assert held == {KEY: {"2026-12-30T10:00:00+00:00": 2.0}}


def test_every_series_has_a_meaning_and_a_public_place():
    _, (m,) = parse(answer(well(6002691, ("11:00", 1.0))))
    n = normalise.normalise("styria_hydro", {"source": "styria_hydro", **copy.deepcopy(m.record())}, semantics.rows())
    assert not n.needs_review, n.review
    assert (n.quantity_code, n.place.kind, dict(n.place.attrs)["country"]) == ("groundwater_level", "groundwater", "AT")
    assert slovenian(styria_hydro.LABEL) and ACCESS["styria_hydro"][0] == "public" and not n.official


def test_a_well_is_judged_by_itself_and_only_after_a_day_and_a_half():
    assert completeness.feed_of("styria_hydro", KEY) == "6002691"
    assert completeness.rule_of("styria_hydro", "6002691").delay_h == 36
