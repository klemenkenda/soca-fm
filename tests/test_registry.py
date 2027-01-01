"""The registry (plan 05): normalising metadata, which codes are one station, and the tables.

``tests/fixtures/registry/raw`` holds some 200 records of ``series.jsonl`` as they were on sentinel
on 2026-12-20, a few per source family (public providers only). The tests with ``db`` need a
database (see conftest); the others need nothing.
"""

from __future__ import annotations

import csv
import dataclasses
import json
import re
import shutil
from pathlib import Path

import pandas as pd
import pytest

from soca_fm import registry, semantics
from soca_fm.registry import entities, normalise, quantities, sections, series, sources
from soca_fm.registry.normalise import Place

RAW = Path(__file__).parent / "fixtures" / "registry" / "raw"


@pytest.fixture(scope="module")
def normals():
    return registry.read(RAW, registry.folders(RAW))


@pytest.fixture(scope="module")
def by_key(normals):
    return {n.key: n for recs in normals.values() for n in recs}


@pytest.fixture(scope="module")
def groups(normals):
    places = entities.administrative() + [n.place for recs in normals.values() for n in recs if n.place]
    return entities.clusters(places, entities.overrides())


def cluster_of(groups, scheme, code):
    return next(c for c in groups if (scheme, code) in {p.xref for p in c.members})


# ------------------------------------------------------------------ normalise: small things
def test_units_get_one_spelling_and_unknown_ones_are_kept():
    assert normalise.unit("µg/m3") == ("ug/m3", True)
    assert normalise.unit("°C") == normalise.unit("degrees_C") == normalise.unit("C") == ("Cel", True)
    assert normalise.unit("°") == normalise.unit("deg") == normalise.unit("deg (from)") == ("deg", True)
    assert normalise.unit("count") == ("{count}", True)
    assert normalise.unit("1") == ("1", True)
    assert normalise.unit("") == normalise.unit(None) == (None, True)
    assert normalise.unit("furlongs") == ("furlongs", False)


def test_names_fold_case_diacritics_and_endings():
    assert normalise.norm_name("LJ Bežigrad") == "lj bezigrad"
    assert normalise.norm_name("CERKLJE - LETALIŠČE") == normalise.norm_name("Cerklje - letališče")
    assert normalise.norm_name("Sava - reka") == "sava"
    assert normalise.norm_name("Koper Kapitanija") != normalise.norm_name("Koper")


def test_positions_are_numbers_inside_slovenia_or_refused():
    assert normalise.position("arso_live", {"lat": "46.0655449", "lon": "14.5127203"})[:3] == (
        46.0655449,
        14.5127203,
        "exact",
    )
    assert normalise.position("arso_hydro", {"lat": float("nan"), "lon": float("nan")}) == (None, None, "unknown", None)
    lat, lon, quality, problem = normalise.position("goriva", {"lat": 1e-15, "lon": -1e-15})
    assert (lat, lon, quality) == (None, None, "unknown") and "outside Slovenia" in problem
    assert normalise.position("gie", {"lat": 52.1, "lon": 5.3})[3] is None  # sources with foreign points
    q = lambda how: normalise.position("x", {"lat": 46, "lon": 14.5, "coord_source": how})[2]  # noqa: E731
    assert (q("approximate (settlement)"), q("approximate (centre of the area)"), q("inspire"), q(None)) == (
        "settlement",
        "approximate",
        "exact",
        "exact",
    )


def test_a_record_with_nan_can_be_stored_as_json():
    raw = normalise.normalise("arso_hydro", {"series_id": "a:b", "lat": float("nan"), "variable": "x"}).meta["raw"]
    assert raw["lat"] is None and json.loads(json.dumps(raw, allow_nan=False)) == raw


# ------------------------------------------------------------------ normalise: one record per source family
FIELDS = ("quantity_code", "unit", "statistic", "period", "time_label", "time_source", "kind", "official", "backend")
EXPECTED = {
    # the sea gauge: sea level and sea temperature under the old column names and the new ones
    "arso:hydro:surface:9350:gladina_morja_[cm]:hourly": (
        "sea_level",
        "cm",
        "instant",
        "1 hour",
        "instant",
        "feed",
        "measured",
        True,
        "db",
    ),
    "arso:hydro:surface:9350:water_level_cm:daily": (
        "sea_level",
        "cm",
        "mean",
        "1 day",
        "local_day",
        "feed",
        "measured",
        True,
        "db",
    ),
    "arso:hydro:surface:3850:discharge_m3s:daily": (
        "discharge",
        "m3/s",
        "mean",
        "1 day",
        "local_day",
        "feed",
        "measured",
        True,
        "db",
    ),
    "arso:hydro:surface:3850:discharge_m3s:live": (
        "discharge",
        "m3/s",
        "instant",
        None,
        "instant",
        "feed",
        "measured",
        True,
        "db",
    ),
    "arso:aq:E403:pm10:1h": ("pm10", "ug/m3", "mean", "1 hour", "period_end", "feed", "measured", True, "db"),
    "arso:aq:E403:pm10:1d_mean": ("pm10", "ug/m3", "mean", "1 day", "local_day", "feed", "measured", True, "db"),
    "arso:meteo:daily:1895:tmax": (
        "air_temperature",
        "Cel",
        "max",
        "1 day",
        "local_day",
        "feed",
        "measured",
        True,
        "db",
    ),
    "arso:meteo:halfhourly:1828:padavine": (
        "precipitation",
        "mm",
        "sum",
        None,
        "period_end",
        "feed",
        "measured",
        True,
        "db",
    ),
    "nap:weather_dars:101:relativeHumidity": (
        "relative_humidity",
        "%",
        "instant",
        None,
        "instant",
        "feed",
        "measured",
        True,
        "db",
    ),
    "nap:fcd:71:travelTime": ("travel_time", "s", "instant", None, "instant", "feed", "reading", False, "db"),
    "nap:ev:SI*EVT*P256P:total": (
        "charging_points",
        "{count}",
        "instant",
        None,
        "instant",
        "fetch",
        "measured",
        False,
        "db",
    ),
    "dem:he_dravograd:discharge": ("discharge", "m3/s", "instant", None, "instant", "fetch", "measured", False, "db"),
    "goriva:766:100": ("fuel_price", "EUR/L", "instant", "1 day", "local_day", "feed", "measured", False, "db"),
    "eles:si:production_forecast": (
        "electric_power",
        "MW",
        "mean",
        "1 hour",
        "period_start",
        "feed",
        "forecast",
        False,
        "db",
    ),
    "cds:era5land_ts:ljubljana:t2m": (
        "air_temperature",
        "K",
        "instant",
        "1 hour",
        "instant",
        "feed",
        "model",
        False,
        "lake",
    ),
    "om:prevruns:ljubljana:temperature_2m_previous_day1": (
        "air_temperature",
        "Cel",
        "instant",
        "1 hour",
        "instant",
        "feed",
        "forecast",
        False,
        "forecast",
    ),
    "cdse:s2_ndvi:SI031:ndvi:mean": (
        "ndvi",
        "1",
        "mean",
        "10 days",
        "period_start",
        "feed",
        "satellite",
        False,
        "lake",
    ),
    "spin:obcina:ajdovscina:incidents": (
        "emergency_incidents",
        "{incidents}/d",
        "count",
        "1 day",
        "local_day",
        "feed",
        "statistic",
        False,
        "db",
    ),
    "arso:potresi:event_count": (
        "earthquakes",
        "{events}",
        "count",
        "1 day",
        "period_start",
        "feed",
        "measured",
        True,
        "db",
    ),
    "entsog:si:ITP-00042:entry": ("gas_flow", "kWh/d", "sum", "1 day", "period_start", "feed", "measured", False, "db"),
    "radioaktivnost:50:DoseRate": ("dose_rate", "nSv/h", "instant", None, "instant", "feed", "measured", True, "db"),
}


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_fixed_fields(by_key, key):
    n = by_key[key]
    assert tuple(getattr(n, f) for f in FIELDS) == EXPECTED[key]
    assert not n.needs_review, n.review


