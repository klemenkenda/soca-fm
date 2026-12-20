"""jao, entsog, gie and entsoe on the connector contract: plans, open chunks, secrets, failures (offline)."""
import datetime as dt
import logging

import pytest

from soca_fm.ingest import common, entsoe, entsog, gie, jao
from soca_fm.ingest.contract import default_options


class Resp:
    def __init__(self, status=200, text="", content=b"", js=None):
        self.status_code, self.text, self.content, self._js = status, text, content, js or {}
        self.ok = status < 400

    def json(self):
        return self._js

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}")


class Fake:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def request(self, method, url, **kw):
        self.calls.append((url, kw))
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def opts(mod, **kw):
    return default_options(mod.SPEC, today=dt.date(2026, 12, 20), **kw)


def test_jao_month_is_open_for_five_days_after_its_end():
    o = opts(jao, only=("lta",), start=dt.date(2026, 10, 1))
    assert [(c.name, c.open) for c in jao.plan("datasets", o)] == [
        ("lta_2026_10", False), ("lta_2026_11", False), ("lta_2026_12", True)]
    o = opts(jao, only=("lta",), start=dt.date(2026, 10, 1), end=dt.date(2026, 11, 30))
    assert [c.open for c in jao.plan("datasets", o)] == [False, True]      # 30 Nov is within five days of the end
    assert jao.plan("datasets", opts(jao, only=("lta",)))[0].start == dt.date(2022, 6, 8)


def test_entsog_years_and_the_last_two_are_open():
    plan = entsog.plan("flows", opts(entsog))
    assert [c.name for c in plan] == [f"physical_flow_{y}" for y in range(2021, 2027)]
    assert [c.open for c in plan] == [False] * 4 + [True] * 2
    assert plan[0].start == dt.date(2021, 12, 22) and plan[-1].end == dt.date(2026, 12, 20)


def test_gie_plan_by_platform_zone_and_year():
    names = [c.name for c in gie.plan("daily", opts(gie, only=("alsi",), start=dt.date(2025, 1, 1)))]
    assert names == [f"alsi_{z}_{y}" for z in ("HR", "IT", "EU") for y in (2025, 2026)]
    assert gie.plan("daily", opts(gie, only=("agsi",)))[0].name == "agsi_AT_2011"
    assert gie.plan("daily", opts(gie, only=("alsi",)))[0].name == "alsi_HR_2012"


def test_entsoe_all_and_default_queries():
    default = {c.item[0] for c in entsoe.plan("queries", opts(entsoe))}
    every = {c.item[0] for c in entsoe.plan("queries", opts(entsoe, only=("all",)))}
    assert "gen_units" not in default and "gen_units" in every and default < every


def test_entsoe_token_never_logged_and_401_fails_the_run(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(entsoe, "get_secret", lambda name: "TOKEN123")
    fake = Fake(Resp(401, text="Unauthorized"))
    monkeypatch.setattr(entsoe, "get_session", lambda: fake)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(RuntimeError, match="authentication"):
        entsoe.run("queries", opts(entsoe, only=("load_actual",), start=dt.date(2024, 1, 1)))
    assert len(fake.calls) == 1 and fake.calls[0][1]["params"]["securityToken"] == "TOKEN123"
    assert "TOKEN123" not in caplog.text


def test_entsoe_no_matching_data_marks_closed_chunks_empty(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(entsoe, "get_secret", lambda name: "T")
    monkeypatch.setattr(entsoe, "get_session", lambda: Fake(Resp(400, text="No matching data found")))
    names = entsoe.run("queries", opts(entsoe, only=("load_actual",), start=dt.date(2024, 1, 1)))
    assert names == []
    assert (tmp_path / "entsoe" / "_empty" / "load_actual_2024").exists()
    assert not (tmp_path / "entsoe" / "_empty" / "load_actual_2026").exists()      # the open year


def test_entsog_busy_is_an_error_after_eight_tries(monkeypatch, tmp_path):
    waits = []
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    fake = Fake(Resp(503))
    real = entsog.http.fetch
    monkeypatch.setattr(entsog.http, "fetch", lambda *a, **k: real(*a, **{**k, "sleep": waits.append}))
    with pytest.raises(RuntimeError, match="still busy"):
        entsog.fetch(fake, "Physical Flow", dt.date(2026, 1, 1), dt.date(2026, 1, 2))
    assert len(fake.calls) == 8 and waits == [15 * n for n in range(1, 8)]


def test_entsog_plans_on_29_february():
    from soca_fm.ingest.contract import default_options
    plan = entsog.plan("flows", default_options(entsog.SPEC, today=dt.date(2028, 2, 29)))
    assert plan[0].start == dt.date(2023, 3, 3) and plan[-1].end == dt.date(2028, 2, 29)
    plan = entsog.plan("flows", default_options(entsog.SPEC, today=dt.date(2026, 12, 20)))
    assert plan[0].start == dt.date(2021, 12, 22)                 # any other day: as before
