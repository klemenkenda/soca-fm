"""Offline tests for the NAP B2B parsers (synthetic DATEX II v3 snippets)."""
import gzip
import gzip

import pandas as pd

from soca_fm.ingest import nap

FETCHED = pd.Timestamp("2026-12-18T11:20:00Z")

WEATHER = b"""<?xml version="1.0" encoding="utf-8"?>
<ElaboratedDataPublication xmlns="http://datex2.eu/schema/3/d2Payload"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
 <physicalQuantity xsi:type="SinglePhysicalQuantity">
  <pertinentLocation><coordinatesForDisplay><latitude>46.5</latitude><longitude>14.5</longitude></coordinatesForDisplay></pertinentLocation>
  <source><sourceIdentification>101</sourceIdentification></source>
  <basicData xsi:type="TemperatureInformation">
   <measurementOrCalculationTime><timeValue>2026-12-18T11:11:00Z</timeValue></measurementOrCalculationTime>
   <temperature><airTemperature><temperature>-2.5</temperature></airTemperature></temperature>
  </basicData>
 </physicalQuantity>
 <physicalQuantity xsi:type="SinglePhysicalQuantity">
  <pertinentLocation><predefinedLocationReference id="144"/></pertinentLocation>
  <basicData xsi:type="TravelTimeData">
   <measurementOrCalculationTime><timeValue>2026-12-18T12:17:21</timeValue></measurementOrCalculationTime>
   <travelTime><duration>2.7</duration></travelTime>
   <freeFlowTravelTime><duration>1.0</duration></freeFlowTravelTime>
  </basicData>
 </physicalQuantity>
</ElaboratedDataPublication>"""

PARKING = b"""<?xml version="1.0" encoding="utf-16"?><payload><publicationTime>2026-12-18T11:16:07+00:00</publicationTime>
<parkingStatusInformation><reference id="131-0005"/><occupancy><numberOfVacantSpaces>5</numberOfVacantSpaces></occupancy>
</parkingStatusInformation></payload>"""


def test_quantity_parser_ids_units_and_local_time():
    meta = {}
    df = nap.parse("weather_dars", WEATHER, FETCHED, meta)
    got = dict(zip(df.series_id, df.value))
    assert got["nap:weather_dars:101:airTemperature"] == -2.5
    assert got["nap:weather_dars:144:travelTime"] == 2.7
    assert meta["nap:weather_dars:101:airTemperature"]["unit"] == "°C"
    assert meta["nap:weather_dars:101:airTemperature"]["lat"] == 46.5
    # timestamps without offset are Ljubljana local time (CET = UTC+1)
    t = df.loc[df.series_id == "nap:weather_dars:144:travelTime", "timestamp"].iloc[0]
    assert t == pd.Timestamp("2026-12-18T11:17:21Z")


def test_fcd_keeps_only_travel_time():
    df = nap.parse("fcd", WEATHER, FETCHED, {})
    assert set(df.series_id.str.split(":").str[3]) <= {"travelTime"}


def test_parking_with_false_utf16_declaration():
    df = nap.parse("parking", PARKING, FETCHED, {})
    assert df.series_id.tolist() == ["nap:parking:131-0005:numberOfVacantSpaces"]
    assert df.value.tolist() == [5.0]


def names(reader, xml):
    return nap.parse_names(reader, nap._xml(xml.encode()))


def test_names_are_those_people_use():
    assert nap.clean_name("CVP - Kranj - most") == "Kranj - most" and nap.clean_name("VP - Dragomer") == "Dragomer"
    assert nap.clean_name("Terme_Olimia ") == "Terme Olimia" and nap.clean_name("Cvpetje") == "Cvpetje"
    assert nap.clean_name("Test") is None and nap.clean_name("CVP - ") is None and nap.clean_name(None) is None
    assert nap.clean_name("undefined") is None


def test_names_of_road_weather_and_of_wind_by_its_position():
    assert names("source", """<x><source><sourceIdentification>DRSI2;216</sourceIdentification><sourceName><values>
        <value lang="sl">Pečica</value></values></sourceName></source><source><sourceIdentification>DRSI2;3</sourceIdentification>
        <sourceName><values><value lang="sl">Test</value></values></sourceName></source></x>""") == {"216": "Pečica"}
    assert names("position", """<x><siteMeasurements><measuredValue index="1"><measuredValue><measurementEquipmentTypeUsed>
        <values><value lang="sl">WSS</value><value lang="sl">Ajdovščina zahod</value></values></measurementEquipmentTypeUsed>
        <basicData><latitude>45.885986</latitude><longitude>13.887062</longitude></basicData></measuredValue></measuredValue>
        </siteMeasurements></x>""") == {nap._spot(45.885986, 13.887062): "Ajdovščina zahod"}


def test_names_of_sites_say_the_town_when_the_name_does_not():
    def site(name, city, operator="Celje"):
        return f"""<energyInfrastructureSite id="{name}"><name><values><value>{name}</value></values></name>
            <locationReference><city><values><value>{city}</value></values></city></locationReference>
            <operator><name><values><value>Firma</value></values></name><city><values><value>{operator}</value></values></city>
            </operator></energyInfrastructureSite>"""

    assert names("table", f"<x>{site('MOL bencinski servis', 'Prevalje')}{site('Prešernova Velenje', 'Velenje')}</x>") == {
        "MOL bencinski servis": "MOL bencinski servis, Prevalje", "Prešernova Velenje": "Prešernova Velenje"}
    park = """<x><hierarchyElementGeneral id="56"><name><values><value>Ravne (Kozina)</value></values></name>
        <operator><city><values><value>Celje</value></values></city></operator></hierarchyElementGeneral></x>"""
    assert names("table", park) == {"56": "Ravne (Kozina)"}


def _section(number, road, line):
    return (
        f'<predefinedLocationReference xsi:type="PredefinedLocation" id="{number}" version="7" xmlns="http://datex2.eu/schema/3/locationReferencing">'
        f"<location><gmlLineString><posList>{line}</posList></gmlLineString><linearElement><roadName><values>"
        f'<value lang="sl">{road}</value></values></roadName><roadNumber>0001</roadNumber></linearElement></location>'
        "</predefinedLocationReference>"
    )


def test_road_sections_are_read_piece_by_piece_from_a_table_packed_twice():
    page = (
        '<?xml version="1.0"?><PredefinedLocationsPublication profileVersion="15943">'
        + _section(70, "AC-A2", "46.45395391 13.98982809 46.45350910 13.99003090")
        + _section(71, "LC-102120", "46.1 14.1")  # one point is no line
        + _section(72, "R3-714", "46.1 14.1 46.2 14.2 46.3 14.3")
        + "</PredefinedLocationsPublication>"
    ).encode()
    expected = [
        ("15943", "70", "AC-A2", "LINESTRING(13.989828 46.453954, 13.990031 46.453509)"),
        ("15943", "72", "R3-714", "LINESTRING(14.100000 46.100000, 14.200000 46.200000, 14.300000 46.300000)"),
    ]
    for payload in (page, gzip.compress(page), gzip.compress(gzip.compress(page))):
        for block in (50, 1 << 20):
            assert list(nap.parse_sections(nap.unpacked(payload), block)) == expected
