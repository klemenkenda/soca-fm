import datetime as dt

import pandas as pd

from soca_fm.ingest import sos112 as s

REG = [{"coezrId": 1, "coezrNaziv": "KRANJ", "obcinaMID": 10, "obcinaNaziv": "Kranj"},
       {"coezrId": 2, "coezrNaziv": "NOVA GORICA", "obcinaMID": 20, "obcinaNaziv": "Šempeter - Vrtojba"}]


def row(t, unit=1, town=10, group=40000, sub=40100, people=3, cost=10.0):
    r = next(x for x in REG if x["obcinaMID"] == town)
    return {"nastanekCas": t, "dogodekSkupinaId": group, "dogodekSkupinaNaziv": "x", "dogodekPodskupinaId": sub,
            "dogodekPodskupinaNaziv": "y", "dogodekId": sub + 1, "coezrId": r["coezrId"], "obcinaMID": town,
            "ezrId": unit, "steviloLokacij": 1, "lokacijaAktiviranjeEZRSodelujociSestevek": people,
            "lokacijaAktiviranjeEZRPoskodovaniSestevek": 0, "lokacijaAktiviranjeEZRStroskiSestevek": cost}


def get(df, sid, t):
    return df[(df.series_id == sid) & (df.timestamp == pd.Timestamp(t, tz="UTC"))]["value"].item()


def test_units_at_one_incident_are_interventions_not_incidents():
    rows = [row("2025-01-01T00:20:00"), row("2025-01-01T00:20:00", unit=2), row("2025-01-02T12:00:00", town=20),
            row("2025-01-05T12:00:00")]                                   # after last_day: not settled yet
    df, meta = s.aggregate(rows, 2025, dt.date(2025, 1, 3), REG)
    assert get(df, "spin:si:fire:incidents", "2025-01-01") == 1
    assert get(df, "spin:si:fire:interventions", "2025-01-01") == 2
    assert get(df, "spin:si:total:personnel", "2025-01-01") == 6
    assert get(df, "spin:si:building_fire:incidents", "2025-01-02") == 1
    assert get(df, "spin:si:flood:incidents", "2025-01-03") == 0           # explicit zero
    assert get(df, "spin:reco:nova_gorica:total:incidents", "2025-01-02") == 1
    assert get(df, "spin:obcina:sempeter_vrtojba:incidents", "2025-01-02") == 1
    assert get(df, "spin:si:total:incidents_1h", "2024-12-31 23:00") == 1  # 00:20 local is 23:20 UTC
    assert df.timestamp.max() < pd.Timestamp("2025-01-04", tz="UTC")
    assert not df.duplicated(["series_id", "timestamp"]).any() and set(df.series_id) == set(meta)


def test_rows_without_a_type_count_in_the_total():
    r = {k: None if k.startswith("dogodek") else v for k, v in row("2023-07-22T08:16:34.647").items()}
    df, _ = s.aggregate([r, row("2023-07-22T09:00:00")], 2023, dt.date(2023, 7, 22), REG)
    assert get(df, "spin:si:total:incidents", "2023-07-22") == 2
    assert get(df, "spin:si:untyped:incidents", "2023-07-22") == 1


def test_costs_before_the_euro_are_converted():
    for year, eur in ((2006, 100), (2007, 23964)):
        df, _ = s.aggregate([row(f"{year}-01-01T10:00:00", cost=23964.0)], year, dt.date(year, 1, 1), REG)
        assert abs(get(df, "spin:si:fire:cost_eur", f"{year}-01-01") - eur) < 1e-6


def test_hours_of_the_clock_change_days():
    for day, hours in (("2025-03-30", 23), ("2025-10-26", 25)):
        d = dt.date.fromisoformat(day)
        df, _ = s.aggregate([row(day + "T02:30:00")], 2025, d, REG)
        h = df[df.series_id == "spin:si:total:incidents_1h"]
        local = h.timestamp.dt.tz_convert(s.TZ)
        assert (local.dt.date == d).sum() == hours and h.value.sum() == 1


def test_recent_days_are_provisional():
    df, _ = s.aggregate([row("2025-01-01T10:00:00")], 2025, dt.date(2025, 3, 1), REG)
    f = s.flag_provisional(df, dt.date(2025, 3, 3)).groupby("quality_flag")["timestamp"].agg(["min", "max"])
    assert f.loc["provisional", "min"] == pd.Timestamp("2025-02-01", tz="UTC")
    assert f.loc["", "max"] < pd.Timestamp("2025-02-01", tz="UTC")


def test_which_years():
    """The current year is open, last year's until June, the others are read once."""
    from soca_fm.ingest.contract import Options
    plan = lambda today: [(c.start.year, c.open) for c in s.plan("archive", Options(today=today))]
    p = plan(dt.date(2026, 12, 19))
    assert [y for y, o in p if o] == [2026] and p[0] == (2005, False) and p[-1] == (2026, True)
    assert [y for y, o in plan(dt.date(2027, 2, 1)) if o] == [2026, 2027]
    assert [y for y, o in plan(dt.date(2027, 7, 1)) if o] == [2027]


