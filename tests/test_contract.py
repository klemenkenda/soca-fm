"""The connector contract (plan 09 B), held for every source.

* every connector has a ``SPEC``; the few still on the old form are named in ``NOT_MIGRATED``, which
  only ever shrinks;
* ``plan()`` gives unique chunk names, and a dry run names exactly the chunks the plan leaves to do;
* the names ``plan()`` gives are the names on disk on sentinel (``tests/fixtures/raw_listing``):
  a changed name would download a provider's whole archive again;
* nothing writes under ``raw/`` except through ``save_frame`` / ``save_raw`` / the poller.
"""
import ast
import datetime as dt
import inspect
import json
import re
from pathlib import Path

import pytest

from soca_fm.ingest import cli, common
from soca_fm.ingest.contract import MODES, Connector, Options, default_options

ROOT = Path(__file__).resolve().parents[1]
INGEST = ROOT / "src" / "soca_fm" / "ingest"
LISTING = ROOT / "tests" / "fixtures" / "raw_listing"
LISTED_ON = dt.date(2026, 12, 20)

MODS = cli.discover()
TOOLS = {n for n, m in MODS.items() if m.DOMAIN == "meta"}          # bulk, inventory, provenance: not connectors
CONNECTORS = sorted(set(MODS) - TOOLS)

MIGRATED = [n for n in CONNECTORS if hasattr(MODS[n], "SPEC")]
NOT_MIGRATED = [n for n in CONNECTORS if n not in MIGRATED]         # on the old form: NAME / add_arguments / run(args)

# tests/fixtures/contract/<source>.json, written with each migration:
#   "commands"  the commands that built the archive on sentinel (bulk profiles, services): their plans
#               together must name every file in the listing
#   "legacy"    [[regex, reason], ...] names on disk that no plan gives any more
#   "skip"      a reason, when the names on disk cannot be planned without the provider (then nothing is compared)
CASES = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in sorted((ROOT / "tests" / "fixtures" / "contract").glob("*.json"))}


@pytest.mark.xfail(bool(NOT_MIGRATED), reason=f"plan 09 D is under way; left: {', '.join(NOT_MIGRATED)}", strict=True)
def test_every_connector_is_on_the_contract():
    assert not NOT_MIGRATED


@pytest.mark.parametrize("name", MIGRATED)
def test_spec(name):
    m = MODS[name]
    spec = m.SPEC
    assert isinstance(spec, Connector)
    assert (spec.name, spec.domain, spec.title, spec.auth) == (m.NAME, m.DOMAIN, m.DESCRIPTION, m.AUTH)
    assert spec.provenance is m.PROVENANCE and spec.provenance.get("publisher")
    assert list(inspect.signature(m.run).parameters)[:2] == ["product", "opts"]
    assert not hasattr(m, "add_arguments") and not hasattr(m, "progress"), "the old form is removed, not kept beside"
    for p in spec.products:
        assert p.mode in MODES
        if p.mode in ("poll", "periodic") and p.every is not None:
            assert p.every >= dt.timedelta(minutes=1)
        if p.mode != "poll" and p.chunked:
            assert hasattr(m, "plan"), f"{name}: product {p.name} is chunked but the module has no plan()"
    flags = [o.flag for o in spec.options] + [a.flag for a in spec.aliases]
    assert len(set(flags)) == len(flags), "an alias repeats an option"
    common_flags = {"--start", "--end", "--only", "--force", "--once", "--dry-run", "--repeat-minutes"}
    assert not common_flags & set(flags), "the common arguments are not declared again"
    cli.parse_command(m, [])            # the parser builds and the defaults are valid


def _chunked(m, offline_only=True):
    return [p for p in m.SPEC.products if p.mode != "poll" and p.chunked
            and not (offline_only and p.plan_needs_network)]


