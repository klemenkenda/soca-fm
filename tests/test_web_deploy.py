"""scripts/web_deploy.py: a new build comes into use, and files of old ones stay as long as a page may need them."""

import datetime as dt
import runpy
from pathlib import Path

import pytest

SCRIPT = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "web_deploy.py"))
put = SCRIPT["put"]
DAY = dt.timedelta(days=1)
START = dt.datetime(2026, 12, 1, 12, tzinfo=dt.UTC)


def build(folder: Path, name: str) -> Path:
    new = folder / f"new-{name}"
    (new / "assets").mkdir(parents=True)
    (new / "index.html").write_text(name)
    (new / "icon.svg").write_text("icon")
    (new / "assets" / f"{name}.js").write_text(name)
    (new / "assets" / "same.js").write_text("same")
    return new


def assets(live: Path) -> set[str]:
    return {p.stem for p in (live / "assets").iterdir()}


def test_old_files_go_14_days_after_their_build_went_out_of_use(tmp_path):
    live = tmp_path / "dist"
    put(build(tmp_path, "a"), live, START)
    assert put(build(tmp_path, "b"), live, START + 30 * DAY) == {"added": 1, "deleted": 0}
    # "a" was in use until day 30, so on day 40 somebody may still have it open
    put(build(tmp_path, "c"), live, START + 40 * DAY)
    assert assets(live) == {"a", "b", "c", "same"}
    put(build(tmp_path, "d"), live, START + 45 * DAY)
    assert assets(live) == {"b", "c", "d", "same"}
    assert (live / "index.html").read_text() == "d" and (live / "icon.svg").exists()
    assert not list(live.rglob("*.part"))


def test_files_from_before_the_first_use_of_the_script_stay_at_first(tmp_path):
    live = tmp_path / "dist"
    (live / "assets").mkdir(parents=True)
    (live / "assets" / "before.js").write_text("before")
    put(build(tmp_path, "a"), live, START)
    assert assets(live) == {"before", "a", "same"}
    put(build(tmp_path, "b"), live, START + 15 * DAY)
    assert assets(live) == {"a", "b", "same"}


def test_a_dry_run_and_an_incomplete_build_change_nothing(tmp_path):
    live = tmp_path / "dist"
    put(build(tmp_path, "a"), live, START)
    assert put(build(tmp_path, "b"), live, START + DAY, dry=True) == {"added": 1, "deleted": 0}
    broken = build(tmp_path, "c")
    (broken / "index.html").unlink()
    with pytest.raises(SystemExit):
        put(broken, live, START + DAY)
    assert assets(live) == {"a", "same"} and (live / "index.html").read_text() == "a"
