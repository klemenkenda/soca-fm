import datetime as dt

import pandas as pd

from soca_fm.ingest import entsoe, jao, plants_live

OUTAGE = """<?xml version="1.0"?><Unavailability_MarketDocument xmlns="urn:x"><docStatus><value>{status}</value></docStatus>
<TimeSeries><businessType>A54</businessType>
<production_RegisteredResource.pSRType.powerSystemResources.mRID>U1</production_RegisteredResource.pSRType.powerSystemResources.mRID>
<production_RegisteredResource.pSRType.powerSystemResources.name>Unit 1</production_RegisteredResource.pSRType.powerSystemResources.name>
<production_RegisteredResource.pSRType.powerSystemResources.nominalP>500</production_RegisteredResource.pSRType.powerSystemResources.nominalP>
<Available_Period><timeInterval><start>2025-01-01T02:30Z</start><end>2025-01-01T05:00Z</end></timeInterval>
<resolution>PT1M</resolution><Point><position>1</position><quantity>0</quantity></Point>
<Point><position>61</position><quantity>200</quantity></Point></Available_Period></TimeSeries></Unavailability_MarketDocument>"""


def test_outage_event_becomes_hourly_unavailable_mw():
    ev = entsoe.parse_outage(OUTAGE.format(status="A05"))
    h = entsoe.outages_hourly(ev, dt.date(2025, 1, 1), dt.date(2025, 1, 1))
    assert len(h) == 24 and h["series_id"].iloc[0] == "entsoe:si:outage_generation:U1:forced"
    assert h["value"].tolist()[:6] == [0, 0, 500, 500, 300, 0]
    assert entsoe.parse_outage(OUTAGE.format(status="A09")).empty   # cancelled


def test_net_position_import_is_negative():
    ts = ("<TimeSeries><in_Domain.mRID>{i}</in_Domain.mRID><Period><timeInterval><start>2025-01-01T0{h}:00Z</start>"
          "<end>2025-01-01T0{e}:00Z</end></timeInterval><resolution>PT60M</resolution><Point><position>1</position>"
          "<quantity>100</quantity></Point></Period></TimeSeries>")
    xml = '<D xmlns="urn:x">' + ts.format(i=entsoe.SI, h=0, e=1) + ts.format(i="REGION", h=1, e=2) + "</D>"
    assert entsoe.parse_xml(xml, "net_position_da")["value"].tolist() == [-100, 100]


def test_jao_keeps_only_slovenian_columns():
    d = jao.tidy_rows([{"id": 1, "dateTimeUtc": "2025-01-01T00:00:00Z", "border_AT_SI": 5, "border_AT_HU": 6,
                        "hub_SI": 7, "minSI": 8}], "x")
    assert set(d["value"]) == {5, 7, 8}


def test_live_pages():
    now = pd.Timestamp("2026-12-19 10:00", tz="UTC")
    rows, _ = plants_live.parse_dem('<div class="elektrarna-list"><a href="#">HE Fala</a><p style="x">1.308,3 <span>', now)
    assert rows == [("dem:he_fala:discharge", now, 1308.3)]
    page = ('Podatki osveženi <sup>(1)</sup>: <b>19. 12. 2026 11:19</b><p>Stanje elektrarne: <strong>Obratuje</strong>'
            '<div class="meteo__location"><h3>Reka Sava</h3><dl><dt>Temperatura</dt> <dd><b>6</b> °C</dd>'
            '<dt>Pretok</dt><dd><b>***</b></dd></dl>')
    rows, _ = plants_live.parse_nek(page, now)
    assert [(r[0], r[2]) for r in rows] == [("nek:nek:operating", 1.0), ("nek:sava_nek:water_temp", 6.0)]
    assert rows[0][1] == pd.Timestamp("2026-12-19 10:19", tz="UTC")


def test_four_second_resolution():
    assert entsoe._dur("PT4S") == pd.Timedelta(seconds=4) and entsoe._dur("PT15M") == pd.Timedelta(minutes=15)
