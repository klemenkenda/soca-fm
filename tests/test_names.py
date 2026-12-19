from soca_fm import semantics
from soca_fm.dashboard.sensors import site_key


def named(*metas, source="x", name="Name"):
    return list(semantics.distinguish(("place", name, source, m) for m in metas).values())


def test_single_series_keep_their_name():
    assert named({"series_id": "a"}) == []


def test_the_most_readable_difference_is_used():
    assert named({"series_id": "q:daily", "freq": "1D"}, {"series_id": "q:hourly", "freq": "1h"}) == ["Name · daily", "Name · hourly"]
    assert named({"series_id": "a", "relative_orbit": "r022"}, {"series_id": "b", "relative_orbit": "r095"}) == [
        "Name · orbit 22", "Name · orbit 95"]
    assert named({"series_id": "a", "nib_column": "CurrentE (2 m)"}, {"series_id": "b", "nib_column": "CurrentE (12 m)"}) == [
        "Name · 2 m", "Name · 12 m"]


def test_without_metadata_the_id_decides():
    assert named({"series_id": "gee:s1:VV:asc:SI031"}, {"series_id": "gee:s1:VV:des:SI031"}) == [
        "Name · ascending orbit", "Name · descending orbit"]


def test_two_differences_are_combined_and_names_are_always_unique():
    m = [{"series_id": f"s:{u}:{i}", "unit_name": u, "unit_eic": e} for i, (u, e) in enumerate([("TE 1", "A"), ("TE 1", "B"), ("TE 2", "C")])]
    out = named(*m)
    assert len(set(out)) == 3 and out[0].startswith("Name · TE 1")
    same = [{"series_id": "a:b"}, {"series_id": "a:b:b"}, {"series_id": "b:a"}]
    assert len(set(named(*same))) == 3


def test_stations_of_two_networks_with_the_same_number_are_two_places():
    a, b = ({"station_id": "101", "dataset": d} for d in ("weather_dars", "weather_drsi2"))
    assert site_key("nap", a) != site_key("nap", b)


def test_dataset_patterns():
    s = semantics.lookup("entsoe", {"series_id": "entsoe:si:outage_line:X:forced", "dataset": "outage_line"})
    assert s["long_name"] == "Transmission line out of service (forced)" and s["unit"] == "0/1"
