"""Events (plan 10): the readers of the raw files, the upsert, the loader's dispatch, the endpoint.

The first tests need nothing; those with ``store`` need a database (see conftest).
"""

import datetime as dt
import gzip
import io
import json
import os
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from soca_fm.events import accidents, earthquakes, interventions, lightning, outages, road
from soca_fm.events import files as event_files
from soca_fm.events import store as event_store
from soca_fm.ingest import common

UTC = dt.timezone.utc
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def data(tmp_path, monkeypatch):
    """An empty data directory of its own."""
    for name, sub in (("DATA_DIR", ""), ("RAW_DIR", "raw"), ("PROVENANCE_DIR", "provenance"), ("OUTBOX_DIR", "outbox")):
        monkeypatch.setattr(common, name, tmp_path / sub if sub else tmp_path)
    monkeypatch.delenv("SOCA_FM_NO_OUTBOX", raising=False)
    return tmp_path


def put(data, rel, content, mtime=None):
    p = data / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    if mtime is not None:
        os.utime(p, (mtime.timestamp(), mtime.timestamp()))
    return p


# ------------------------------------------------------------------ the files, as the connectors write them
ARSO_CSV = """event_id,time,lat,lon,depth_km,magnitude,n_stations,location,felt,felt_reports,intensity,ems,revision,updated,orid,url_seismogram,url_intensity,first_seen,last_seen,withdrawn_at
876523,2026-12-20T04:03:19Z,46.36,15.16,0,0.9,5,3 km V od Velenja,1,3,,,0,2026-12-20T13:00:00Z,26783,,,2026-12-20T13:00:32Z,2026-12-20T13:00:32Z,
876503,2026-12-19T04:59:08Z,45.75,15.19,7,3.2,7,6 km J od Novega mesta,1,28,IV,4,0,2026-12-20T13:00:00Z,26717,,,2026-12-19T10:37:08Z,2026-12-20T13:00:32Z,
876400,2026-12-18T11:00:00Z,46.07,13.63,0,1.4,4,Anhovo,0,0,,,0,2026-12-18T12:00:00Z,26700,,,2026-12-18T12:37:08Z,2026-12-19T13:00:32Z,2026-12-20T13:00:32Z
"""
EMSC_CSV = """EventID,Time,Latitude,Longitude,Depth/km,Author,Catalog,Contributor,ContributorID,MagType,Magnitude,MagAuthor,EventLocationName
20261219_0000100,2026-12-19T04:59:10.40Z,45.77,15.21,8.0,EMSC,EMSC-RTS,EMSC,2106700,ml,3.3,EMSC,SLOVENIA
20261219_0000263,2026-12-19T21:11:09.64Z,46.5086,13.0803,6.0,OGS,EMSC-RTS,OGS,2106768,ml,1.0,OGS,NORTHERN ITALY
20261219_0000300,2026-12-19T05:00:30.00Z,45.76,15.20,8.0,EMSC,EMSC-RTS,EMSC,2106701,ml,1.1,EMSC,SLOVENIA
"""
FLASHES = """slot,time,lat,lon,duration_ms,footprint_px,groups,events
2026-12-11T12:40Z,2026-12-11T12:47:27.777999Z,45.9567,16.4133,167.0,10.0,22.0,49.0
2026-12-11T12:40Z,2026-12-11T12:49:53.342000Z,45.9351,16.4619,83.0,6.0,18.0,56.0
"""
POLICE = ["ZaporednaStevilkaPN", "KlasifikacijaNesrece", "UpravnaEnotaStoritve", "DatumPN", "UraPN", "VNaselju",
          "GeoKoordinataX", "GeoKoordinataY", "ZaporednaStevilkaOsebeVPN", "Povzrocitelj", "Starost", "Spol",
          "Drzavljanstvo", "PoskodbaUdelezenca", "VrednostAlkotesta"]


def police_zip(year, rows):
    lines = [";".join(POLICE)]
    for nr, cls, day, hour, north, east, person in rows:
        lines.append(";".join([str(nr), cls, "POSTOJNA", day, str(hour), "DA", str(north), str(east), str(person),
                               "POVZROČITELJ", "52", "MOŠKI", "SLOVENIJA", "BREZ POŠKODBE", ",40"]))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"pn{year}.csv", "\n".join(lines).encode("cp1250"))
    return buf.getvalue()


def situation(rid, kind, start, end=None, lat=45.805355, lon=13.978115, severity="unknown", extra=""):
    ident = f' id="{rid}"' if rid else ""
    end = f"<overallEndTime>{end}</overallEndTime>" if end else ""
    return f"""
  <situation xmlns="http://datex2.eu/schema/3/situation">
    <situationRecord xsi:type="{kind}"{ident} version="1">
      <situationRecordCreationTime>{start}</situationRecordCreationTime>
      <severity>{severity}</severity>
      <validity><validityTimeSpecification xmlns="http://datex2.eu/schema/3/common">
        <overallStartTime>{start}</overallStartTime>{end}
      </validityTimeSpecification></validity>
      <generalPublicComment><comment><values xmlns="http://datex2.eu/schema/3/common">
        <value lang="sl">H4, oviran promet, vozilo v SOS niši.</value><value lang="en">H4, traffic obstructed.</value>
      </values></comment></generalPublicComment>{extra}
      <locationReference xmlns:q1="http://datex2.eu/schema/3/locationReferencing" xsi:type="q1:PointLocation">
        <q1:supplementaryPositionalDescription><q1:locationDescription><values xmlns="http://datex2.eu/schema/3/common">
          <value lang="sl">H4, Nova Gorica - Razdrto</value></values></q1:locationDescription></q1:supplementaryPositionalDescription>
        <q1:pointByCoordinates><q1:pointCoordinates><q1:latitude>{lat}</q1:latitude><q1:longitude>{lon}</q1:longitude>
        </q1:pointCoordinates></q1:pointByCoordinates>
        <q1:alertCPoint><q1:alertCDirection><q1:alertCDirectionCoded>negative</q1:alertCDirectionCoded></q1:alertCDirection></q1:alertCPoint>
      </locationReference>
    </situationRecord>
  </situation>"""


