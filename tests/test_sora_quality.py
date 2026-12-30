"""Local sensors in the Poljanska Sora (``ingest/sora_quality.py``). All values are made up: the source is restricted."""

import json
import logging

import pandas as pd
import pytest
import requests

from soca_fm import config, semantics
from soca_fm.ingest import common, sora_quality
from soca_fm.registry import normalise
from soca_fm.registry.series_names import slovenian
from soca_fm.registry.sources import ACCESS, describe

NOW = pd.Timestamp("2026-07-01T10:30:00Z")  # 12:30 local
SECRET = "https://hidden.example:1234"


def answer(*points, field="PH", unit=""):
    points = [{"observedAt": t, "value": v} for t, v in points]
    return {"fieldName": field, "label": "Izmišljeno", "unit": unit, "points": points}


def body(*series):
    return json.dumps({"range": "24h", "series": series}).encode()


@pytest.fixture
def site(monkeypatch, tmp_path):
    for name in ("RAW", "PROVENANCE", "OUTBOX"):
        monkeypatch.setattr(common, f"{name}_DIR", tmp_path / name.lower())
    monkeypatch.setenv(sora_quality.SETTING, SECRET + "/")

    class Site:
        status, clock, error = 200, NOW, None

        def __init__(self):
            self.asked, self.body = [], body(answer(("2026-07-01T12:20:00", 5)))

        def get(self, url, params, **kw):
            assert url == SECRET + "/api/water-quality/series" and kw["allow_redirects"] is False
            self.asked.append(params["range"])
            if self.error:
                raise self.error
            r = requests.Response()
            r.status_code, r._content, r.url = self.status, self.body, url
            return r

        def round(self):
            """One round of a job that has just been started again."""
            return sora_quality.Sensors(session=self).run(once=True)["water"]

    s = Site()
    monkeypatch.setattr(sora_quality.Sensors, "now", lambda self: s.clock)
    return s


def test_a_value_its_time_and_its_place():
    fields = [answer(("2026-07-01T12:20:00", 5), field=k, unit=f.unit) for k, f in sora_quality.FIELDS.items()]
    df, metas = sora_quality.read(body(*fields), NOW)
    assert set(df.timestamp) == {pd.Timestamp("2026-07-01T10:20Z")} and len(df) == len(metas) == 5
    winter, _ = sora_quality.read(body(answer(("2026-01-15T12:20:00", 5))), NOW)
    assert list(winter.timestamp) == [pd.Timestamp("2026-01-15T11:20Z")]
    for m in metas:
        n = normalise.normalise("sora_quality", {"source": "sora_quality", **m.record()}, semantics.rows())
        assert not n.needs_review, (m.series_id, n.review)
        assert (n.place.access_class, n.place.scheme, n.place.kind) == ("restricted", "sora_quality", "hydro")
        assert n.place.geom_quality == "approximate"  # assumed, so never "exact"
        assert slovenian(m.extra["label"])
    assert ACCESS["sora_quality"][0] == "restricted"


def test_the_hour_that_comes_twice_and_what_is_ahead_of_us_are_left_out(caplog):
    points = [("2025-10-26T01:50:00", 1), ("2025-10-26T02:10:00", 2), ("2025-10-26T03:10:00", 3)]
    df, _ = sora_quality.read(body(answer(*points, ("2026-07-01T14:00:00", 4), ("2026-07-01T12:00:00", None))), NOW)
    assert list(df.value) == [1, 3] and "1 values are ahead of us" in caplog.text


def test_an_unknown_field_or_unit_is_left_out_and_nothing_known_is_an_error(caplog):
    good, other = answer(("2026-07-01T12:20:00", 5)), answer(("2026-07-01T12:20:00", 5), field="REDOX", unit="V")
    df, metas = sora_quality.read(body(good, other, answer(field="RADON")), NOW)
    assert len(df) == len(metas) == 1 and "REDOX [V]" in caplog.text and "RADON" in caplog.text
    with pytest.raises(ValueError, match="none of the fields"):
        sora_quality.read(body(other), NOW)


def test_thirty_days_at_the_start_and_after_a_gap_else_one(site):
    assert site.round() == 1
    site.clock += pd.Timedelta(minutes=15)
    site.body = body(answer(("2026-07-01T12:20:00", 5), ("2026-07-01T12:30:00", 5), ("2026-07-01T12:40:00", 6)))
    assert site.round() == 2  # only what is new
    site.clock += pd.Timedelta(minutes=15)
    site.body = body(answer(("2026-07-01T12:20:00", 7), ("2026-07-01T12:30:00", 5), ("2026-07-01T12:40:00", 6)))
    assert site.round() == 1  # a value that was changed
    site.clock += pd.Timedelta(minutes=15)
    assert site.round() == 0  # the sensors are silent, the page answers: no reason to ask for more
    site.clock += pd.Timedelta(hours=24)
    site.round()
    assert site.asked == ["30d", "24h", "24h", "24h", "30d"]


def test_what_could_not_be_stored_comes_again(site, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(sora_quality.Sensors, "_stage", lambda *a: (_ for _ in ()).throw(OSError("disk")))
        assert site.round() == -1
    assert site.round() == 1 and site.asked == ["30d", "30d"]


@pytest.mark.parametrize("status", [302, 401, 403, 404, 429])
def test_a_refusal_stops_everything_for_a_day(site, status):
    site.status = status
    assert site.round() == -1
    p = sora_quality.Sensors(session=site)
    site.clock += pd.Timedelta(hours=23)
    assert p.poll(["water"], {"feeds": {}}, due_only=True) == {} and len(site.asked) == 1
    site.clock, site.status = site.clock + pd.Timedelta(hours=2), 200
    assert p.poll(["water"], {"feeds": {}}, due_only=True) == {"water": 1}


@pytest.mark.parametrize("fault", [503, "lost"])
def test_no_message_holds_the_address(site, fault, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    if fault == "lost":
        site.error = requests.ConnectionError(f"no way to {SECRET}/api")
    else:
        site.status = fault
    assert site.round() == -1 and "no answer" in caplog.text and "hidden" not in caplog.text
    assert not sora_quality.Sensors(session=site).rests()  # a fault, no refusal
    row = describe("sora_quality", sora_quality)
    assert row["landing_url"] is None and "http" not in json.dumps(row)
    monkeypatch.setenv(sora_quality.SETTING, "")
    monkeypatch.setattr(config, "secrets_file", lambda path=None: {})
    with pytest.raises(RuntimeError, match=sora_quality.SETTING):
        sora_quality.Sensors(session=site).fetch("water")