@pytest.mark.parametrize("name", MIGRATED)
def test_plan_and_dry_run_agree(name, tmp_path, monkeypatch):
    """With an empty archive a dry run returns every planned name, without the network."""
    m = MODS[name]
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    import requests
    monkeypatch.setattr(requests.Session, "request", lambda *a, **k: pytest.fail("a dry run must not use the network"))
    for p in _chunked(m):
        opts = default_options(m.SPEC, today=LISTED_ON, dry_run=True)
        names = [c.name for c in m.plan(p.name, opts)]
        assert len(set(names)) == len(names), f"{name} {p.name}: chunk names are not unique"
        for n in names:
            assert common.out_path(name, n).name.split(".")[0] == n.split(".")[0] or \
                common.out_path(name, n).stem == n, f"{n}: the name is changed when written"
        assert m.run(p.name, opts) == names
    assert not any(tmp_path.rglob("*.parquet")), "a dry run wrote something"


def _listing(name: str) -> tuple[set[str], set[str]]:
    """(chunk names of the files on disk, chunk names marked empty)."""
    f = LISTING / f"{name}.txt"
    files, empty = set(), set()
    for line in f.read_text(encoding="utf-8").splitlines() if f.exists() else []:
        if line.startswith("_empty/"):
            empty.add(line[len("_empty/"):])
        elif line.endswith((".parquet", ".csv.gz")):
            files.add(re.sub(r"\.(parquet|csv\.gz)$", "", line))
    return files, empty


def test_every_migrated_connector_has_a_case():
    missing = [n for n in MIGRATED if n not in CASES]
    assert not missing, f"add tests/fixtures/contract/<source>.json for: {missing}"


def _put_listing(name: str, root: Path) -> tuple[set[str], set[str]]:
    """The archive of sentinel as empty files under ``root``: (chunk names on disk, names marked empty)."""
    files, empty = _listing(name)
    d = root / name
    (d / "_empty").mkdir(parents=True, exist_ok=True)
    suffix = common.out_path(name, "x").name[1:]
    for n in files:
        (d / (n + suffix)).touch()
    for n in empty:
        (d / "_empty" / n).touch()
    return files, empty


@pytest.mark.parametrize("name", [n for n in MIGRATED if n in CASES])
def test_plan_names_are_the_names_on_disk(name, tmp_path, monkeypatch):
    """Planned as of the day of the listing, with the listed files in place: every file on disk is
    named by a plan, and a dry run does not want to fetch any of them again."""
    import requests
    m, case = MODS[name], CASES[name]
    if case.get("skip"):
        pytest.skip(case["skip"])
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(common, "CACHE_DIR", tmp_path / "_cache")
    from conftest import seed_cache
    seed_cache(tmp_path / "_cache")
    monkeypatch.setattr(requests.Session, "request", lambda *a, **k: pytest.fail("planning must not use the network"))
    files, empty = _put_listing(name, tmp_path)
    planned: set[str] = set()
    again: set[str] = set()
    for command in case["commands"]:
        parts = command.split()
        assert parts[0] == name
        products, opts = cli.parse_command(m, parts[1:])
        opts.today, opts.dry_run = LISTED_ON, True
        for p in products:
            prod = m.SPEC.product(p)
            if prod.mode == "poll" or not prod.chunked or prod.plan_needs_network:
                continue
            planned |= {c.name for c in m.plan(p, opts)}
            again |= set(m.run(p, opts) or [])
    legacy = [re.compile(rx) for rx, _why in case.get("legacy", [])]
    unknown = sorted(n for n in files | empty if n not in planned and not any(rx.search(n) for rx in legacy))
    assert not unknown, (f"{name}: {len(unknown)} files on disk that the plan does not name (a renamed chunk is "
                         f"downloaded again): {unknown[:8]}")
    explained = {n for n in files if any(rx.search(n) for rx in legacy)}
    assert len(explained) <= max(3, 0.5 * len(files)), "'legacy' explains most of the archive: plan it instead"
    refetched = sorted(again & (files | empty))
    assert not refetched, f"{name}: a run would fetch again what is on disk: {refetched[:8]}"


def _known_commands() -> list[str]:
    """Every ingest command the scheduler and the bulk profiles start today."""
    from soca_fm.ingest.bulk import PROFILES
    from soca_fm.jobs import services
    cmds = [c for lanes in PROFILES.values() for cs in lanes.values() for c in cs]
    cmds += [s.command for s in services.SERVICES if s.args.startswith("soca_fm.ingest ")]
    cmds += [c for cs in services.EXTRA_DOWNLOADS.values() for c in cs]
    return sorted({" ".join(c.split()) for c in cmds})


