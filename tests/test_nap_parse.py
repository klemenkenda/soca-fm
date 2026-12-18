"""Offline tests for the NAP B2B parsers (synthetic DATEX II v3 snippets)."""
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