def test_hourly_groundwater_is_the_level_relative_to_the_surface(by_key):
    """CURRENT_ARCHITECTURE 8.6: files written before the connector was corrected name it m a.s.l."""
    hourly = [n for k, n in by_key.items() if k.endswith(":gw_level_m_asl:hourly")]
    daily = [n for k, n in by_key.items() if k.endswith(":gw_level_m_asl:daily")]
    assert hourly and daily
    assert {(n.quantity_code, n.unit) for n in hourly} == {("groundwater_level_rel_surface", "cm")}
    assert {(n.quantity_code, n.unit) for n in daily} == {("groundwater_level", "m")}
    assert all(n.meta["valid_min"] < 0 for n in hourly)  # the range of the quantity it really is


def test_a_half_hour_of_arso_ends_at_its_stamp_and_a_momentary_value_does_not():
    def label(key):
        return normalise.normalise(
            "arso_meteo", {"series_id": f"arso:meteo:{key}", "variable": key.split(":")[-1]}
        ).time_label

    assert {
        label(f"halfhourly:1828:{v}") for v in ("t2m", "t2mmax", "t2mmin", "padavine", "energija_gl", "veter_hitrost")
    } == {"period_end"}
    assert label("halfhourly:1828:t2m_termin") == label("halfhourly:1828:rh_termin") == "instant"
    assert label("daily:1828:t2m_klima") != "period_end"


def test_what_is_flagged_for_review(by_key):
    assert by_key["goriva:2320:KOEL"].review == ["position 1e-15, -1e-15 is outside Slovenia"]
    assert by_key["goriva:2320:KOEL"].place.lat is None  # refused, not repaired
    n = normalise.normalise(
        "arso_live", {"series_id": "arso:obs:X:new_thing", "station_id": "X", "variable": "new_thing"}
    )
    assert n.needs_review and "no row in the semantic table" in n.review
    n = normalise.normalise("eobs", {"series_id": "eobs:p:tg", "point_id": "p", "variable": "tg", "unit": "furlongs"})
    assert not n.needs_review and n.unit == "Cel"  # the semantic table says what the stored unit is
    dataset = by_key["published:gw_ljubljana"]  # describes a dataset: no values, nothing to review
    assert (dataset.kind, dataset.needs_review, dataset.place) == ("metadata", False, None)
    assert not any(n.needs_review for k, n in by_key.items() if k.startswith(("sistat:", "eurostat:")))


def test_every_unit_is_in_the_vocabulary_or_flagged(by_key):
    for n in by_key.values():
        assert n.unit is None or n.unit in normalise.UNITS or n.needs_review, (n.key, n.unit)


def test_places_use_the_providers_scheme_not_the_source(by_key):
    live, archive = (
        by_key["arso:hydro:surface:3850:discharge_m3s:live"],
        by_key["arso:hydro:surface:3850:discharge_m3s:daily"],
    )
    assert live.source == "arso_live" and archive.source == "arso_hydro"
    assert live.place.xref == archive.place.xref == ("arso_hydro", "3850")
    assert by_key["arso:hydro:surface:9350:water_level_cm:daily"].place.kind == "sea"
    assert by_key["nap:fcd:71:travelTime"].place.xref == ("nap_fcd", "71")
    assert by_key["nap:events:SI:VehicleObstruction"].place.xref == ("iso3166", "SI")
    assert by_key["cdse:s2_ndvi:SI031:ndvi:mean"].place.xref == ("nuts", "SI031")
    assert by_key["spin:reco:celje:total:incidents"].place.type == "admin_unit"
    assert (
        by_key["cds:era5land_ts:ljubljana:t2m"].place.xref
        == by_key["eobs:ljubljana:tg"].place.xref
        == ("point", "ljubljana")
    )
    assert by_key["published:gw_ljubljana:ljbarje:g_12:gw_level_m_asl"].place.kind == "groundwater"


def test_the_2020_crawl_of_arso_pages_belongs_to_the_arso_gauges():
    """D-026: the crawl stays a source of its own, yet its gauges and wells are ARSO's, by ARSO's code."""
    base = {"domain": "hydro", "dataset": "arso_amp_2020_surface", "station_name": "Bača pri Modreju"}
    river = {
        **base,
        "series_id": "atena:arso_amp:surface:8500:discharge_m3s",
        "station_id": "arso_amp-surface-8500",
        "arso_sifra": "8500",
        "water_body": "Bača",
        "variable": "discharge_m3s",
        "unit": "m3/s",
        "kind": "surface water",
    }
    n = normalise.normalise("atena", river)
    assert n.place.xref == ("arso_hydro", "8500") and n.place.kind == "hydro" and n.quantity_code == "discharge"
    assert not n.needs_review, n.review
    well = {
        **base,
        "dataset": "arso_amp_2020_ground",
        "series_id": "atena:arso_amp:ground:01094:gw_level_rel_surface_cm",
        "station_id": "arso_amp-ground-01094",
        "arso_sifra": "01094",
        "variable": "gw_level_rel_surface_cm",
        "unit": "cm",
        "kind": "ground water",
    }
    n = normalise.normalise("atena", well)
    assert n.place.xref == ("arso_hydro", "01094") and n.place.kind == "groundwater"
    assert n.quantity_code == "groundwater_level_rel_surface"
    unknown = {**well, "series_id": "atena:arso_amp:ground:amp-x:water_temp_c", "arso_sifra": None}
    unknown.update(station_id="arso_amp-ground-amp-x", variable="water_temp_c", unit="°C")
    assert normalise.normalise("atena", unknown).place.xref == ("atena_amp", "arso_amp-ground-amp-x")
    lamp = {"series_id": "atena:miren_lamp:1:power_measured_w", "dataset": "miren_lamps", "station_id": "miren_lamp-1"}
    assert normalise.normalise("atena", {**lamp, "variable": "power_measured_w"}).place.xref == ("atena_lamp", "1")