@pytest.mark.parametrize("command", [c for c in _known_commands() if c.split()[0] in MIGRATED])
def test_commands_in_use_still_parse(command):
    """The old spellings in services.py and bulk.py keep working until the scheduler reads SPEC (plan 09 F)."""
    name, *args = command.split()
    products, opts = cli.parse_command(MODS[name], args)
    assert products


# ------------------------------------------------------------------ nothing writes around the helpers
HELPERS = cli.HELPERS | {"__init__", "__main__"}
WRITERS = {"write_text", "write_bytes", "to_parquet", "to_csv", "to_netcdf", "to_file"}
# (module, function, call) that write a file themselves today. Station tables, caches, state files and
# downloaded archives outside the tidy tables; the staged polls of the pollers until they move to
# poller.Poller. Nothing may be added without a reason; entries go as modules are migrated.
ALLOWED_WRITES = {
    ("_arso_net", "_locked", "open:a+b"), ("_arso_net", "_save_state", "write_text"),
    ("_eumetsat_auth", "_save", "write_text"),
    ("arso_hydro", "_station_table", "to_csv"),
    ("arso_live", "_snapshot", "to_parquet"),
    ("arso_meteo", "stations", "write_text"),
    ("arso_potresi", "run", "to_csv"),
    ("atena", "fetch", "open:a"), ("atena", "fetch", "open:wb"), ("atena", "run_bundle2014", "to_csv"),
    ("atena", "run_goriva", "to_csv"),
    ("bulk", "run", "open:w"),
    ("ecmwf_opendata", "process_run", "write_bytes"),
    ("eea_aq", "run", "to_csv"),
    ("eobs", "download", "open:wb"),
    ("inventory", "run", "to_parquet"), ("inventory", "run", "write_text"),
    ("lightning", "save_month", "to_csv"),
    ("nap", "poll_once", "to_parquet"),
    ("nib_buoy", "_ca_bundle", "write_text"),
    ("provenance", "backfill", "write_text"), ("provenance", "check_links", "write_text"),
    ("provenance", "run", "write_text"),
    ("published", "download", "open:wb"), ("published", "write_dataset_record", "write_text"),
    ("radioaktivnost", "poll_latest", "to_parquet"),
    ("seismic_emsc", "run", "to_csv"),
    ("sensor_community", "sensors", "write_text"),
    ("sos112", "run_live", "to_parquet"),
    ("static_layers", "run", "open:wb"),
    ("sunseed", "run", "to_csv"),
}


def _writes(path: Path) -> set[tuple[str, str, str]]:
    found = set()
    for fn in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for n in ast.walk(fn):
            if not isinstance(n, ast.Call):
                continue
            attr = isinstance(n.func, ast.Attribute)
            call = n.func.attr if attr else getattr(n.func, "id", "")
            if call == "to_csv" and not n.args and not any(k.arg == "path_or_buf" for k in n.keywords):
                continue                                  # no target: it returns the text
            if call in WRITERS:
                found.add((path.stem, fn.name, call))
            elif call == "open":
                mode = next((a.value for a in (n.args[:1] if attr else n.args[1:2]) if isinstance(a, ast.Constant)), None)
                mode = next((k.value.value for k in n.keywords if k.arg == "mode" and isinstance(k.value, ast.Constant)),
                            mode)
                if isinstance(mode, str) and len(mode) <= 3 and any(c in mode for c in "wax+"):
                    found.add((path.stem, fn.name, f"open:{mode}"))
    return found


def test_no_new_writes_around_the_helpers():
    found = set()
    for f in sorted(INGEST.glob("*.py")):
        if f.stem not in HELPERS:
            found |= _writes(f)
    new = sorted(found - ALLOWED_WRITES)
    assert not new, ("files are written through common.save_frame / save_raw (atomic, with a provenance record); "
                     f"new direct writes: {new}")
    gone = sorted(ALLOWED_WRITES - found)
    if not NOT_MIGRATED:              # while connectors are being migrated the list may be ahead of the code
        assert not gone, f"no longer written directly: remove from ALLOWED_WRITES: {gone}"


