"""radioaktivnost on the connector contract: the plan names the files on disk, the open years are the right ones."""
import datetime as dt
import json
from pathlib import Path

from soca_fm.ingest import cli, common, radioaktivnost
from soca_fm.ingest.contract import Options

LISTING = Path(__file__).parent / "fixtures" / "raw_listing" / "radioaktivnost.txt"
LISTED_ON = dt.date(2026, 12, 20)


def _listing_files() -> set[str]:
    return {x.removesuffix(".parquet") for x in LISTING.read_text(encoding="utf-8").splitlines() if x.endswith(".parquet")}


def _cache(tmp_path, monkeypatch, ids):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    d = tmp_path / "radioaktivnost"
    d.mkdir()
    (d / "series.jsonl").write_text("\n".join(
        json.dumps({"series_id": f"radioaktivnost:{i}:{v}", "variable": v, "station_id": str(i)})
        for i in ids for v in ("DoseRate", "PrecipSum")) + "\n", encoding="utf-8")


def test_the_plan_names_every_file_on_disk(tmp_path, monkeypatch):
    files = _listing_files()
    _cache(tmp_path, monkeypatch, sorted({int(f.split("_")[0]) for f in files}))
    opts = Options(today=LISTED_ON)
    names = [c.name for c in radioaktivnost.plan("archive", opts)]
    assert len(set(names)) == len(names)
    assert not files - set(names)
    assert names[0].endswith("_2026") and names[-1].endswith("_2004")      # newest year first


def test_without_a_run_before_nothing_is_planned(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    assert radioaktivnost.plan("archive", Options(today=LISTED_ON)) == []


def test_open_years(tmp_path, monkeypatch):
    _cache(tmp_path, monkeypatch, [7])

    def opens(today):
        return [c.start.year for c in radioaktivnost.plan("archive", Options(today=today)) if c.open]

    assert opens(dt.date(2026, 12, 20)) == [2026]
    assert opens(dt.date(2027, 1, 7)) == [2027, 2026]           # the old year stays open until 8 January
    assert opens(dt.date(2027, 1, 8)) == [2027]


def test_old_commands_mean_what_they_meant():
    products, opts = cli.parse_command(radioaktivnost, ["--latest"])
    assert products == ["latest"]
    products, opts = cli.parse_command(radioaktivnost, ["--start", "2020-01-01", "--force"])
    assert products == ["archive"] and opts.start == dt.date(2020, 1, 1) and opts.force


def test_dry_run_names_what_is_left(tmp_path, monkeypatch):
    _cache(tmp_path, monkeypatch, [7])
    (tmp_path / "radioaktivnost" / "7_2025.parquet").write_bytes(b"")
    names = radioaktivnost.run("archive", Options(today=LISTED_ON, dry_run=True, start=dt.date(2025, 1, 1)))
    assert names == ["7_2026"]                                   # 2025 is closed and on disk; 2026 is not there yet
    assert radioaktivnost.run("latest", Options(dry_run=True)) == []


def test_years_before_the_station_are_marked_and_an_unknown_start_is_not(tmp_path, monkeypatch):
    """The shared runner marks a closed year without values; a station whose first year is not known is
    asked again and nothing is marked for it."""
    import pandas as pd

    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "PROVENANCE_DIR", tmp_path / "prov")
    stations = [{"id": 1, "name": "A", "lat": 46.0, "lon": 14.5, "cols": ["DoseRate"]},
                {"id": 2, "name": "B", "lat": 46.1, "lon": 14.6, "cols": ["DoseRate"]}]
    frame = pd.DataFrame({"series_id": ["radioaktivnost:1:DoseRate"],
                          "timestamp": [pd.Timestamp("2025-06-01", tz="UTC")], "value": [0.1]})

    class Site:
        def stations(self):
            return [dict(s) for s in stations]

        def first_year(self, s):
            return 2025 if s["id"] == 1 else None

        def values(self, s, a, b):
            return [a.year]

    monkeypatch.setattr(radioaktivnost, "Site", Site)
    monkeypatch.setattr(radioaktivnost, "parse", lambda rows, s: frame if rows == [2025] else frame.iloc[:0])
    opts = Options(today=dt.date(2026, 12, 20), start=dt.date(2024, 1, 1), end=dt.date(2025, 12, 31))
    written = radioaktivnost.run("archive", opts)
    d = tmp_path / "radioaktivnost"
    marked = sorted(x.name for x in (d / "_empty").iterdir())
    assert len(written) == 1 and written[0].startswith("1_") and written[0].endswith("2025")
    assert len(marked) == 1 and marked[0].startswith("1_") and marked[0].endswith("2024")