def test_series_met_in_data_without_metadata():
    n = normalise.from_key("ecmwf_opendata", "ecmwf:46.0_14.5:2t")
    assert (n.quantity_code, n.unit, n.kind, n.backend) == ("air_temperature", "K", "forecast", "forecast")
    assert n.place.xref == ("ecmwf_point", "46.0_14.5") and (n.place.lat, n.place.lon) == (46.0, 14.5)
    assert n.needs_review and n.review[-1].startswith("registered from data")
    n = normalise.from_key("traffic", "nap:counter:0209-11:veh_per_h")
    assert n.place.xref == ("nap_counter", "0209") and n.quantity_code == "traffic_flow"
    assert normalise.from_key("nap", "nap:fcd:123:travelTime").kind == "reading"  # also before its metadata is read
    n = normalise.from_key("nap", "nap:something:never:seen")
    assert n.needs_review and n.quantity_code is None


# ------------------------------------------------------------------ entities: which codes are one thing
def test_koper_tide_gauge_is_one_entity(groups):
    c = cluster_of(groups, "arso_hydro", "9350")
    assert [p.xref for p in c.members] == [("arso_hydro", "9350")] and c.head.kind == "sea"
    # the weather station on the same pier is another kind of station, and another entity
    assert cluster_of(groups, "arso_meteo", "2293") is not c


def test_vida_buoy_is_arso_station_9400(groups):
    c = cluster_of(groups, "nib_buoy", "vida")
    assert {p.xref for p in c.members} == {("arso_hydro", "9400"), ("nib_buoy", "vida")}
    assert c.origin == "arso_hydro:9400" and c.merged_from[0]["rule"] == "overrides.csv"


def test_a_sava_gauge_is_one_entity_for_archive_and_live(groups, by_key):
    c = cluster_of(groups, "arso_hydro", "3850")
    assert len(c.members) == 1 and c.head.name == "Čatež I"
    assert {n.source for n in by_key.values() if n.place and n.place.xref == ("arso_hydro", "3850")} == {
        "arso_hydro",
        "arso_live",
    }


def test_ljubljana_bezigrad_weather_station_is_one_entity(groups):
    c = cluster_of(groups, "arso_meteo", "1895")
    assert {p.xref for p in c.members} == {
        ("arso_meteo", "1895"),  # the main station (daily values)
        ("arso_meteo", "1828"),  # the automatic station at the same place
        ("arso_live_meteo", "LJUBL-ANA_BEZIGRAD"),  # the live feed calls it "Ljubljana"
    }
    assert c.head.kind == "meteo" and c.head.scheme == "arso_meteo"


def test_ljubljana_bezigrad_air_quality_station_is_one_entity(groups):
    c = cluster_of(groups, "arso_aq", "E403")
    assert {p.xref for p in c.members} == {("arso_aq", "E403"), ("eea_station", "SI0003A")}
    assert c.origin == "arso_aq:E403" and c.head.kind == "air_quality"
    assert c is not cluster_of(groups, "arso_meteo", "1895")  # same place, another kind of station


def test_eea_stations_merge_by_distance_and_beyond_300_m_only_with_the_same_name(groups):
    near = cluster_of(groups, "eea_station", "SI0071A")  # MS Cankarjeva, 381 m from ARSO's MS Cankarjeva
    assert ("arso_aq", "E410") in {p.xref for p in near.members}
    assert near.merged_from[0]["rule"].endswith("of the same name") and 300 < near.merged_from[0]["distance_m"] < 500
    apart = cluster_of(groups, "eea_station", "SI0033A")  # Murska Sobota-Rakican, 418 m from "MS Rakičan"
    assert [p.xref for p in apart.members] == [("eea_station", "SI0033A")]
    assert len(cluster_of(groups, "eea_station", "SI0060A").members) == 1  # the old Kranj station, 668 m away
    assert cluster_of(groups, "eea_station", "SI0035A").head.lat is None  # no position: nothing to match by


def test_successive_stations_of_one_name_are_one_entity(groups):
    c = cluster_of(groups, "arso_meteo", "1133")  # Postojna: three stations within 410 m over the years
    assert {p.code for p in c.members} == {"1133", "1134", "2664"}


def test_road_weather_stations_of_two_networks_are_never_merged(groups):
    a, b = cluster_of(groups, "nap_weather_dars", "101"), cluster_of(groups, "nap_weather_drsi2", "101")
    assert a is not b and len(a.members) == len(b.members) == 1
    same_place = [
        Place("monitoring_station", f"nap_weather_{n}", "7", "Kozina", "road_weather", 45.6, 13.9, "exact")
        for n in ("dars", "drsi1")
    ]
    assert len(entities.clusters(same_place)) == 2


def test_no_place_is_called_by_a_bare_code(groups):
    for g in groups:
        assert not re.match(r"^(weather_|wind |fcd |ev |parking |truckparking |SI0\d)", g.head.name), g.head
    station = cluster_of(groups, "nap_weather_drsi2", "101").head  # the file of the test has no name for it
    assert (station.name, station.nameless) == ("Road weather station 101", True)
    record = {"series_id": "nap:weather_drsi2:216:windSpeed", "dataset": "weather_drsi2", "station": "216"}
    called, _ = normalise.place_of("nap", record | {"name": "Pečica"})
    assert called and (called.name, called.code, called.nameless) == ("Pečica", "216", False)
    assert entities.clusters([normalise.place_of("nap", record)[0], called])[0].head == called
    for source, dataset in (("published", "sloclim_v2"), ("eobs", "eobs")):
        point = {
            "dataset": dataset,
            "point_id": "g0.25_46.545_16.495",
            "point_name": "SI031",
            "lat": 46.545,
            "lon": 16.495,
        }
        there, _ = normalise.place_of(source, point)
        assert there and (there.name, there.nameless) == ("Grid point 46.55 N 16.50 E", True), source
    every, _ = normalise.place_of("nap", {"series_id": "nap:ev:SI:total", "dataset": "ev", "station": "SI"})
    assert every and every.name == "All charging sites in Slovenia"


def test_a_live_feed_of_a_well_may_be_silent_for_longer():
    def meta(key, source="arso_live"):
        record = {"series_id": key, "variable": "gw_level_rel_surface_cm", "unit": "cm", "domain": "hydro"}
        return normalise.normalise(source, record).meta

    well = "arso:hydro:ground:01005:gw_level_rel_surface_cm"
    assert meta(well + ":live")["silent_after_h"] == 36
    assert "silent_after_h" not in meta(well + ":hourly", "arso_hydro")


def test_approximate_positions_do_not_merge_stations():
    def at(code, quality):
        return Place("monitoring_station", "arso_hydro", code, "Apače", "groundwater", 46.69, 15.89, quality)

    assert len(entities.clusters([at("1", "settlement"), at("2", "settlement")])) == 2
    assert len(entities.clusters([at("1", "exact"), at("2", "exact")])) == 1


