"""Weather across the Croatian border (``ingest/dhmz.py``)."""

import types

import pandas as pd
import pytest

from soca_fm import completeness, semantics
from soca_fm.ingest import common, dhmz
from soca_fm.registry import normalise
from soca_fm.registry.series_names import slovenian
from soca_fm.registry.sources import ACCESS

NOW = pd.Timestamp("2026-12-25T20:01:00Z")


def station(name, temp="3.4", humidity="93", pressure="1027.3", way="NE", speed="0.3"):
    return (
        f"<Grad autom='1'><GradIme>{name}</GradIme><Lat>45.594</Lat><Lon>14.631 </Lon><Podatci><Temp> {temp}</Temp>"
        f"<Vlaga>{humidity}</Vlaga><Tlak>{pressure}</Tlak><TlakTend>-</TlakTend><VjetarSmjer>{way}</VjetarSmjer>"
        f"<VjetarBrzina> {speed}</VjetarBrzina><Vrijeme>magla</Vrijeme></Podatci></Grad>"
    )


def file(*stations, day="25.12.2026", hour="20"):
    head = f"<DatumTermin><Datum>{day}</Datum><Termin>{hour}</Termin></DatumTermin>"
    return f"<?xml version='1.0' encoding='UTF-8'?><Hrvatska>{head}{''.join(stations)}</Hrvatska>".encode()


def parse(payload, at=NOW):
    df, metas = dhmz.Weather(session=object()).parse("weather", payload, at)
    return {k.removeprefix("dhmz:"): (f"{t:%d %H:%M}", v) for k, t, v in df.itertuples(index=False)}, metas


def test_the_values_of_our_stations_only():
    got, metas = parse(file(station("Parg-Čabar", pressure="923.5*"), station("Zadar")))
    assert got == {
        "parg:air_temp_c": ("25 19:00", 3.4),
        "parg:rh_pct": ("25 19:00", 93),
        "parg:pressure_hpa": ("25 19:00", 923.5),  # at the station: marked by a star
        "parg:wind_speed_ms": ("25 19:00", 0.3),
        "parg:wind_dir_deg": ("25 19:00", 45),
    }
    assert {(m.station_name, m.lat, m.lon) for m in metas} == {("Parg-Čabar", 45.594, 14.631)}


def test_what_stands_for_no_value():
    got, _ = parse(file(station("Bosiljevo", humidity="0", pressure="-", way="-", speed="-")))
    assert set(got) == {"bosiljevo:air_temp_c"}
    calm, _ = parse(file(station("Opatija", way="C", speed="0.0")))
    assert calm["opatija:wind_speed_ms"][1] == 0 and "opatija:wind_dir_deg" not in calm
    assert calm["opatija:pressure_msl_hpa"][1] == 1027.3


@pytest.mark.parametrize(
    "day, hour, now, utc",
    [
        ("13.09.2026", "20", "2026-09-13T18:44Z", "13 18:00"),  # as an old public copy of the file had it
        ("25.12.2026", "24", "2026-12-25T23:05Z", "25 23:00"),
        ("26.12.2026", "0", "2026-12-25T23:05Z", "25 23:00"),
    ],
)
def test_the_hour_is_local_time(day, hour, now, utc):
    got, _ = parse(file(station("Rijeka"), day=day, hour=hour), pd.Timestamp(now))
    assert got["rijeka:air_temp_c"][0] == utc


def test_the_hour_that_comes_twice_is_left_out():
    assert parse(file(station("Rijeka"), day="25.10.2026", hour="2"), pd.Timestamp("2026-10-25T01:20Z")) == ({}, [])


def test_a_file_that_cannot_be_of_now_is_an_error():
    for wrong in (file(station("Rijeka"), hour="22"), file(station("Rijeka"), day="24.12.2026")):
        with pytest.raises(ValueError, match="cannot be now"):
            parse(wrong)
    with pytest.raises(ValueError, match="none of our stations"):
        parse(file(station("Zadar")))


@pytest.fixture
def ask(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())
    poller, asked = dhmz.Weather(session=object()), []
    monkeypatch.setattr(poller, "now", lambda: NOW)

    def one(status, content=b"", etag=None):
        def answer(session, url, headers, **kw):
            asked.append(headers.get("If-None-Match"))
            return types.SimpleNamespace(
                status_code=status,
                content=content,
                headers={"ETag": etag} if etag else {},
                raise_for_status=lambda: None,
            )

        monkeypatch.setattr(dhmz, "fetch", answer)
        return poller.run(once=True).get("weather")

    return types.SimpleNamespace(one=one, asked=asked, poller=poller)


def test_only_a_changed_file_is_fetched_and_only_new_values_are_stored(ask):
    first = file(station("Rijeka"))
    assert ask.one(200, first, "a") == 5
    assert ask.one(304) == 0
    assert not ask.poller.rests()  # an unchanged file is no refusal
    later = file(station("Rijeka", temp="3.5"), station("Opatija"))  # a corrected value, and a late station
    assert ask.one(200, later, "b") == 6
    ask.one(304)
    assert ask.asked == [None, "a", "a", "b"]


def test_what_could_not_be_stored_is_asked_for_again(ask, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(dhmz.RestingPoller, "_stage", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
        assert ask.one(200, file(station("Rijeka")), "a") == -1
    assert ask.one(200, file(station("Rijeka")), "a") == 5
    assert ask.asked == [None, None]


def test_after_a_refusal_nothing_is_asked_for_a_day(ask):
    assert ask.one(403) == -1
    assert ask.poller.rests()


def test_every_series_has_a_meaning_and_a_public_place():
    _, metas = parse(file(station("Parg-Čabar", pressure="923.5*"), station("Rijeka")))
    assert {m.variable for m in metas} == set(dhmz.QUANTITIES)
    for m in metas:
        n = normalise.normalise("dhmz", {"source": "dhmz", **m.record()}, semantics.rows())
        assert not n.needs_review, n.review
        assert (n.place.kind, dict(n.place.attrs)["country"]) == ("meteo", "HR")
    unnamed = {v for v, q in dhmz.QUANTITIES.items() if not slovenian(q.label)}
    assert unnamed == {"air_temp_c", "wind_dir_deg"}  # these have the name of their quantity
    assert ACCESS["dhmz"][0] == "public"
    assert completeness.feed_of("dhmz", metas[0].series_id) == "parg"