def nap_poll(*situations):
    body = ('<?xml version="1.0" encoding="utf-8"?><SituationPublication xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'lang="sl" modelBaseVersion="3">' + "".join(situations) + "</SituationPublication>")
    return gzip.compress(body.encode("utf-8"))


def spin_row(when, group, subgroup, event, mid, town, cost=0.0, people=2, text=None):
    row = {"leto": int(when[:4]), "nastanekCas": when, "dogodekSkupinaId": group, "dogodekSkupinaNaziv": "X",
           "dogodekPodskupinaId": subgroup, "dogodekPodskupinaNaziv": "Y", "dogodekId": event, "dogodekNaziv": "z",
           "coezrId": 10013, "coezrNaziv": "KRANJ", "obcinaMID": mid, "obcinaNaziv": town, "ezrNaziv": "PGD",
           "steviloLokacij": 1, "steviloPosredovanj": 1, "lokacijaAktiviranjeEZRSodelujociSestevek": people,
           "lokacijaAktiviranjeEZRMrtviSestevek": 0, "lokacijaAktiviranjeEZRPoskodovaniSestevek": 0,
           "lokacijaAktiviranjeEZRStroskiSestevek": cost}
    if text:
        row["opis"] = text
    return row


def spin_year(rows):
    return gzip.compress(json.dumps({"statusCode": 200, "value": rows}).encode("utf-8"))


SECRET = "Janez Novak je padel po stopnicah"


def live_parquet(path, rows):
    """start, type, event, municipality, lat, lon; and a text column that must never be read."""
    d = pd.DataFrame(rows, columns=["start", "type", "event", "municipality", "lat", "lon"])
    d["start"] = pd.to_datetime(d["start"], utc=True)
    d["reported"] = d["start"] + pd.Timedelta(minutes=2)
    d["text"] = SECRET
    path.parent.mkdir(parents=True, exist_ok=True)
    d.to_parquet(path, index=False)
    return path


def outage_table(path, rows):
    d = pd.DataFrame(rows, columns=["series_id", "timestamp", "value"])
    d["timestamp"] = pd.to_datetime(d["timestamp"], utc=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    d.to_parquet(path, index=False)
    return path


GEN, LINE = "entsoe:si:outage_generation:28W-G-000000054N:forced", "entsoe:si:outage_line:10T-AT-SI-00001T:planned"


# ------------------------------------------------------------------ without a database
def test_every_type_has_its_parent_and_every_reader_writes_known_types():
    codes = event_store.type_codes()
    rows = pd.read_csv(event_store.TYPES)
    assert set(rows["parent"].dropna()) <= codes and rows["code"].is_unique
    assert rows["severity_scale"].notna().all()
    from soca_fm.ingest import sos112

    assert set(road.TYPES.values()) | {"closure", "road_event_other"} <= codes
    assert {interventions._type(s) for s, _ in sos112.GROUPS.values()} | {"intervention_medical"} <= codes
    assert {interventions._type(s) for s, _ in sos112.LIVE_TYPES.values()} <= codes


SAMPLES = ["raw/arso_potresi/files/events.csv", "raw/seismic/files/events_2026.csv", "raw/lightning/files/flashes_2026-12.csv",
           "raw/firms/files/hotspots.csv",
           "raw/police_accidents/files/pn2025.zip", "raw/nap/files/20261220/events_20261220T141103.gz",
           "raw/nap/files/20261220/events_tisa_20261220T141243.gz", "raw/nap/files/20261220/roadworks_20261220T141125.gz",
           "raw/sos112/files/interventions_2026.json.gz", "raw/sos112/files/live_events.parquet",
           "raw/meteoalarm/files/20261221/warnings_20261221T140000.json.gz",
           "raw/celje_cuts/files/20261224/celje_20261224T101500.json.gz",
           "raw/power_cuts/files/20261222/maribor_20261222T191500.json.gz"]
OTHERS = ["raw/firms/files/live.csv", "raw/firms/files/viirs-snpp_2025_Slovenia.csv", "raw/arso_potresi/files/coverage.json", "raw/arso_potresi/files/feed/20261220/public_20261220T130032.json.gz",
          "raw/nap/files/20261220/fcd_20261220T141103.gz", "raw/sos112/live_202612.parquet", "raw/nap/weather_20261220.parquet"]


def test_the_connectors_and_the_readers_name_the_same_files():
    for path in SAMPLES:
        assert common.EVENT_FILES.match(path) and event_files.kind_of(path), path
    for path in OTHERS:
        assert not common.EVENT_FILES.match(path) and event_files.kind_of(path) is None, path
    kind = event_files.kind_of("raw/entsoe/outage_line_2026.parquet")          # a tidy table: the loader's notice brings it
    assert kind.name == "outages" and event_files.is_table(kind) and not common.EVENT_FILES.match("raw/entsoe/outage_line_2026.parquet")
    assert event_files.kind_of("raw/entsoe/outage_line_recent.parquet") is kind
    assert event_files.kind_of("raw/entsoe/load_2026.parquet") is None
    assert event_files.NAMES == ["accidents", "celje_cuts", "earthquakes", "hotspots", "interventions", "lightning", "outages", "power_cuts", "road", "warnings"]


def test_a_saved_file_of_events_leaves_a_notice_and_other_raw_files_do_not(data):
    common.save_raw(EMSC_CSV, "seismic", "events_2026.csv")
    common.save_raw("[]", "arso_potresi", "coverage.json")
    (n,) = [json.loads(f.read_text(encoding="utf-8")) for f in (data / "outbox").glob("*.json")]
    assert n["path"] == "raw/seismic/files/events_2026.csv" and n["source"] == "seismic" and n["kind"] == "events" and len(n["sha256"]) == 64


def test_earthquakes_of_both_providers(data):
    p = earthquakes.parse_arso(put(data, "raw/arso_potresi/files/events.csv", ARSO_CSV))
    assert p.gone == ["876400"] and list(p.rows["ext_id"]) == ["876523", "876503"]
    assert list(p.rows["severity"]) == [0, 2] and p.rows["t_start"][1] == pd.Timestamp("2026-12-19 04:59:08", tz="UTC")
    assert event_store.clean(p.rows["attrs"][1]) == {"magnitude_type": "ML", "depth_km": 7, "n_stations": 7, "place": "6 km J od Novega mesta",
                                                     "felt": 1, "felt_reports": 28, "intensity": "IV", "ems": 4.0}
    e = earthquakes.parse_emsc(put(data, "raw/seismic/files/events_2026.csv", EMSC_CSV))
    assert list(e.rows["ext_id"]) == ["20261219_0000100", "20261219_0000263", "20261219_0000300"] and (e.rows["type"] == "earthquake").all()
    assert e.rows["attrs"][1] == {"depth_km": 6.0, "magnitude_type": "ml", "author": "OGS", "place": "NORTHERN ITALY"}


def test_a_flash_is_known_by_its_time_and_place(data):
    p = lightning.parse(put(data, "raw/lightning/files/flashes_2026-12.csv", FLASHES))
    assert list(p.rows["ext_id"]) == ["2026-12-11T12:47:27.777999Z|45.9567|16.4133", "2026-12-11T12:49:53.342000Z|45.9351|16.4619"]
    assert list(p.rows["magnitude"]) == [22.0, 18.0] and (p.rows["geom_quality"] == "approximate").all()
    assert event_store.clean(p.rows["attrs"][0]) == {"duration_ms": 167, "footprint_px": 10, "pixel_events": 49}


def test_an_accident_is_one_event_and_nothing_about_the_people_is_kept(data):
    rows = [(1, "Z LAŽJO TELESNO POŠKODBO", "01.01.2025", 4, 60644, 437494, 1), (1, "Z LAŽJO TELESNO POŠKODBO", "01.01.2025", 4, 60644, 437494, 2),
            (2, "S SMRTNIM IZIDOM", "15.07.2025", 23, 0, 0, 1), (3, "Z MATERIALNO ŠKODO", "31.12.2025", "", 101000, 462000, 1),
            (4, "S HUDO TELESNO POŠKODBO", "xx", 4, 101000, 462000, 1)]
    p = accidents.parse(put(data, "raw/police_accidents/files/pn2025.zip", police_zip(2025, rows)))
    r = p.rows
    assert p.rows_read == 5 and list(r["ext_id"]) == ["2025-1", "2025-2", "2025-3"] and list(r["severity"]) == [2, 4, 1]
    assert (r["srid"] == 3794).all() and list(r["geom_quality"]) == ["exact", "unknown", "exact"]
    assert (r["x"][0], r["y"][0]) == (437494, 60644) and pd.isna(r["x"][1])
    # the police give local hours: 04:00 on 1 January is 03:00 UTC, 23:00 on 15 July is 21:00 UTC
    assert list(r["t_start"]) == [pd.Timestamp(t, tz="UTC") for t in ("2025-01-01 03:00", "2025-07-15 21:00", "2025-12-30 23:00")]
    assert r["attrs"][0] == {"local_day": "2025-01-01", "time_precision": "hour", "admin_unit": "POSTOJNA", "class": "Z LAŽJO TELESNO POŠKODBO"}
    assert r["attrs"][2]["time_precision"] == "day" and r["attrs"][2]["local_day"] == "2025-12-31"
    kept = json.dumps(r.to_dict("records"), default=str, ensure_ascii=False)
    assert not any(word in kept for word in ("MOŠKI", "SLOVENIJA", "POVZROČITELJ", "BREZ POŠKODBE", ",40", "52"))
    old = accidents.parse(put(data, "raw/police_accidents/files/pn2014.zip", police_zip(2014, rows[:1])))
    assert (old.rows["srid"] == 3912).all() and list(old.rows["ext_id"]) == ["2014-1"]


def test_road_events_from_a_stored_poll(data):
    body = nap_poll(situation("DARS;1;a", "GeneralObstruction", "2026-12-20T13:46:49.001Z", "2026-12-20T19:00:00.001Z", severity="high"),
                    situation("DARS;2;b", "MaintenanceWorks", "2026-12-20T11:12:59.001Z"),
                    situation("DARS;3;c", "Accident", "2026-12-20T13:00:00Z", extra="<accidentType>collisionWithAnimal</accidentType>"),
                    situation("DARS;4;d", "RoadOrCarriagewayOrLaneManagement", "2026-12-20T13:00:00Z",
                              extra="<roadOrCarriagewayOrLaneManagementType>roadClosed</roadOrCarriagewayOrLaneManagementType>"),
                    situation(None, "SomethingNew", "2026-12-20T13:00:00Z"))
    path = put(data, "raw/nap/files/20261220/events_20261220T141103.gz", body)
    assert road.poll_time(path) == ("events", dt.datetime(2026, 12, 20, 14, 11, 3, tzinfo=UTC))
    p = road.parse(path)
    r = p.rows
    assert not p.touch and list(r["type"]) == ["obstacle", "roadworks", "reported_accident", "closure", "road_event_other"]
    assert list(r["ext_id"][:4]) == ["DARS;1;a", "DARS;2;b", "DARS;3;c", "DARS;4;d"] and r["ext_id"][4].startswith("h:")
    assert r["severity"][0] == 3 and pd.isna(r["severity"][1]) and (r["x"][0], r["y"][0]) == (13.978115, 45.805355)
    a = event_store.clean(r["attrs"][0])
    assert a == {"feed": "events", "record_type": "GeneralObstruction", "road": "H4, Nova Gorica - Razdrto", "direction": "negative",
                 "text_sl": "H4, oviran promet, vozilo v SOS niši.", "text_en": "H4, traffic obstructed.",
                 "planned_end": "2026-12-20T19:00:00.001000+00:00", "open": True}
    assert r["attrs"][2]["detail"] == "collision with animal" and r["attrs"][4]["id_made_here"] is True
    assert pd.isna(r["t_end"][1]) and r["t_end"][0] == pd.Timestamp("2026-12-20 19:00:00.001", tz="UTC")
    again = road.parse(path)                                         # the made id is the same at every reading
    assert again.rows["ext_id"][4] == r["ext_id"][4]
    tisa = road.parse(put(data, "raw/nap/files/20261220/events_tisa_20261220T141243.gz", body))
    assert tisa.touch and tisa.rows["attrs"][0]["feed"] == "events_tisa"


def test_interventions_of_the_report(data):
    rows = [spin_row("2026-01-01T00:02:14", 40000, 40300, 40305, 11027270, "Radovljica", cost=270.82),
            spin_row("2026-01-01T00:02:14", 40000, 40300, 40305, 11027270, "Radovljica", cost=100.0, people=5),
            spin_row("2026-07-04T15:00:00", 20000, 20600, 20601, 11026963, "Kranj", text=SECRET),
            spin_row("2026-07-04T15:00:00", None, None, None, 11026963, "Kranj")]
    p = interventions.parse_archive(put(data, "raw/sos112/files/interventions_2026.json.gz", spin_year(rows)))
    r = p.rows
    assert p.rows_read == 4 and list(r["type"]) == ["intervention_fire", "intervention_medical", "intervention_other"]
    assert r["ext_id"][0] == "2026-01-01T00:02:14|40305|11027270" and r["magnitude"][0] == 370.82 and pd.isna(r["magnitude"][1])
    assert list(r["severity"]) == [1, 0, 0] and (r["geom_quality"] == "unknown").all() and "x" not in r
    assert r["t_start"][0] == pd.Timestamp("2025-12-31 23:02:14", tz="UTC") and r["t_start"][1] == pd.Timestamp("2026-07-04 13:00", tz="UTC")
    assert event_store.clean(r["attrs"][0]) == {"subtype": "wildfire", "spin_event": 40305, "municipality": "Radovljica", "municipality_mid": 11027270,
                                                "centre": "KRANJ", "units": 2, "people": 7, "cost_eur": 370.82}
    assert SECRET not in json.dumps(r.to_dict("records"), default=str, ensure_ascii=False)
    old = interventions.parse_archive(put(data, "raw/sos112/files/interventions_2006.json.gz",
                                          spin_year([spin_row("2006-12-01T10:00:00", 40000, 40100, 40101, 1, "Bled", cost=45000.0)])))
    assert old.rows["magnitude"][0] == round(45000 / 239.64, 2)      # tolars


def test_the_live_list_gives_no_text_and_no_place_for_the_ill(data):
    path = live_parquet(data / "raw/sos112/files/live_events.parquet", [
        ("2026-12-20T11:31:15Z", "Požar, eksplozija", "Požari v stanovanjskih stavbah", "Ljubljana", 46.09, 14.52),
        ("2026-12-20T12:00:00Z", "Tehnična in druga pomoč", "Pomoč obolelim osebam", "Kranj", 46.24, 14.36),
        ("2026-12-20T12:30:00Z", "Nekaj novega", None, "Vrhnika", None, None)])
    r = interventions.parse_live(path).rows
    assert list(r["type"]) == ["intervention_fire", "intervention_medical", "intervention_other"]
    assert list(r["geom_quality"]) == ["approximate", "unknown", "unknown"] and pd.isna(r["x"][1]) and pd.isna(r["y"][1])
    assert (r["x"][0], r["y"][0]) == (14.52, 46.09) and all(i.startswith("live:") for i in r["ext_id"]) and r["ext_id"].is_unique
    assert SECRET not in json.dumps(r.to_dict("records"), default=str, ensure_ascii=False)
    assert event_store.clean(r["attrs"][0]) == {"live": True, "municipality": "Ljubljana", "subtype_name": "Požari v stanovanjskih stavbah",
                                                "reported": "2026-12-20T11:33:15+00:00"}


def test_an_outage_is_an_unbroken_run_of_hours_also_across_the_year(data):
    a = outage_table(data / "raw/entsoe/outage_generation_2025.parquet",
                     [(GEN, "2025-12-31T22:00Z", 100.0), (GEN, "2025-12-31T23:00Z", 248.0), (GEN, "2025-06-01T00:00Z", 0.0), (GEN, "2025-06-01T01:00Z", 5.0)])
    b = outage_table(data / "raw/entsoe/outage_generation_2026.parquet", [(GEN, "2026-01-01T00:00Z", 248.0), (GEN, "2026-01-01T01:00Z", 0.0)])
    c = outage_table(data / "raw/entsoe/outage_line_2026.parquet", [(LINE, "2026-04-17T03:00Z", 1.0), (LINE, "2026-04-17T04:00Z", 1.0)])
    p = outages.parse([a, b, c])
    r = p.rows.sort_values("t_start", ignore_index=True)
    assert p.whole and p.rows_read == 8 and list(r["type"]) == ["grid_outage_forced", "grid_outage_forced", "grid_outage_planned"]
    assert list(r["ext_id"]) == [f"{GEN}|2025-06-01T01:00Z", f"{GEN}|2025-12-31T22:00Z", f"{LINE}|2026-04-17T03:00Z"]
    assert r["t_end"][1] == pd.Timestamp("2026-01-01 01:00", tz="UTC") and list(r["magnitude"][:2]) == [5.0, 248.0] and pd.isna(r["magnitude"][2])
    assert list(r["severity"][:2]) == [0, 3] and pd.isna(r["severity"][2])
    assert r["attrs"][2] == {"asset": "line", "eic": "10T-AT-SI-00001T", "series": LINE, "time_precision": "hour", "name": "Kainachtal-Maribor 473"}
    assert outages.parse([]).rows.empty


# ------------------------------------------------------------------ with a database
@pytest.fixture
def store(db_schema, data, monkeypatch):
    """The pool of the process talks to the throw-away schema; the data directory is empty."""
    from soca_fm import config
    from soca_fm.store import db as store_db

    sep = "&" if "?" in db_schema.url else "?"
    monkeypatch.setenv("SOCA_FM_DATABASE_URL", f"{db_schema.url}{sep}options=-csearch_path%3D{db_schema.name},public")
    config.reload()
    store_db.close()
    from soca_fm.registry import entities, quantities, sources

    with db_schema.connect() as conn:                             # what a first run of the registry leaves behind
        quantities.sync(conn)
        entities.sync_types(conn)
        sources.sync(conn)
    try:
        yield db_schema
    finally:
        store_db.close()
        monkeypatch.undo()
        config.reload()


def q(store, query, params=None):
    with store.connect() as conn:
        return conn.execute(query, params).fetchall()


EVENTS = """SELECT e.ext_id, e.type, e.t_start, e.t_end, ST_X(e.geom), ST_Y(e.geom), e.geom_quality, e.severity, e.magnitude,
                   e.access_class, e.attrs, e.first_seen, e.last_seen
              FROM event e JOIN source s USING (source_id) WHERE s.name = %s ORDER BY e.ext_id"""


def events(store, source):
    return q(store, EVENTS, [source])


def frame(*rows):
    return pd.DataFrame([{"type": "earthquake", "t_start": pd.Timestamp("2026-01-01", tz="UTC"), **r} for r in rows])


def test_the_types_are_written_once(store):
    with store.connect() as conn:
        assert event_store.sync_types(conn) == len(event_store.type_codes()) and event_store.sync_types(conn) == 0
    assert q(store, "SELECT parent, severity_scale LIKE 'magnitude:%%' FROM event_type WHERE code = 'earthquake'") == [(None, True)]
    assert q(store, "SELECT parent FROM event_type WHERE code = 'warning_wind'") == [("official_warning",)]


def test_reading_again_changes_nothing_and_an_older_file_never_wins(store):
    t1, t2 = dt.datetime(2026, 12, 20, 10, tzinfo=UTC), dt.datetime(2026, 12, 20, 11, tzinfo=UTC)
    first = frame({"ext_id": "a", "x": 15.0, "y": 46.0, "magnitude": 2.0, "severity": 1, "attrs": {"place": "A"}},
                  {"ext_id": "b", "attrs": {"place": "B", "nothing": None}})
    with store.connect() as conn:
        w = event_store.upsert(conn, "seismic", event_store.Parsed(first), t1)
        assert (w.new, w.changed, w.seen) == (2, 0, 0)
        w = event_store.upsert(conn, "seismic", event_store.Parsed(first), t1)          # the same file again
        assert (w.new, w.changed, w.seen, w.rows) == (0, 0, 0, 0)
    before = events(store, "seismic")
    assert before[0][4:7] == (15.0, 46.0, "exact") and before[1][4:7] == (None, None, "unknown") and before[1][10] == {"place": "B"}
    assert before[0][9] == "public" and before[0][11] == before[0][12] == t1
    with store.connect() as conn:
        conn.execute("""UPDATE event SET attrs = attrs || '{"same_as": {"ext_id": "x"}}' WHERE ext_id = 'a'""")
        w = event_store.upsert(conn, "seismic", event_store.Parsed(first), t2)          # a later file that says the same
        assert (w.new, w.changed, w.seen) == (0, 0, 2)
        revised = frame({"ext_id": "a", "x": 15.1, "y": 46.0, "magnitude": 2.4, "severity": 1, "attrs": {"place": "A"}})
        w = event_store.upsert(conn, "seismic", event_store.Parsed(revised), t1)        # an older file: nothing
        assert w.rows == 0 and w.seen == 0
        w = event_store.upsert(conn, "seismic", event_store.Parsed(revised), t2 + dt.timedelta(hours=1))
        assert (w.new, w.changed, w.seen) == (0, 1, 0)
        early = event_store.upsert(conn, "seismic", event_store.Parsed(frame({"ext_id": "b"})), t1 - dt.timedelta(days=1))
        assert early.rows == 0
    a, b = events(store, "seismic")
    assert a[4] == 15.1 and a[8] == 2.4 and a[10] == {"place": "A", "same_as": {"ext_id": "x"}}      # what another step wrote stays
    assert a[11] == t1 and a[12] == t2 + dt.timedelta(hours=1) and b[11] == t1 - dt.timedelta(days=1) and b[12] == t2
    with store.connect() as conn:
        w = event_store.upsert(conn, "seismic", event_store.Parsed(frame({"ext_id": "c"}), gone=["a", "zzz"]), t2)
        assert (w.new, w.deleted) == (1, 1)
        with pytest.raises(ValueError, match="not in event_types.csv"):
            event_store.upsert(conn, "seismic", event_store.Parsed(frame({"ext_id": "d", "type": "flying_saucer"})), t2)


def test_an_event_belongs_to_its_municipality_and_an_accident_to_its_road(store):
    """D-073: a square municipality around (14.5, 46.05), one public road and one forest road beside it."""
    from soca_fm.events import links

    with store.connect() as conn:
        conn.execute("INSERT INTO entity (type, name, geom) VALUES ('municipality', 'KVADRAT', "
                     "ST_Multi(ST_MakeEnvelope(14.4, 46.0, 14.6, 46.1, 4326)))")
        conn.execute("""INSERT INTO road_edge (edge_id, ext_id, part, src_node, dst_node, class, public_road, section, name, length_m, geom)
                        VALUES (1, 'L1', 0, 1, 2, 9, true, '123456', 'LOKALNA', 1000, ST_SetSRID(ST_MakeLine(ST_MakePoint(14.45, 46.05), ST_MakePoint(14.55, 46.05)), 4326)),
                               (2, 'P1', 0, 3, 4, 17, false, NULL, 'GOZDNA', 1000, ST_SetSRID(ST_MakeLine(ST_MakePoint(14.45, 46.0502), ST_MakePoint(14.55, 46.0502)), 4326))""")
        mid = conn.execute("SELECT entity_id FROM entity WHERE name = 'KVADRAT'").fetchone()[0]
        t = dt.datetime(2026, 12, 20, 10, tzinfo=UTC)
        near, far = 46.05 + 30 / 111_000, 46.05 + 80 / 111_000      # 30 m and 80 m north of the road
        accidents = frame({"ext_id": "near", "x": 14.5, "y": near}, {"ext_id": "far", "x": 14.5, "y": far},
                          {"ext_id": "abroad", "x": 13.0, "y": 45.0}, {"ext_id": "nowhere"})
        accidents["type"] = "traffic_accident"
        event_store.upsert(conn, "police_accidents", event_store.Parsed(accidents), t)
        event_store.upsert(conn, "seismic", event_store.Parsed(frame({"ext_id": "q", "x": 14.5, "y": near})), t)
        got = {r[0]: r[1:] for r in conn.execute(
            "SELECT ext_id, entity_id, attrs->'road_edge' FROM event e JOIN source s USING (source_id) WHERE s.name = 'police_accidents'")}
        road = got["near"][1]
        assert got["near"][0] == mid and 28 <= road.pop("m") <= 31 and road == {"ext_id": "L1", "section": "123456", "class": 9}
        assert got["far"] == (mid, None)                                # inside, but no public road within 50 m
        assert got["abroad"] == (None, None) and got["nowhere"] == (None, None)
        quake = conn.execute("SELECT entity_id, attrs ? 'road_edge' FROM event WHERE ext_id = 'q'").fetchone()
        assert quake == (mid, False)                                    # every source gets its municipality, only roads get a road
        # events written before: unlinked by hand, linked again by the backfill, in pieces of one event
        conn.execute("UPDATE event SET entity_id = NULL, attrs = attrs - 'road_edge'")
        assert links.backfill(conn, chunk=1) == {"municipality": 3, "road": 1, "outage": 0}
        assert links.backfill(conn, chunk=1) == {"municipality": 0, "road": 0, "outage": 0}
        assert links.check(conn)["police_accidents"] == {"events": 4, "with_place": 3, "placed_and_linked": 2, "with_road": 1}


def test_the_same_earthquake_of_two_providers_is_linked(store, data):
    assert event_files.load_file(put(data, "raw/seismic/files/events_2026.csv", EMSC_CSV), "seismic").rows_new == 3
    r = event_files.load_file(put(data, "raw/arso_potresi/files/events.csv", ARSO_CSV), "arso_potresi")
    assert (r.status, r.rows_read, r.rows_new) == ("loaded", 3, 2)
    arso = {e[0]: e for e in events(store, "arso_potresi")}
    emsc = {e[0]: e for e in events(store, "seismic")}
    assert set(arso) == {"876523", "876503"} and arso["876503"][9] == "restricted" and emsc["20261219_0000100"][9] == "public"
    assert arso["876503"][10]["same_as"] == {"source": "seismic", "ext_id": "20261219_0000100"}
    assert emsc["20261219_0000100"][10]["same_as"] == {"source": "arso_potresi", "ext_id": "876503"}
    assert emsc["20261219_0000100"][10]["primary"] is False
    assert "same_as" not in arso["876523"][10] and "same_as" not in emsc["20261219_0000300"][10]      # 82 s later: another quake
    snapshot = (events(store, "arso_potresi"), events(store, "seismic"))
    for rel, source in (("raw/arso_potresi/files/events.csv", "arso_potresi"), ("raw/seismic/files/events_2026.csv", "seismic")):
        assert event_files.load_file(rel, source).reason == "loaded before"
        assert event_files.load_file(rel, source, again=True).rows_loaded == 0
    assert (events(store, "arso_potresi"), events(store, "seismic")) == snapshot
    # ARSO takes one back: the next file has it withdrawn, and it is gone here too
    later = ARSO_CSV.replace("2026-12-20T13:00:32Z,\n876503", "2026-12-20T13:00:32Z,2026-12-21T13:00:00Z\n876503", 1)
    assert later != ARSO_CSV
    r = event_files.load_file(put(data, "raw/arso_potresi/files/events.csv", later), "arso_potresi")
    assert r.status == "loaded" and set(e[0] for e in events(store, "arso_potresi")) == {"876503"}
    assert q(store, "SELECT status, count(*) FROM ingest_file WHERE path = 'raw/arso_potresi/files/events.csv' GROUP BY 1 ORDER BY 1") == [("loaded", 1), ("superseded", 1)]


def polls(data, *specs):
    out = []
    for feed, stamp, ids in specs:
        body = nap_poll(*(situation(i, "GeneralObstruction", "2026-12-20T13:00:00Z") for i in ids))
        out.append(put(data, f"raw/nap/files/{stamp[:8]}/{feed}_{stamp}.gz", body))
    return out


def test_a_road_event_ends_when_the_polls_no_longer_list_it(store, data):
    T = lambda hhmm: dt.datetime(2026, 12, 20, int(hhmm[:2]), int(hhmm[2:]), tzinfo=UTC)
    p1, p2, tisa, p3, p4 = polls(data, ("events", "20261220T140000", ["a", "b"]), ("events", "20261220T141500", ["a", "b"]),
                                 ("events_tisa", "20261220T141600", ["a", "t"]), ("events", "20261220T143000", ["a"]),
                                 ("events", "20261220T144500", ["a", "b"]))
    state = lambda: {e[0]: (e[3], e[10]["open"], e[10]["feed"], e[11], e[12]) for e in events(store, "nap")}
    for p in (p1, p2, tisa):
        assert event_files.load_file(p, "nap").status == "loaded"
    assert state() == {"a": (None, True, "events", T("1400"), T("1416")), "b": (None, True, "events", T("1400"), T("1415")),
                       "t": (None, True, "events_tisa", T("1416"), T("1416"))}
    full = {e[0]: e[10] for e in events(store, "nap")}
    assert full["a"]["text_sl"] and full["a"]["road"] == "H4, Nova Gorica - Razdrto"       # the second feed took nothing away
    event_files.load_file(p3, "nap")
    s = state()
    assert s["b"] == (T("1415"), False, "events", T("1400"), T("1415")) and s["a"][:2] == (None, True) and s["a"][4] == T("1430")
    assert s["t"][1] is True                                                               # another feed: not this poll's to end
    before = events(store, "nap")
    for p in (p3, p1, tisa, p2):                                                           # any of them again, in any order
        assert event_files.load_file(p, "nap").reason == "loaded before"
        with store.connect() as conn:                                                      # and past the ledger
            assert event_files.write(conn, event_files.kind_of(event_files._data_dir().joinpath(p).relative_to(data).as_posix()), p)[1].rows == 0
    assert events(store, "nap") == before
    res = event_files.backfill("road", again=True)                                         # all of them, in their order
    assert (res["files"], res["loaded"], res["failed"]) == (5, 5, 0)
    assert state()["b"] == (None, True, "events", T("1400"), T("1445"))                    # p4 was on the disk: it is back
    with store.connect() as conn:
        conn.execute("DELETE FROM event")
        conn.execute("DELETE FROM ingest_file")
    for p in (p1, p2, tisa, p3):
        event_files.load_file(p, "nap")
    assert events(store, "nap")[1][3] == T("1415")
    event_files.load_file(p4, "nap")                                                       # it is back
    assert state()["b"] == (None, True, "events", T("1400"), T("1445"))
    assert q(store, "SELECT DISTINCT e.access_class FROM event e JOIN source s USING (source_id) WHERE s.name = 'nap'") == [("restricted",)]


FIRE, HELP = "Požari v naravi", "Pomoč obolelim osebam"


@pytest.mark.parametrize("before, after, left", [
    ((None, 46.09), (FIRE, 46.09), [FIRE]),                          # the name came: the row without one goes
    ((None, 46.09), (HELP, 46.09), [HELP]),                          # and with it the place, for the ill
    ((None, None), (FIRE, 46.09), [FIRE]),
    ((None, 46.09), (FIRE, 46.11), [None, FIRE]),                    # another place: perhaps another incident
    (("Požari v objektih", 46.09), (FIRE, 46.09), ["Požari v objektih", FIRE]),  # two names: both stay
])
def test_a_live_incident_that_gets_its_name_is_one_event(store, data, before, after, left):
    def poll(minute, *rows):
        path = live_parquet(data / "raw/sos112/files/live_events.parquet",
                            [(start, "Požar, eksplozija", name, place, lat, lat and 14.52) for start, name, place, lat in rows])
        t = pd.Timestamp(f"2026-12-26T12:{minute}:00Z").timestamp()
        os.utime(path, (t, t))
        return event_files.load_file(path, "sos112")

    start, old = "2026-12-26T10:31:15Z", "2026-12-25T10:31:15Z"
    beside = [("2026-12-26T10:31:16Z", None, "Kranj", 46.09), (start, None, "Bled", 46.09)]   # another time, another municipality
    year = put(data, "raw/sos112/files/interventions_2026.json.gz", spin_year([spin_row("2026-12-26T11:31:15", 40000, 40300, 40305, 1, "Kranj")]))
    event_files.load_file(year, "sos112")
    poll("10", (start, before[0], "Kranj", before[1]), (old, None, "Kranj", 46.09), *beside)
    poll("20", (start, after[0], "Kranj", after[1]), (old, FIRE, "Kranj", 46.09), *beside)
    names = """SELECT attrs->>'subtype_name' FROM event WHERE attrs->>'live' = 'true' AND attrs->>'municipality' = %s AND t_start = %s
                ORDER BY first_seen, event_id"""
    assert [n for (n,) in q(store, names, ["Kranj", start])] == left
    assert [n for (n,) in q(store, names, ["Kranj", old])] == [None, FIRE]                    # before RENAMED_FROM: left alone
    assert [n for (n,) in q(store, names, ["Kranj", beside[0][0]])] == [None] == [n for (n,) in q(store, names, ["Bled", start])]
    assert q(store, "SELECT count(*) FROM event WHERE attrs->>'live' IS NULL") == [(1,)]      # the report's own row


@pytest.mark.parametrize("names", [(FIRE, HELP), (HELP, FIRE), (None, HELP), (HELP, FIRE, FIRE)])
def test_no_row_of_an_incident_with_ill_people_keeps_or_gets_a_place(store, data, names):
    new, old = "2026-12-26T10:31:15Z", "2026-12-25T10:31:15Z"
    for minute, name in enumerate(names):
        path = live_parquet(data / "raw/sos112/files/live_events.parquet", [
            (new, "Požar, eksplozija", name, "Kranj", 46.09, 14.52), (old, "Požar, eksplozija", name, "Kranj", 46.09, 14.52),
            (new, "Požar, eksplozija", FIRE, "Bled", 46.36, 14.11),                          # another municipality
            ("2026-12-26T10:31:16Z", "Požar, eksplozija", FIRE, "Kranj", 46.09, 14.52)])     # another time
        t = pd.Timestamp(f"2026-12-26T12:1{minute}:00Z").timestamp()
        os.utime(path, (t, t))
        event_files.load_file(path, "sos112")
    placed = """SELECT count(*) FILTER (WHERE geom IS NOT NULL OR geom_quality <> 'unknown'), count(*) FROM event
                 WHERE attrs->>'municipality' = %s AND t_start = %s"""
    assert q(store, placed, ["Kranj", new]) == [(0, 1 if None in names else 2)]
    assert q(store, placed, ["Kranj", old]) == [(0, 2)]                                      # both rows stay, without a place
    assert q(store, placed, ["Bled", new]) == [(1, 1)] == q(store, placed, ["Kranj", "2026-12-26T10:31:16Z"])


def test_the_report_takes_the_place_from_a_live_row_of_ill_people(store, data, capsys):
    from soca_fm.events import cli

    ill, corrected = "2026-12-26T10:31:15Z", "2026-12-26T10:33:00Z"

    def poll(minute):
        path = live_parquet(data / "raw/sos112/files/live_events.parquet", [
            (ill, "Tehnična in druga pomoč", "Odpiranje vrat", "Kranj", 46.09, 14.52),
            (corrected, "Tehnična in druga pomoč", "Odpiranje vrat", "Kranj", 46.09, 14.52),  # the same call, its start corrected
            (ill, "Požar, eksplozija", FIRE, "Bled", 46.36, 14.11),                           # another municipality
            ("2026-12-26T18:00:00Z", "Požar, eksplozija", FIRE, "Kranj", 46.09, 14.52)])      # another call
        frame = pd.read_parquet(path)
        frame["reported"] = pd.to_datetime(["2026-12-26T10:30Z"] * 3 + ["2026-12-26T17:59Z"], utc=True)
        frame.to_parquet(path, index=False)
        t = pd.Timestamp(f"2026-12-26T19:{minute}:00Z").timestamp()
        os.utime(path, (t, t))
        event_files.load_file(path, "sos112", again=True)

    def live():
        return q(store, """SELECT attrs->>'municipality', t_start, geom IS NOT NULL, geom_quality, attrs->>'subtype_name' FROM event
                            WHERE attrs->>'live' = 'true' ORDER BY t_start, 1""")

    def told(*args):
        assert cli.main(["ill", *args]) == 0
        return json.loads(capsys.readouterr().out)

    poll("10")
    assert [r[2] for r in live()] == [True] * 4 and told()["rows"] == 0
    year = put(data, "raw/sos112/files/interventions_2026.json.gz", spin_year([
        spin_row("2026-12-26T11:31:15", 20000, 20600, 20601, 1, "Kranj"), spin_row("2026-12-26T19:00:00", 40000, 40300, 40305, 1, "Kranj")]))
    event_files.load_file(year, "sos112")
    gone, kept = (False, "unknown", None), (True, "approximate", FIRE)
    after = live()
    assert [r[0] for r in after] == ["Bled", "Kranj", "Kranj", "Kranj"] and [r[2:] for r in after] == [kept, gone, gone, kept]
    poll("20")                                                                               # the list brings them again
    assert live() == after and told() == {"rows": 0, "with_place": 0, "with_name": 0, "applied": False}

    with store.connect() as conn:                                                            # as they were written before
        conn.execute("""UPDATE event SET geom = ST_SetSRID(ST_MakePoint(14.52, 46.09), 4326), geom_quality = 'approximate'
                         WHERE attrs->>'live' = 'true' AND attrs->>'municipality' = 'Kranj' AND t_start = %s""", [ill])
    before = q(store, "SELECT count(*) FROM event")
    assert told() == {"rows": 1, "with_place": 1, "with_name": 0, "applied": False} == told()   # nothing written
    done = told("--apply")
    assert done["changed"] == 1 and live() == after and told()["rows"] == 0 and q(store, "SELECT count(*) FROM event") == before
    kept_ids = json.loads((data / "repair/ill-places" / done["ids"]).read_text(encoding="utf-8"))
    assert list(kept_ids) == ["event_ids"] and len(kept_ids["event_ids"]) == 1               # the ids and no place


def test_a_nameless_incident_that_is_still_on_the_list_stays(data):
    path = live_parquet(data / "raw/sos112/files/live_events.parquet", [
        ("2026-12-26T10:31:15Z", "Požar, eksplozija", n, "Kranj", 46.09, 14.52) for n in (None, FIRE)])
    assert interventions.parse_live(path).renamed == []


def test_no_place_for_the_ill_and_no_text_anywhere(store, data):
    live = live_parquet(data / "raw/sos112/files/live_events.parquet", [
        ("2026-12-20T11:31:15Z", "Požar, eksplozija", "Požari v stanovanjskih stavbah", "Ljubljana", 46.09, 14.52),
        ("2026-12-20T12:00:00Z", "Tehnična in druga pomoč", "Pomoč obolelim osebam", "Kranj", 46.24, 14.36)])
    year = put(data, "raw/sos112/files/interventions_2026.json.gz", spin_year([
        spin_row("2026-07-04T15:00:00", 20000, 20600, 20601, 11026963, "Kranj", text=SECRET),
        spin_row("2026-01-01T00:02:14", 40000, 40300, 40305, 11027270, "Radovljica", cost=270.82)]))
    assert event_files.load_file(live, "sos112").rows_new == 2 and event_files.load_file(year, "sos112").rows_new == 2
    rows = q(store, "SELECT type, geom IS NULL, geom_quality, access_class, magnitude FROM event ORDER BY t_start")
    assert rows == [("intervention_fire", True, "unknown", "restricted", 270.82), ("intervention_medical", True, "unknown", "restricted", None),
                    ("intervention_fire", False, "approximate", "restricted", None), ("intervention_medical", True, "unknown", "restricted", None)]
    assert q(store, "SELECT count(*) FROM event WHERE type = 'intervention_medical' AND geom IS NOT NULL") == [(0,)]
    assert q(store, "SELECT count(*) FROM event e WHERE e::text LIKE %s OR e::text LIKE %s", ["%Janez%", "%stopnicah%"]) == [(0,)]
    assert event_files.load_file(year, "sos112", again=True).rows_loaded == 0


def test_outages_follow_the_tables_through_the_loader(store, data):
    from soca_fm.store import loader

    with store.connect() as conn:
        from soca_fm.registry import sources

        sid = sources.ensure(conn, "entsoe")
        conn.execute("INSERT INTO series (key, source_id, meta) VALUES (%s, %s, %s)", [GEN, sid, json.dumps({"unit_name": "TE Šoštanj 4"})])
    a = outage_table(data / "raw/entsoe/outage_generation_2025.parquet", [(GEN, "2025-12-31T22:00Z", 100.0), (GEN, "2025-12-31T23:00Z", 248.0)])
    r = loader.load_file(a, "entsoe")
    assert r.status == "loaded" and r.rows_loaded == 2                                    # the hourly values, as before
    (e,) = events(store, "entsoe")
    assert e[1] == "grid_outage_forced" and e[3] == pd.Timestamp("2026-01-01 00:00", tz="UTC") and e[7:9] == (3, 248.0)
    assert e[10] == {"asset": "generation", "eic": "28W-G-000000054N", "series": GEN, "time_precision": "hour", "name": "TE Šoštanj 4"}
    b = outage_table(data / "raw/entsoe/outage_generation_2026.parquet", [(GEN, "2026-01-01T00:00Z", 248.0), (GEN, "2026-03-01T00:00Z", 30.0)])
    os.utime(b, (a.stat().st_mtime + 60, a.stat().st_mtime + 60))
    loader.load_file(b, "entsoe")
    got = [(e[0], e[3], e[8]) for e in events(store, "entsoe")]
    assert got == [(f"{GEN}|2025-12-31T22:00Z", pd.Timestamp("2026-01-01 01:00", tz="UTC"), 248.0),
                   (f"{GEN}|2026-03-01T00:00Z", pd.Timestamp("2026-03-01 01:00", tz="UTC"), 30.0)]
    # a later download no longer shows the outage of March: it goes
    outage_table(b, [(GEN, "2026-01-01T00:00Z", 248.0)])
    os.utime(b, (a.stat().st_mtime + 120, a.stat().st_mtime + 120))
    loader.load_file(b, "entsoe")
    assert [e[0] for e in events(store, "entsoe")] == [f"{GEN}|2025-12-31T22:00Z"]
    assert event_files.backfill("outages")["loaded"] == 1 and len(events(store, "entsoe")) == 1


def test_an_outage_going_on_comes_through_the_loader_with_its_announced_end(store, data):
    from soca_fm.store import loader

    a = outage_table(data / "raw/entsoe/outage_line_2026.parquet", [(LINE, "2026-12-21T22:00Z", 1.0), (LINE, "2026-12-21T23:00Z", 1.0)])
    loader.load_file(a, "entsoe")
    b = data / "raw/entsoe/outage_line_recent.parquet"
    d = pd.DataFrame({"series_id": LINE, "timestamp": pd.to_datetime(["2026-12-22T00:00Z", "2026-12-22T01:00Z"]), "value": 1.0,
                      "until": pd.to_datetime([None, "2026-12-24T15:00Z"], utc=True)})
    d.to_parquet(b, index=False)
    os.utime(b, (a.stat().st_mtime + 60, a.stat().st_mtime + 60))
    r = loader.load_file(b, "entsoe")
    assert r.status == "loaded" and r.rows_loaded == 2                                    # the extra column is no hindrance
    (e,) = events(store, "entsoe")
    assert (e[0], e[3]) == (f"{LINE}|2026-12-21T22:00Z", pd.Timestamp("2026-12-24 15:00", tz="UTC"))


def test_notices_bring_the_files_and_the_backfill_finds_the_rest(store, data):
    from soca_fm.store import loader

    common.save_raw(EMSC_CSV, "seismic", "events_2026.csv")                                # a notice, as the connector leaves it
    common.save_raw("[]", "arso_potresi", "coverage.json")
    assert loader.drain()[0] == 1 and len(events(store, "seismic")) == 3
    assert not list((data / "outbox").glob("*.json"))
    assert q(store, "SELECT path, status, rows_read, rows_loaded FROM ingest_file") == [("raw/seismic/files/events_2026.csv", "loaded", 3, 3)]
    # files that came without a notice
    put(data, "raw/lightning/files/flashes_2026-12.csv", FLASHES)
    put(data, "raw/lightning/files/flashes_2026-11.csv", "slot,time,lat,lon,duration_ms,footprint_px,groups,events\n")
    put(data, "raw/lightning/files/readme.txt", "x")
    put(data, "raw/seismic/files/events_2025.csv", "not,a,catalogue\n1,2,3\n")
    res = event_files.backfill("lightning")
    assert (res["files"], res["loaded"], res["failed"], res["new"]) == (2, 2, 0, 2)
    assert event_files.backfill("lightning")["files"] == 0                                 # the ledger knows them now
    bad = event_files.backfill("earthquakes")
    assert (bad["files"], bad["failed"]) == (1, 1)
    assert q(store, "SELECT status FROM ingest_file WHERE path = 'raw/seismic/files/events_2025.csv'") == [("failed",)]
    assert event_files.started() == ["earthquakes", "lightning"]
    flash = events(store, "lightning")[0]
    assert flash[1] == "lightning" and flash[6] == "approximate" and flash[9] == "public"
    with pytest.raises(SystemExit):
        event_files.backfill("ufos")


# ------------------------------------------------------------------ the endpoint
V1 = "/api/v1"


@pytest.fixture
def client(store, data):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from soca_fm.api.app import create_app

    event_files.load_file(put(data, "raw/seismic/files/events_2026.csv", EMSC_CSV), "seismic")
    event_files.load_file(put(data, "raw/arso_potresi/files/events.csv", ARSO_CSV), "arso_potresi")
    event_files.load_file(put(data, "raw/police_accidents/files/pn2025.zip",
                              police_zip(2025, [(1, "S SMRTNIM IZIDOM", "01.01.2025", 4, 60644, 437494, 1)])), "police_accidents")
    event_files.load_file(polls(data, ("events", "20261220T140000", ["a"]))[0], "nap")
    event_files.load_file(put(data, "raw/sos112/files/interventions_2026.json.gz",
                              spin_year([spin_row("2026-07-04T15:00:00", 40000, 40300, 40305, 11026963, "Kranj")])), "sos112")
    return TestClient(create_app(listen=False))


def ok(response, model=None):
    assert response.status_code == 200, response.text
    body = response.json()
    if model is not None:
        model.model_validate(body)
    return body


def test_anybody_sees_the_public_events_only(client):
    from soca_fm.api import models

    body = ok(client.get(f"{V1}/events"), models.EventPage)
    assert [(e["source"], e["type"]) for e in body["items"]] == [("seismic", "earthquake")] * 3 + [("police_accidents", "traffic_accident")]
    assert [c["source"] for c in body["attribution"]] == ["police_accidents", "seismic"] and body["next"] is None
    newest = body["items"][0]
    assert newest["ext_id"] == "20261219_0000263" and newest["lon"] == 13.0803 and newest["severity"] == 0 and newest["magnitude"] == 1.0
    assert ok(client.get(f"{V1}/events", params={"source": "sos112"}))["items"] == []
    assert ok(client.get(f"{V1}/events", params={"type": "road_event"}))["items"] == []


def test_filters_pages_and_geojson(client, store, monkeypatch):
    from soca_fm.api import deps, models
    from soca_fm.api.access import Access

    monkeypatch.setattr(deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: Access.system())
    h = {"Authorization": "Bearer good"}
    every = ok(client.get(f"{V1}/events", headers=h), models.EventPage)["items"]
    assert len(every) == 8 and {e["source"] for e in every} == {"seismic", "arso_potresi", "police_accidents", "nap", "sos112"}
    assert [e["t_start"] for e in every] == sorted((e["t_start"] for e in every), reverse=True)
    get = lambda **p: ok(client.get(f"{V1}/events", params=p, headers=h), models.EventPage)["items"]
    assert {e["type"] for e in get(type="road_event")} == {"obstacle"} and len(get(type=["intervention", "traffic_accident"])) == 2
    assert [e["ext_id"] for e in get(type="earthquake", start="2026-12-19T05:00:00Z", end="2026-12-20T00:00:00Z")] == ["20261219_0000263", "20261219_0000300"]
    assert [e["ext_id"] for e in get(min_severity=2)] == ["20261219_0000100", "876503", "2025-1"]
    assert [e["ext_id"] for e in get(bbox="15,45.5,15.5,46")] == ["20261219_0000300", "20261219_0000100", "876503"]
    assert [e["ext_id"] for e in get(open="true")] == ["a"] and get(open="false") == [] and len(get(source="sos112")) == 1
    assert client.get(f"{V1}/events", params={"type": "ufo"}, headers=h).status_code == 404
    assert client.get(f"{V1}/events", params={"limit": 2000}, headers=h).status_code == 422
    assert client.get(f"{V1}/events", params={"cursor": "###"}, headers=h).status_code == 400
    seen, cursor = [], None
    while True:
        page = ok(client.get(f"{V1}/events", params={"limit": 3, **({"cursor": cursor} if cursor else {})}, headers=h), models.EventPage)
        seen += [e["event_id"] for e in page["items"]]
        cursor = page["next"]
        if cursor is None:
            break
    assert seen == [e["event_id"] for e in every]
    geo = client.get(f"{V1}/events", params={"format": "geojson", "type": "earthquake"}, headers=h)
    assert geo.headers["content-type"].startswith("application/geo+json")
    fc = ok(geo, models.FeatureCollection)
    assert len(fc["features"]) == 5 and fc["features"][0]["geometry"]["type"] == "Point" and "event_id" not in fc["features"][0]["properties"]
    nowhere = ok(client.get(f"{V1}/events", params={"format": "geojson", "source": "sos112"}, headers=h), models.FeatureCollection)
    assert nowhere["features"][0]["geometry"] is None
    one = ok(client.get(f"{V1}/events/{every[0]['event_id']}", headers=h), models.EventDetail)
    assert one["geometry"]["type"] == "Point" and one["attribution"]
    restricted = next(e["event_id"] for e in every if e["source"] == "sos112")
    assert client.get(f"{V1}/events/{restricted}").status_code == 404                      # not for anybody
    assert client.get(f"{V1}/events/999999", headers=h).status_code == 404


def test_an_intervention_of_both_lists_is_one_when_asked_so(client, store, data, monkeypatch):
    """The live list and the report have the same incidents under other ids: one start and one municipality are one."""
    from soca_fm.api import deps, models
    from soca_fm.api.access import Access

    monkeypatch.setattr(deps, "resolve", lambda conn, session_cookie=None, bearer=None, ip=None: Access.system())
    path = live_parquet(data / "raw/sos112/files/live_events.parquet", [
        ("2026-12-10T10:00:00Z", "Požar, eksplozija", "Požari v naravi", "Kranj", 46.24, 14.35),
        ("2026-12-10T11:00:00Z", "Požar, eksplozija", "Tehnična pomoč", "Kranj", 46.24, 14.35),        # the report: help to an ill person
        ("2026-12-10T12:00:00Z", "Požar, eksplozija", "Požari v naravi", "Kranj", 46.24, 14.35),       # a minute beside the report's
        ("2026-12-10T13:00:00Z", "Požar, eksplozija", "Požari v naravi", "Kranj", 46.24, 14.35),       # not in the report
        ("2026-12-10T14:00:00Z", "Požar, eksplozija", "Požari v naravi", "Kranj", 46.24, 14.35),       # listed again with another start
        ("2026-12-10T14:05:00Z", "Požar, eksplozija", "Požari v naravi", "Kranj", 46.24, 14.35),
        ("2026-12-10T15:00:00Z", "Požar, eksplozija", "Požari v naravi", "Kranj", 46.24, 14.35),       # the same, and the first start is reported
        ("2026-12-10T15:05:00Z", "Požar, eksplozija", "Požari v naravi", "Kranj", 46.24, 14.35),
    ])
    event_files.load_file(path, "sos112")
    local = lambda utc: f"2026-12-10T{int(utc[:2]) + 1:02}{utc[2:]}"  # the report gives the local time
    town = [11026963, "Kranj"]
    event_files.load_file(put(data, "raw/sos112/files/interventions_2026.json.gz", spin_year([
        spin_row(local("10:00:00"), 40000, 40300, 40305, *town), spin_row(local("11:00:00"), 20000, 20600, 20601, *town),
        spin_row(local("12:01:00"), 40000, 40300, 40305, *town), spin_row(local("15:00:00"), 40000, 40300, 40305, *town),
    ]), mtime=pd.Timestamp("2027-01-05", tz="UTC")), "sos112")
    h = {"Authorization": "Bearer good"}
    with store.connect() as conn:
        town_id = conn.execute("INSERT INTO entity (type, name) VALUES ('municipality', 'Kranj') RETURNING entity_id").fetchone()[0]
        conn.execute("UPDATE event SET entity_id = %s WHERE starts_with(type, 'intervention')", [town_id])
        conn.execute("""UPDATE event SET attrs = attrs || jsonb_build_object('reported', left(attrs->>'reported', 13)),
                               last_seen = t_start + interval '1 hour' WHERE attrs->>'live' = 'true'""")

    def got(**p):
        page = ok(client.get(f"{V1}/events", params={"type": "intervention", "start": "2026-12-01T00:00:00Z", **p}, headers=h), models.EventPage)
        return [(e["t_start"][11:16], e["type"].removeprefix("intervention_"), bool(e["attrs"].get("live"))) for e in page["items"]]

    assert len(got()) == 12
    once = got(once="true")
    assert [(at, live) for at, _, live in once] == [
        ("15:00", False), ("14:05", True), ("13:00", True), ("12:01", False), ("12:00", True), ("11:00", False), ("10:00", False)]
    assert dict((at, kind) for at, kind, _ in once)["11:00"] == "medical"
    # who asks for the other kinds only is not told of it under the kind of the live list either
    others = [t["code"] for t in client.get(f"{V1}/events/types").json()["items"] if t["parent"] == "intervention" and t["code"] != "intervention_medical"]
    assert "11:00" not in [at for at, _, _ in got(once="true", type=others)]

    # the counts for the maps: once as the list, and for nobody a point of the incident that is help to an ill person
    from soca_fm.store.queries import events as queries

    span = {"start": pd.Timestamp("2026-12-10", tz="UTC"), "end": pd.Timestamp("2026-12-11", tz="UTC")}
    kinds = ["intervention", *others, "intervention_medical"]
    with store.connect() as conn:
        for asked, all_of_them, placed in ((False, 12, 7), (True, 7, 3)):
            counted = queries.summary(conn, Access.system(), once=asked, **span)
            assert (sum(r["n"] for r in counted["by_hour"]), sum(r["n"] for r in counted["cells"])) == (all_of_them, placed)
            dense = queries.density(conn, Access.system(), types=kinds, once=asked, **span)
            assert (dense["n"], dense["n"] - dense["unplaced"], sum(c["n"] for c in dense["cells"])) == (all_of_them, placed, placed)
    for path, more in (("summary", {"days": 31}), ("density", {"type": "intervention", "period": "all"})):
        assert client.get(f"{V1}/events/{path}", params={"once": "true", **more}, headers=h).status_code == 200


def test_the_types_with_their_scales(client):
    from soca_fm.api import models

    body = ok(client.get(f"{V1}/events/types", params={"lang": "sl"}), models.EventTypeList)
    by = {t["code"]: t for t in body["items"]}
    assert set(by) == event_store.type_codes() and by["congestion"]["parent"] == "road_event" and by["earthquake"]["name"] == "Potres"
    assert by["traffic_accident"]["severity_scale"].startswith("police classification")
    codes = [t["code"] for t in body["items"]]
    assert codes.index("road_event") < codes.index("congestion")