def _at_one_spot(closed_as="restricted", scheme="aaa"):
    """A public station and a closed one of the same name and kind, some metres apart."""
    where = dict(kind="air_quality", lat=46.36, lon=15.11, geom_quality="exact")
    return (
        Place("monitoring_station", "eea_station", "SI0", "Velenje", source="eea_aq", **where),
        Place("monitoring_station", scheme, "YE", "Velenje", source="eimv", access_class=closed_as, **where),
    )


def test_places_of_different_classes_are_never_merged():
    (public, closed), (_, internal) = _at_one_spot(), _at_one_spot("internal", "bbb")
    for places in ([public, closed, internal], [internal, closed, public]):
        got = {c.origin: (c.access(), c.merged_from) for c in entities.clusters(places)}
        assert got == {"eea_station:SI0": ("public", []), "aaa:YE": ("restricted", []), "bbb:YE": ("internal", [])}
    _, other = _at_one_spot(scheme="ccc")
    assert len(entities.clusters([closed, other])) == 1  # two of one class are one station, as before
    # also where the rule is the nearest station
    ours = Place("monitoring_station", "arso_aq", "E1", "Velenje", "air_quality", 46.36, 15.11, "exact",
                 access_class="restricted")  # fmt: skip
    assert len(entities.clusters([public, ours])) == 2


def test_overrides_split_and_merge():
    live = Place("monitoring_station", "arso_live_meteo", "LJ", "Ljubljana", "meteo", 46.0655, 14.5124, "exact")
    main = Place("monitoring_station", "arso_meteo", "1895", "Ljubljana Bežigrad", "meteo", 46.0655, 14.5124, "exact")
    far = Place("monitoring_station", "arso_meteo", "9", "Somewhere else", "meteo", 46.5, 15.5, "exact")
    assert len(entities.clusters([live, main, far])) == 2
    split = entities.Override("arso_live_meteo", "LJ", "split", None)
    assert len(entities.clusters([live, main, far], [split])) == 3
    merge = entities.Override("arso_meteo", "9", "merge", ("arso_meteo", "1895"))
    assert len(entities.clusters([live, main, far], [merge])) == 1


def _two_gauges():
    """ARSO's river gauges of one name on two waters: (the one that keeps the place, the other) of each pair."""
    return [
        tuple(
            Place(
                "monitoring_station", "arso_hydro", code, name, "hydro", lat, lon, "exact", attrs={"water_body": water}
            )
            for code, water, lat, lon in pair
        )
        for name, *pair in (
            ("Mlino", ("3350", "Blejsko jezero", 46.35999, 14.09926), ("3370", "Natega", 46.35697, 14.0999)),
            ("Mala Zaka", ("3342", "Mišca", 46.36813, 14.08642), ("3343", "Krivica", 46.36763, 14.08581)),
            ("Podroteja", ("8351", "Idrijca-kanal", 45.98696, 14.03022), ("8453", "Podroteja", 45.98598, 14.02972)),
        )
    ]


def test_two_gauges_of_one_name_on_two_waters_are_two_places():
    for pair in _two_gauges():
        assert len(entities.clusters(pair)) == 1  # what the rule of the same name makes of them
        assert len(entities.clusters(pair, entities.overrides())) == 2


def test_the_overrides_file_is_readable():
    rows = entities.overrides()
    assert entities.Override("nib_buoy", "vida", "merge", ("arso_hydro", "9400"), rows[0].note) in rows


# ------------------------------------------------------------------ flat files
def test_every_quantity_code_of_the_semantic_table_has_a_row():
    listed = {r["code"]: r for r in quantities.read()}
    assert set(quantities.codes()) <= set(listed)
    assert len(listed) == len(quantities.read())  # no code twice
    for r in listed.values():
        # both languages of the application (plan 15): a quantity is never named in English only
        assert r["name_en"] and r["name_sl"] and r["unit"] in normalise.UNITS, r


def test_every_semantic_row_with_a_quantity_has_a_code():
    with semantics.TABLE.open(encoding="utf-8", newline="") as f:
        missing = [(r["source"], r["variable"]) for r in csv.DictReader(f) if r["quantity"] and not r["quantity_code"]]
    assert not missing


def test_one_quantity_for_what_several_sources_measure():
    table = semantics.rows()

    def code(source, variable):
        return semantics.lookup(source, {"series_id": "x", "variable": variable}, table)["quantity_code"]

    assert code("arso_hydro", "water_temp_c") == code("arso_live", "water_temp_c") == code("atena", "water_temp_c")
    assert code("arso_live", "t") == code("copernicus_cds", "t2m") == code("ecmwf_opendata", "2t") == "air_temperature"
    assert code("arso_live", "pm2.5") == code("eea_aq", "PM2.5") == code("sensor_community", "pm25") == "pm2_5"


def test_every_source_has_an_access_class_with_a_reason():
    mods = sources.modules()
    assert set(mods) <= set(sources.ACCESS), sorted(set(mods) - set(sources.ACCESS))
    assert all(cls in ("public", "restricted", "internal") and why for cls, why in sources.ACCESS.values())
    assert sources.access_class("sunseed") == sources.access_class("atena") == "internal"
    for name, module in mods.items():  # public only with an open licence and nothing left to settle
        if sources.access_class(name) == "public":
            assert not (getattr(module, "PROVENANCE", {}) or {}).get("watch"), name
        row = sources.describe(name, module)
        assert row["title"] and row["domain"]


def test_the_registry_runs_as_a_service_on_sentinel_only():
    from soca_fm.jobs import services

    s = next(s for s in services.SERVICES if s.name == "registry")
    assert (s.args, s.every, s.group, s.kind) == ("soca_fm.registry sync", 30, "system", "every")
    assert s in services.services("sentinel") and s not in services.services("atena")


# ------------------------------------------------------------------ the tables
def rows(conn, query, params=None):
    return conn.execute(query, params).fetchall()


def snapshot(conn):
    """Every row of the registry with the transaction that wrote it."""
    out = {}
    for table, key in (
        ("source", "name"),
        ("quantity", "code"),
        ("entity_type", "code"),
        ("entity", "entity_id"),
        ("series", "key"),
    ):
        out[table] = dict(rows(conn, f"SELECT {key}::text, xmin::text FROM {table}"))
    out["entity_xref"] = dict(
        rows(conn, "SELECT scheme || ':' || code, xmin::text || ':' || entity_id FROM entity_xref")
    )
    return out


@pytest.fixture
def synced(db):
    res = registry.sync(RAW, conn=db)
    db.commit()
    return res


def entity_of(conn, scheme, code):
    return rows(conn, "SELECT entity_id FROM entity_xref WHERE scheme = %s AND code = %s", [scheme, code])[0][0]