def live(start, reported=None, name="Požari", kind="Požar, eksplozija", town="Kranj"):
    return {"nastanekCas": start, "prijavaCas": reported or start, "dogodekNaziv": name, "intervencijaVrstaNaziv": kind,
            "obcinaNaziv": town, "wgsLatApprox": 46.268, "wgsLonApprox": 14.272, "besedilo": "private text"}


def test_live_list_keeps_no_text_and_no_place_of_ill_people():
    d = s.parse_live([live("2026-12-19T10:00:00"), live("2026-12-19T11:00:00", name="Reševanje obolelih oseb")])
    assert "private" not in d.to_csv()
    assert d.lat.tolist()[0] == 46.27 and d.lat.isna().tolist() == [False, True]


def test_live_list_replaces_its_period_and_keeps_older_events():
    now = pd.Timestamp("2026-12-19T12:10", tz="UTC")
    old = s.parse_live([live("2026-12-17T10:00:00"), live("2026-12-19T09:00:00"), live("2026-12-19T09:30:00", town="Bled")])
    new = s.parse_live([live("2026-12-19T08:00:00"), live("2026-12-19T09:00:00", kind="Novo"),
                        live("2026-12-10T09:00:00", "2026-12-19T09:10:00")])       # reported late: no effect on the period
    ev, since = s.merge_live(old, new, now)
    assert len(ev) == 4 and "Bled" not in set(ev.municipality) and since == pd.Timestamp("2026-12-19T07:00", tz="UTC")
    df, meta = s.live_series(ev, since, now)
    tot = df[df.series_id == "spin:live:total:live_incidents_1h"].set_index("timestamp")["value"]
    assert tot.tolist() == [1, 1, 0, 0] and "novo" in meta


def test_the_file_of_the_live_list_forgets_place_and_name_of_ill_people(tmp_path, monkeypatch):
    """Named so by the report only; also the row of that call with a corrected start."""
    import gzip
    import json

    from soca_fm.events import interventions

    (tmp_path / "files").mkdir()
    monkeypatch.setattr(s, "source_dir", lambda _: tmp_path)
    monkeypatch.setattr(s, "note_events_file", lambda *a: None)
    monkeypatch.setattr(s, "save_frame", lambda *a: None)
    monkeypatch.setattr(s, "out_path", lambda *a: tmp_path / "none")
    monkeypatch.setattr(s, "write_series_meta", lambda *a: None)
    store = tmp_path / "files" / "live_events.parquet"
    items = [live("2026-12-19T10:00:00", "2026-12-19T09:59:00", name="Odpiranje vrat"),
             live("2026-12-19T10:02:00", "2026-12-19T09:59:00", name="Odpiranje vrat"),
             live("2026-12-19T10:00:00", "2026-12-19T09:59:00", town="Bled"), live("2026-12-19T12:00:00")]

    class Answer:
        headers = {"Last-Modified": "Sat, 19 Dec 2026 13:00:00 GMT", "Date": "Sat, 19 Dec 2026 13:01:00 GMT"}
        raise_for_status = staticmethod(lambda: None)
        json = staticmethod(lambda: {"value": items})

    class Session:
        get = staticmethod(lambda *a, **k: Answer)

    def poll():
        s.run_live(Session)
        return pd.read_parquet(store).sort_values(["start", "municipality"], ignore_index=True)

    d = poll()
    assert d["lat"].notna().all() and not d["cleared"].any() and len(interventions.parse_live(store).rows) == 4
    ids = set(interventions.parse_live(store).rows["ext_id"])
    report = {"value": [row("2026-12-19T10:00:00", group=20000, sub=20600) | {"obcinaNaziv": "Kranj"},
                        row("2026-12-19T12:00:00") | {"obcinaNaziv": "Kranj"}]}
    (tmp_path / "files" / "interventions_2026.json.gz").write_bytes(gzip.compress(json.dumps(report).encode()))
    for _ in range(2):                                                                      # the list brings them again
        d = poll()
        assert d["municipality"].tolist() == ["Bled", "Kranj", "Kranj", "Kranj"]             # no row is lost
        assert d["cleared"].tolist() == [False, True, True, False]
        assert d["lat"].isna().tolist() == d["lon"].isna().tolist() == d["event"].isna().tolist() == [False, True, True, False]
        left = interventions.parse_live(store)
        assert len(left.rows) == 2 and set(left.rows["ext_id"]) < ids and left.renamed == []  # no second event without a name


def test_aggregate_leaves_the_module_tables_alone():
    before = dict(s.GROUPS), dict(s.TYPES)
    df, meta = s.aggregate([row("2025-01-01T10:00:00", group=770000, sub=770100)], 2025, dt.date(2025, 1, 1), REG)
    assert (dict(s.GROUPS), dict(s.TYPES)) == before and 770000 not in s.GROUPS
    assert "spin:si:x:incidents" in set(df.series_id)              # the unknown group, named from the rows
    df, _ = s.aggregate([row("2025-01-01T10:00:00", group=770000, sub=770100)], 2025, dt.date(2025, 1, 1), REG,
                        groups={770000: ("mine", "Mine")}, types={})
    assert "spin:si:mine:incidents" in set(df.series_id)
