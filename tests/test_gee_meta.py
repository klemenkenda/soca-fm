"""Offline checks of the Earth Engine product table (no EE calls)."""
import pytest

from soca_fm.ingest import gee


def test_products_have_valid_spec():
    for key, (coll, bands, scale_m, zones, start, mask) in gee.PRODUCTS.items():
        assert coll.count("/") >= 1, key
        assert bands and scale_m > 0 and zones in ("regions", "towns", "both")
        assert start[:2] in ("20",)


@pytest.mark.parametrize("key,expected", [("s5p_no2", 12), ("s1", 2 * 2 * 12), ("mod11a1", 2 * (12 + 20))])
def test_series_meta_counts(monkeypatch, key, expected):
    monkeypatch.setattr(gee, "nuts3_regions", lambda: {f"SI0{i:02d}": {"name": f"r{i}"} for i in range(12)})
    meta = gee.meta_for(key)
    assert len(meta) == expected
    assert len({m["series_id"] for m in meta}) == expected