def test_sync_registers_every_key(db, synced, by_key):
    assert sum(synced["series"].values()) == len(by_key)
    assert {k for (k,) in rows(db, "SELECT key FROM series")} == set(by_key)
    assert rows(db, "SELECT count(*) FROM series WHERE meta->'raw'->>'series_id' IS DISTINCT FROM key") == [(0,)]
    unit_problem = rows(
        db,
        "SELECT key FROM series WHERE unit IS NOT NULL AND NOT unit = ANY(%s) AND NOT needs_review",
        [sorted(normalise.UNITS)],
    )
    assert unit_problem == []
    assert rows(
        db,
        "SELECT count(*) FROM series s JOIN source USING (source_id) WHERE name = 'arso_live' AND s.access_class <> 'public'",
    ) == [(0,)]
    assert rows(db, "SELECT count(*) FROM series WHERE first_ts IS NOT NULL OR n_obs IS NOT NULL") == [
        (0,)
    ]  # the loader's


@pytest.mark.parametrize(
    ("scheme", "code", "from_sources", "codes"),
    [
        ("arso_hydro", "9350", {"arso_hydro", "arso_live"}, {"arso_hydro:9350"}),
        ("nib_buoy", "vida", {"arso_hydro", "arso_live", "nib_buoy"}, {"arso_hydro:9400", "nib_buoy:vida"}),
        ("arso_hydro", "3850", {"arso_hydro", "arso_live"}, {"arso_hydro:3850"}),
        (
            "arso_meteo",
            "1895",
            {"arso_meteo", "arso_live"},
            {"arso_meteo:1895", "arso_meteo:1828", "arso_live_meteo:LJUBL-ANA_BEZIGRAD"},
        ),
        ("arso_aq", "E403", {"arso_live", "eea_aq"}, {"arso_aq:E403", "eea_station:SI0003A"}),
    ],
)
def test_a_station_is_one_entity_with_series_from_every_source(db, synced, scheme, code, from_sources, codes):
    eid = entity_of(db, scheme, code)
    assert {
        f"{s}:{c}" for s, c in rows(db, "SELECT scheme, code FROM entity_xref WHERE entity_id = %s", [eid])
    } == codes
    got = rows(db, "SELECT DISTINCT name FROM series JOIN source USING (source_id) WHERE entity_id = %s", [eid])
    assert {name for (name,) in got} == from_sources
    (geom, quality, merged) = rows(
        db, "SELECT ST_AsText(geom), geom_quality, attrs->'merged_from' FROM entity WHERE entity_id = %s", [eid]
    )[0]
    assert geom.startswith("POINT(") and quality == "exact" and (len(codes) == 1) == (merged is None)


def test_sync_twice_changes_no_row(db, synced):
    before = snapshot(db)
    again = registry.sync(RAW, conn=db)
    db.commit()
    assert again.get("unchanged")  # nothing was even read
    forced = registry.sync(RAW, conn=db, force=True)
    db.commit()
    assert not forced.get("unchanged") and sum(forced["series"].values()) == 0
    assert forced["entities"]["created"] == forced["entities"]["updated"] == forced["entities"]["xrefs"] == 0
    assert snapshot(db) == before


