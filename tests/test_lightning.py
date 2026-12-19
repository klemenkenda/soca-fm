import datetime as dt

import pandas as pd
import pytest

from soca_fm.ingest import geo, lightning as L

T0 = pd.Timestamp("2025-07-01 16:30", tz="UTC")
SQUARE = {"SI041": {"name": "A", "polygons": [[[[14, 46], [15, 46], [15, 47], [14, 47], [14, 46]],
                                              [[14.4, 46.4], [14.6, 46.4], [14.6, 46.6], [14.4, 46.6], [14.4, 46.4]]]]},
          "SI044": {"name": "B", "polygons": [[[[13, 45], [14, 45], [14, 46], [13, 46], [13, 45]]]]}}


@pytest.fixture(autouse=True)
def regions(monkeypatch):
    monkeypatch.setattr(geo, "nuts3_regions", lambda: SQUARE)


def flashes(*rows):
    return pd.DataFrame([{"slot": s, "time": s, "lat": a, "lon": o, "duration_ms": 100.0, "footprint_px": 3.0,
                          "groups": 5.0, "events": 20.0} for s, a, o in rows], columns=L.COLS)


def test_regions_and_holes():
    assert list(L.regions_of([46.2, 46.5, 45.5, 48], [14.2, 14.5, 13.5, 14.2])) == ["SI041", "", "SI044", ""]


def test_counts_keep_zeros_and_gaps():
    slots = {T0: False, T0 + 3 * L.STEP: True}
    c = L.counts(flashes((T0, 46.2, 14.2), (T0, 45.5, 13.5), (T0, 48, 14.2)), slots)
    si = c[c.series_id == "lightning:SI:flash_count"]
    assert list(si.value) == [2, 0] and list(si.quality_flag.eq("suspect")) == [False, True]
    assert c[c.series_id == "lightning:SI044:flash_count"].value.sum() == 1
    none = L.counts(flashes(), {T0: False})
    assert len(none) == 3 and not none.value.any()


def test_second_run_fetches_only_what_is_missing(monkeypatch, tmp_path):
    from soca_fm.ingest import common
    if not common.HAS_PARQUET:
        monkeypatch.setattr(L.pd, "read_parquet", None)
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    day = dt.date(2025, 7, 1)
    have = [T0]
    asked = []
    monkeypatch.setattr(L, "list_day", lambda s, d: {t: "u" for t in have} if d == day else {})
    monkeypatch.setattr(L, "fetch", lambda s, t, u: asked.append(t) or (t, flashes((t, 46.2, 14.2)), False))
    assert L.run_month(None, day, L.START, 2) == 1
    have.append(T0 + L.STEP)
    assert L.run_month(None, day, L.START, 2) == 1
    assert asked == have
    ev, slots = L.load_month("2025-07")
    assert len(ev) == 2 and sorted(slots) == have and not any(slots.values())
    assert L.run_month(None, day, L.START, 2) == 0
