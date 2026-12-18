import pandas as pd

from soca_fm.ingest import eo_sites as e


def test_sites_are_unique_closed_patches():
    sites = e.load_sites()
    assert len({s["site_id"] for s in sites}) == len(sites) > 400
    for s in sites:
        rings = s["geometry"]["coordinates"] if s["geometry"]["type"] == "Polygon" else s["geometry"]["coordinates"][0]
        assert rings[0][0] == rings[0][-1]
        assert 45.3 < s["lat"] < 47 and 13.3 < s["lon"] < 16.7 and s["area_ha"] > 0


def test_s1_is_averaged_in_linear_power():
    site = e.load_sites()[0]["site_id"]
    t = pd.Timestamp("2023-07-01 05:00", tz="UTC").value // 10**6
    df = pd.DataFrame({"site": site, "t": [t, t + 25000], "tag": "r146",
                       "VV_mean": [0.1, 0.01], "VV_count": [10, 10]})
    out = e.tidy(df, "s1")
    assert list(out["series_id"]) == [f"eo:s1:VV:r146:{site}"]
    assert abs(out["value"].iloc[0] + 12.596) < 0.01   # 10*log10(0.055), not the mean of -10 and -20
    assert e.meta_for("s1", out["series_id"])[0]["relative_orbit"] == "r146"