def test_the_register_of_sales_names_no_municipality_and_its_metadata_is_found(db, synced, tmp_path):
    """Written by the connector, stored by the registry, read by the API: the names came out in capitals, and the date of
    the database and the first year of a younger municipality were looked for where they are not (23 Dec 2026)."""
    from soca_fm import market
    from soca_fm.auth.access import Access
    from soca_fm.ingest import gurs_etn
    from soca_fm.ingest.meta import to_records

    raw = tmp_path / "raw"
    names = {"nova_vas": "NOVA VAS-POLJE", "mirna": "MIRNA"}
    keys = [f"gurs_etn:{p}:{k}_sales_12m" for p in ("SI", *names) for k in ("flat", "house")]
    (raw / "gurs_etn").mkdir(parents=True)
    lines = to_records("gurs_etn", gurs_etn._meta(keys, names, {"mirna": 2012}, "2026-11-21"))
    (raw / "gurs_etn" / "series.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    called = {"nova_vas": "Nova vas - Polje", "mirna": "Mirna"}

    def shown():
        return dict(
            rows(
                db,
                "SELECT x.code, e.name FROM entity e JOIN entity_xref x USING (entity_id) WHERE x.scheme = 'obcina' AND x.code = ANY(%s)",
                [list(names)],
            )
        )

    registry.sync(raw, conn=db)
    assert shown() == names  # nobody else names them yet
    (raw / "sos112").mkdir()
    units = [
        {
            "series_id": f"spin:obcina:{p}:incidents",
            "variable": "incidents",
            "region": f"obcina:{p}",
            "region_name": f"{n} (municipality)",
        }
        for p, n in called.items()
    ]
    (raw / "sos112" / "series.jsonl").write_text("".join(json.dumps(x) + "\n" for x in units), encoding="utf-8")
    registry.sync(raw, conn=db)
    assert shown() == called  # the names in capitals go away by themselves
    registry.sync(raw, conn=db, only=["gurs_etn"])
    registry.sync(raw, conn=db, force=True)
    assert shown() == called

    for key, values in {"SI": [3000, 4000], "mirna": [0, 6], "nova_vas": [7, 0]}.items():
        for k in ("flat", "house"):
            for year, v in zip((2011, 2012), values, strict=True):
                db.execute(
                    "INSERT INTO obs (series_id, ts, value) SELECT series_id, make_timestamptz(%s, 12, 1, 0, 0, 0, 'UTC'), %s FROM series WHERE key = %s",
                    [year, v, f"gurs_etn:{key}:{k}_sales_12m"],
                )
    got, _ = market.years(db, Access())
    assert (got["years"], got["database"]) == ([2011, 2012], "2026-11-21")
    assert {p["name"]: p["flat_sales"] for p in got["places"]} == {"Mirna": [None, 6], "Nova vas - Polje": [7, 0]}


def test_a_source_that_has_only_events_can_be_synced_by_name(db, synced):
    done = registry.sync(RAW, only=["power_cuts"], conn=db)
    assert done["series"] == {} and done["read"] == {}
    assert db.execute("SELECT access_class FROM source WHERE name = 'power_cuts'").fetchone() == ("restricted",)
    with pytest.raises(ValueError, match=r"no series\.jsonl"):
        registry.sync(RAW, only=["no_such_source"], conn=db)


def test_regions_and_the_country_exist_with_outlines(db, synced):
    got = rows(
        db,
        "SELECT count(*), count(*) FILTER (WHERE GeometryType(geom) = 'MULTIPOLYGON'), count(parent_id) FROM entity WHERE type = 'statistical_region'",
    )
    assert got == [(12, 12, 12)]
    assert rows(
        db, "SELECT name FROM entity e JOIN entity_xref x USING (entity_id) WHERE scheme = 'iso3166' AND code = 'SI'"
    ) == [("Slovenia",)]


def test_a_locked_series_is_left_alone_and_unlocked_it_follows_the_files_again(db, synced):
    from soca_fm.registry import cli

    key = "arso:meteo:daily:1895:tmax"
    db.execute("UPDATE series SET unit = 'K', needs_review = true WHERE key = %s", [key])
    assert cli.lock(db, key) and not cli.lock(db, "no:such:key")
    registry.sync(RAW, conn=db, force=True)
    assert rows(db, "SELECT unit, needs_review FROM series WHERE key = %s", [key]) == [("K", True)]
    assert cli.lock(db, key, locked=False)
    registry.sync(RAW, conn=db, force=True)
    assert rows(db, "SELECT unit, needs_review, meta ? 'locked' FROM series WHERE key = %s", [key]) == [
        ("Cel", False, False)
    ]


def test_a_changed_file_updates_its_series_and_nothing_is_ever_deleted(db, synced, tmp_path):
    raw = tmp_path / "raw"
    shutil.copytree(RAW, raw)
    registry.sync(raw, conn=db, force=True)
    before = snapshot(db)
    path = raw / "radioaktivnost" / "series.jsonl"
    first, second = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    first["unit"], first["station_name"] = "furlongs", "Renamed"
    path.write_text(json.dumps(first) + "\n", encoding="utf-8")  # one record changed, the other gone
    res = registry.sync(raw, conn=db)
    db.commit()
    assert res["series"] == {"radioaktivnost": 1} and res["entities"]["updated"] == 1  # only the changed source
    # the record is kept as written, but the semantic table says what the stored unit is
    got = rows(db, "SELECT unit, needs_review, meta->'raw'->>'unit' FROM series WHERE key = %s", [first["series_id"]])
    assert got == [("nSv/h", False, "furlongs")]
    after = snapshot(db)
    assert set(after["series"]) == set(before["series"]) and second["series_id"] in after["series"]
    assert {t: sum(after[t][k] != v for k, v in before[t].items()) for t in after} == {
        "source": 1,  # the new signature of radioaktivnost
        "quantity": 0,
        "entity_type": 0,
        "entity": 1,
        "series": 1,
        "entity_xref": 0,
    }
    assert rows(db, "SELECT name FROM entity WHERE entity_id = %s", [entity_of(db, "radioaktivnost", "50")]) == [
        ("Renamed",)
    ]


def test_a_split_in_overrides_undoes_a_merge_and_the_series_follow(db, synced, monkeypatch):
    merged = entity_of(db, "arso_aq", "E403")
    assert entity_of(db, "eea_station", "SI0003A") == merged
    split = [*entities.overrides(), entities.Override("eea_station", "SI0003A", "split", None)]
    monkeypatch.setattr(entities, "overrides", lambda path=None: split)
    res = registry.sync(RAW, conn=db, force=True)
    apart = entity_of(db, "eea_station", "SI0003A")
    assert apart != merged == entity_of(db, "arso_aq", "E403") and res["entities"]["created"] == 1
    by_source = dict(
        rows(
            db,
            "SELECT name, min(entity_id) FROM series JOIN source USING (source_id) WHERE entity_id = ANY(%s) GROUP BY 1",
            [[merged, apart]],
        )
    )
    assert by_source == {"arso_live": merged, "eea_aq": apart}
    assert rows(db, "SELECT attrs ? 'merged_from' FROM entity WHERE entity_id = %s", [merged]) == [(False,)]
    # and back: the two become one again; the entity that is left empty stays and says where it went
    monkeypatch.undo()
    registry.sync(RAW, conn=db, force=True)
    assert entity_of(db, "eea_station", "SI0003A") == merged
    assert rows(db, "SELECT (attrs->>'merged_into')::bigint FROM entity WHERE entity_id = %s", [apart]) == [(merged,)]
    assert rows(db, "SELECT count(*) FROM series WHERE entity_id = %s", [apart]) == [(0,)]


def test_gauges_joined_before_come_apart_and_the_first_keeps_its_address(db):
    entities.sync_types(db)
    pairs = _two_gauges()
    places = [p for pair in pairs for p in pair]
    entities.apply(db, entities.clusters(places), whole=True)
    was = {a.code: entity_of(db, *a.xref) for a, _ in pairs}
    assert [entity_of(db, *b.xref) for _, b in pairs] == list(was.values())
    count = rows(db, "SELECT count(*) FROM entity")[0][0]
    res = entities.apply(db, entities.clusters(places, entities.overrides()), whole=True)
    assert res["created"] == 3 and rows(db, "SELECT count(*) FROM entity") == [(count + 3,)]  # none is removed
    for a, b in pairs:
        old, new = was[a.code], entity_of(db, *b.xref)
        assert entity_of(db, *a.xref) == old != new
        said = rows(
            db,
            "SELECT entity_id, attrs->>'water_body', attrs ? 'merged_from' FROM entity WHERE entity_id = ANY(%s) ORDER BY 1",
            [[old, new]],
        )
        assert said == [(old, a.attrs["water_body"], False), (new, b.attrs["water_body"], False)]
    again = entities.apply(db, entities.clusters(places, entities.overrides()), whole=True)
    assert (again["created"], again["updated"], again["xrefs"]) == (0, 0, 0)


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_a_closed_place_beside_a_public_one_in_both_orders_of_arrival(db, order):
    entities.sync_types(db)
    pair = _at_one_spot()
    for i in order:  # one source at a time, as with the loader; then all, as with a sync
        entities.apply(db, entities.clusters([pair[i]]))
    before = [entity_of(db, *p.xref) for p in pair]
    entities.apply(db, entities.clusters(pair), whole=True)
    assert [entity_of(db, *p.xref) for p in pair] == before and before[0] != before[1]
    assert _classes(db, before) == ["public", "restricted"]


def test_a_public_place_that_a_merge_had_closed_is_public_again_under_its_number(db):
    entities.sync_types(db)
    public, closed = _at_one_spot()
    by_hand = entities.Override(*closed.xref, "merge", public.xref)
    entities.apply(db, entities.clusters([public, closed], [by_hand]), whole=True)  # as it was on 24 December 2026
    was = entity_of(db, *public.xref)
    assert entity_of(db, *closed.xref) == was and _classes(db, [was]) == ["restricted"]
    res = entities.apply(db, entities.clusters([public, closed]), whole=True)
    now = entity_of(db, *closed.xref)
    assert entity_of(db, *public.xref) == was != now and _classes(db, [was, now]) == ["public", "restricted"]
    assert res["created"] == 1  # so the sync goes through the series of all sources, and they follow
    assert rows(db, "SELECT attrs ? 'merged_from' FROM entity WHERE entity_id = %s", [was]) == [(False,)]
    assert rows(db, "SELECT count(*) FROM entity_xref WHERE entity_id = %s", [was]) == [(1,)]


def _classes(db, ids):
    return [rows(db, "SELECT access_class FROM entity WHERE entity_id = %s", [i])[0][0] for i in ids]


def _counter(source, name, lat=None, lon=None, elevation=None, **more):
    """One counter of traffic, as a public and as a closed source describe it."""
    where = dict(lat=lat, lon=lon, geom_quality="exact" if lat else "unknown", elevation=elevation)
    return Place("traffic_counter", "telraam", "9", name, source=source, **where, **more)


OPEN_, CLOSED = "published", "nova_gorica_traffic"  # by their classes in sources.ACCESS
SHOWN = "SELECT name, ST_Y(geom), elevation_m, attrs->>'street', access_class, geom_quality FROM entity WHERE entity_id = %s"


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_a_closed_source_never_changes_what_a_public_place_shows(db, order):
    """The public counter of Solkanska obvoznica was called Vojkova cesta by a source that needs a login (D-214)."""
    entities.sync_types(db)
    pair = [
        _counter(OPEN_, "Solkanska obvoznica", attrs=(("street", "public"),)),
        _counter(CLOSED, "Vojkova cesta", 45.96, 13.65, 90.0, attrs=(("street", "closed"),)),
    ]
    stands = [("Solkanska obvoznica", None, None, "public", "public", "unknown")]
    for i in order:  # one source at a time, as with the loader
        entities.apply(db, entities.clusters([pair[i]]))
    place = entity_of(db, "telraam", "9")
    assert rows(db, SHOWN, [place]) == stands
    for places in (pair, pair[::-1]):  # then all, as with a sync
        res = entities.apply(db, entities.clusters(places), whole=True)
        assert (res["created"], res["updated"]) == (0, 0) and rows(db, SHOWN, [place]) == stands
    # as it was on 24 December 2026: the next sync restores it by itself, with the titles of its alerts
    db.execute(
        "UPDATE entity SET name = 'Vojkova cesta', geom = ST_SetSRID(ST_MakePoint(13.65, 45.96), 4326), "
        "geom_quality = 'exact', elevation_m = 90 WHERE entity_id = %s",
        [place],
    )
    assert entities.apply(db, entities.clusters(pair), whole=True)["updated"] == 1
    assert rows(db, SHOWN, [place]) == stands


def test_a_public_place_of_closed_sources_alone_follows_them_in_a_sync_of_all(db):
    """A fuel station gets its new name, but not from the loader, nor where a public source is known (D-214)."""
    entities.sync_types(db)
    entities.apply(db, entities.clusters([_counter(CLOSED, "old")]))
    place = entity_of(db, "telraam", "9")
    db.execute("UPDATE entity SET access_class = 'public' WHERE entity_id = %s", [place])
    new = entities.clusters([_counter(CLOSED, "new")])
    entities.apply(db, new)
    assert rows(db, SHOWN, [place])[0][0] == "old"
    entities.apply(db, new, whole=True)
    assert rows(db, SHOWN, [place])[0][0] == "new" and _classes(db, [place]) == ["public"]
    # the file of the public source is missing today, but its series are there
    source = rows(
        db,
        "INSERT INTO source (name, domain, title, access_class) VALUES (%s, 'mobility', 't', 'public') "
        "ON CONFLICT (name) DO UPDATE SET access_class = 'public' RETURNING source_id",
        [OPEN_],
    )[0][0]
    db.execute("INSERT INTO series (source_id, key, entity_id) VALUES (%s, 'k', %s)", [source, place])
    entities.apply(db, entities.clusters([_counter(CLOSED, "newer")]), whole=True)
    assert rows(db, SHOWN, [place])[0][0] == "new"


def test_the_town_of_a_counter_is_written_in_one_way():
    for city in ("Nova", "NOVA GORICA", "Nova Gorica"):
        meta = {"dataset": "telraam_nova_gorica", "segment": "9", "street": "Cankarjeva Cesta", "city": city}
        place, _ = normalise.place_of("published", meta)
        assert place and place.name == "Cankarjeva Cesta, Nova Gorica"


def test_a_public_position_goes_before_a_better_one_of_a_closed_source():
    pair = [_counter(OPEN_, "A", 46.0, 14.0), _counter(CLOSED, "B", 46.1, 14.1, 90.0)]
    pair[0] = dataclasses.replace(pair[0], geom_quality="approximate")
    for places in (pair, pair[::-1]):
        (c,) = entities.clusters(places)
        assert (c.head.name, c.position().lat, c.access()) == ("A", 46.0, "public")
    # a closed place that somebody joined to a public one by hand says nothing there either, not even its name
    other = dataclasses.replace(pair[1], scheme="aaa")
    (c,) = entities.clusters([other, pair[0]], [entities.Override("aaa", "9", "merge", ("telraam", "9"))])
    assert (c.head.name, c.position().lat) == ("A", 46.0)
    assert c.merged_from == [{"scheme": "aaa", "code": "9", "rule": "overrides.csv"}]
    # what only closed sources describe is theirs, and a place that closes itself is closed as before
    (c,) = entities.clusters([pair[1]])
    assert (c.head.name, c.access()) == ("B", "restricted")
    (c,) = entities.clusters([pair[0], dataclasses.replace(pair[1], access_class="restricted")])
    assert c.access() == "restricted"


def test_a_place_without_a_name_is_called_after_its_settlement_and_its_alerts_follow(db, synced):
    station = entity_of(db, "nap_weather_drsi2", "101")
    assert rows(db, "SELECT name FROM entity WHERE entity_id = %s", [station]) == [("Road weather station 101",)]
    rule = rows(db, "SELECT rule_id FROM rule LIMIT 1") or rows(
        db,
        "INSERT INTO rule (code, class, kind, label_en, level, selector, params) "
        "VALUES ('t', 'data', 'range', 't', 'info', '{}', '{}') RETURNING rule_id",
    )
    db.execute(
        "INSERT INTO alert (rule_id, class, level, state, subject, opened_at, title, entity_id) "
        "VALUES (%s, 'data', 'info', 'open', 's', now(), 'Road weather station 101: Wind: high', %s)",
        [rule[0][0], station],
    )
    db.execute(
        "INSERT INTO entity (type, name, geom) SELECT 'settlement', 'Pečica', ST_Buffer(geom, 0.001) "
        "FROM entity WHERE entity_id = %s",
        [station],
    )
    registry.sync(RAW, conn=db, force=True)
    assert rows(db, "SELECT name, attrs->>'origin' FROM entity WHERE entity_id = %s", [station]) == [
        ("Pečica", "nap_weather_drsi2:101")
    ]
    assert rows(db, "SELECT title FROM alert WHERE entity_id = %s", [station]) == [("Pečica: Wind: high",)]
    # far from every settlement the made-up name stays
    away = entity_of(db, "nap_weather_dars", "101")
    assert rows(db, "SELECT name FROM entity WHERE entity_id = %s", [away]) == [("Road weather station 101",)]


def test_a_road_is_called_as_people_call_it():
    assert [sections.road(r) for r in ("AC-A2", "HC-H4", "PRK-A1", "G2-106", "R3-714", "RT-903", "LC-102120", "")] == [
        ("A2", 1),
        ("H4", 1),
        ("Slip road of A1", 3),
        ("Main road G2-106", 2),
        ("Regional road R3-714", 3),
        ("Regional road RT-903", 3),
        ("Local road", 4),
        ("Local road", 4),
    ]


def test_road_sections_get_their_line_and_name_and_keep_them(db, synced, tmp_path):
    raw = tmp_path / "raw"
    shutil.copytree(RAW, raw)
    (eid, code) = rows(
        db,
        "SELECT entity_id, code FROM entity_xref JOIN entity USING (entity_id) "
        "WHERE scheme = 'nap_fcd' AND geom IS NULL ORDER BY code LIMIT 1",
    )[0]
    assert sections.place(db, raw) == 0  # no table on disk
    db.execute(
        "INSERT INTO entity (type, name, geom) VALUES ('settlement', 'Hrušica', ST_MakeEnvelope(13.9, 46.4, 14.1, 46.5, 4326))"
    )
    files = raw / "nap" / "files"
    files.mkdir(parents=True)

    def table(version, road):
        line = "LINESTRING(13.98 46.45, 13.99 46.45)"
        pd.DataFrame({"code": [code, "none of ours"], "road": [road] * 2, "line": [line] * 2}).to_csv(
            files / f"sections_{version}.csv.gz", index=False
        )

    def now():
        return rows(db, "SELECT name, GeometryType(geom), geom_quality FROM entity WHERE entity_id = %s", [eid])[0]

    table(9, "AC-A2")
    assert registry.sync(raw, conn=db, force=True)["sections"] == 1
    assert now() == ("A2 near Hrušica", "LINESTRING", "exact")
    # the lines are NAP's: not for a visitor (D-108); the places of its stations are
    assert rows(db, "SELECT access_class FROM entity WHERE entity_id = %s", [eid]) == [("restricted",)]
    station = entity_of(db, "nap_weather_drsi2", "101")
    assert rows(db, "SELECT access_class FROM entity WHERE entity_id = %s", [station]) == [("public",)]
    # the feed knows no name: the next sync neither takes it away nor writes the section again
    again = registry.sync(raw, conn=db, force=True)
    assert (again["sections"], again["entities"]["updated"], now()[0]) == (0, 0, "A2 near Hrušica")
    table(10, "G2-106")  # a newer table, by its number and not by the alphabet
    assert registry.sync(raw, conn=db, force=True)["sections"] == 1
    assert now()[0] == "Main road G2-106 near Hrušica"


def test_dry_run_keeps_nothing(db):
    res = registry.sync(RAW, conn=db, dry_run=True)
    assert res["dry_run"] and sum(res["series"].values()) > 150 and res["entities"]["created"] > 50
    assert rows(
        db, "SELECT (SELECT count(*) FROM series), (SELECT count(*) FROM entity), (SELECT count(*) FROM source)"
    ) == [(0, 0, 0)]


def test_ensure_registers_unknown_keys_once(db, synced):
    keys = ["ecmwf:46.0_14.5:2t", "ecmwf:46.0_14.5:tp", "nap:counter:0209-11:veh_per_h", "arso:meteo:daily:1895:tmax"]
    assert series.ensure(db, "ecmwf_opendata", keys[:2]) == 2
    assert series.ensure(db, "traffic", keys[2:3]) == 1
    assert series.ensure(db, "arso_meteo", keys[3:]) == 0 and series.ensure(db, "ecmwf_opendata", keys[:2]) == 0
    got = rows(
        db,
        "SELECT key, needs_review, backend, entity_id IS NOT NULL, quantity_id IS NOT NULL FROM series WHERE key = ANY(%s) ORDER BY key",
        [keys],
    )
    assert got == [
        ("arso:meteo:daily:1895:tmax", False, "db", True, True),  # known: left as it was
        ("ecmwf:46.0_14.5:2t", True, "forecast", True, True),
        ("ecmwf:46.0_14.5:tp", True, "forecast", True, True),
        ("nap:counter:0209-11:veh_per_h", True, "db", True, True),
    ]
    assert entity_of(db, "ecmwf_point", "46.0_14.5") and rows(
        db, "SELECT count(*) FROM entity_xref WHERE scheme = 'ecmwf_point'"
    ) == [(1,)]
    registry.sync(RAW, conn=db, force=True)  # a sync does not take them away
    assert rows(db, "SELECT count(*) FROM series WHERE key = ANY(%s)", [keys]) == [(4,)]


def test_the_review_report_lists_what_needs_a_person(db, synced):
    from soca_fm.registry import cli

    text = cli.review(db)
    assert "position 1e-15, -1e-15 is outside Slovenia" in text and "goriva:2320:KOEL" in text
    assert "nib_buoy:vida" in text and "overrides.csv" in text  # the merges, with their reasons
    assert "Units outside the vocabulary" in text


def test_two_processes_may_create_the_same_source_at_once(db_schema):
    """The loader and the registry, restarted together, both met a source that had no row yet (2026-12-22)."""
    import threading

    first, second = db_schema.connect(), db_schema.connect()
    got = {}

    def other():
        try:
            with second.transaction():
                got["id"] = sources.ensure(second, "a_new_source")
        except Exception as e:
            got["error"] = e

    try:
        with first.transaction():
            mine = sources.ensure(first, "a_new_source")
            t = threading.Thread(target=other)
            t.start()
            t.join(1.0)
            assert t.is_alive()  # it does not see our row yet and waits for our transaction
        t.join(20)
        assert got == {"id": mine}
        assert first.execute("SELECT count(*) FROM source WHERE name = 'a_new_source'").fetchone()[0] == 1
    finally:
        first.close()
        second.close()


def test_the_wind_feed_of_nap_is_in_metres_per_second():
    """D-153: one variable, two units: b2b.wind gives m/s, the road weather stations km/h."""
    for var in ("windSpeed", "maximumWindSpeed"):
        for dataset, unit in (("wind", "m/s"), ("weather_dars", "km/h")):
            n = normalise.normalise(
                "nap",
                {
                    "series_id": f"nap:{dataset}:3:{var}",
                    "dataset": dataset,
                    "station": "3",
                    "param": var,
                    "unit": "km/h",
                },
            )
            assert (n.unit, n.quantity_code) == (unit, "wind_speed")


def test_only_the_wind_is_in_metres_per_second():
    """The web application shows every value in m/s in km/h (``shownUnit`` in web/src/format.ts). A flow speed of a river
    in m/s would be shown so too: give that function the quantity first."""
    wind = {"wind_speed", "wind_component"}
    assert {r["code"] for r in quantities.read() if r["unit"] == "m/s"} == wind
    with semantics.TABLE.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert {r["quantity_code"] for r in rows if r["unit"] == "m/s"} <= wind