# ------------------------------------------------------------------ the command line
def test_import_error_of_the_asked_source_is_an_error(monkeypatch, tmp_path):
    import soca_fm.ingest as pkg
    (tmp_path / "broken_src.py").write_text("import module_that_does_not_exist\n", encoding="utf-8")
    monkeypatch.setattr(pkg, "__path__", list(pkg.__path__) + [str(tmp_path)])
    with pytest.raises(ModuleNotFoundError):
        cli.main(["broken_src"])
    errors: dict = {}
    mods = cli.discover(errors)                     # the others still load; the broken one is reported
    assert "broken_src" in errors and "sistat" in mods


def test_only_the_asked_source_is_imported(monkeypatch):
    seen = []
    real = cli.importlib.import_module
    monkeypatch.setattr(cli.importlib, "import_module", lambda n, *a: (seen.append(n), real(n, *a))[1])
    monkeypatch.setattr(MODS["sistat"], "run", lambda product, opts: None)
    assert cli.main(["sistat"]) == 0
    assert [n for n in seen if n.startswith("soca_fm.ingest.")] == ["soca_fm.ingest.sistat"]


def test_old_spellings_still_work():
    m = MODS["energy_charts"]
    products, opts = cli.parse_command(m, ["--kinds", "price,cbpf", "--start", "2024-01-01", "--chunk-days=10"])
    assert products == ["archive"] and opts.only == ("price", "cbpf") and opts.chunk_days == 10
    assert opts.start == dt.date(2024, 1, 1) and opts.end is None and not opts.force
    products, opts = cli.parse_command(MODS["sistat"], ["tables", "--tables", "05L1018S", "--force"])
    assert products == ["tables"] and opts.only == ("05L1018S",) and opts.force
    with pytest.raises(SystemExit):
        cli.parse_command(m, ["nosuchproduct"])


def test_rewrite_aliases():
    from soca_fm.ingest.contract import Alias, Product
    spec = Connector(name="x", domain="meteo", title="t", products=[
        Product("archive", mode="backfill"), Product("recent", mode="periodic"),
        Product("live", mode="poll", every=dt.timedelta(minutes=5))],
        aliases=[Alias("--from-year", to="start", year=True), Alias("--to-year", to="end", year=True),
                 Alias("--mode", to="product"), Alias("--latest", to="product", value="recent", takes_value=False),
                 Alias("--loop", to="none", takes_value=False), Alias("--loop-minutes", to="every"),
                 Alias("--what", to="product", map={"hist": "archive"}), Alias("--feeds", to="only"),
                 Alias("--refetch", to="--force", takes_value=False)])
    assert cli.rewrite(spec, ["--from-year", "2015", "--to-year=2016"]) == ["--start", "2015-01-01", "--end", "2016-12-31"]
    assert cli.rewrite(spec, ["--mode", "recent", "--loop"]) == ["recent"]
    assert cli.rewrite(spec, ["--latest", "--feeds", "a,b"]) == ["recent", "--only", "a,b"]
    assert cli.rewrite(spec, ["--what", "hist,live", "--loop-minutes", "15", "--refetch"]) == \
        ["archive,live", "--every-minutes", "15", "--force"]
    assert cli.rewrite(spec, ["archive", "--force"]) == ["archive", "--force"]


def test_progress_of(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    done, total, still_open = cli.progress_of("sistat --tables 05L1018S,05J1031S")
    assert (done, total, still_open) == (0, 2, 0)
    common.mark_empty("sistat", "05L1018S")
    assert cli.progress_of("sistat --tables 05L1018S,05J1031S")[:2] == (1, 2)
    d, t, o = cli.progress_of("energy_charts --kinds price --start 2026-11-01")
    assert t >= 1 and o == 1 and d == 0
    assert cli.progress_of("inventory") is None


def test_progress_never_asks_the_provider(monkeypatch):
    m = MODS["eea_aq"]
    monkeypatch.setattr(m, "plan", lambda *a: pytest.fail("a plan that needs the network was made for progress"))
    assert cli.progress_of("eea_aq --datasets 1") is None
