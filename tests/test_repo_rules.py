"""Rules of the repository that a machine can check (see CONTRIBUTING.md)."""
import importlib
import pkgutil
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "soca_fm"
PERSONAL = [
    (re.compile(r"[\w.+-]+@[\w-]+\.ijs\.si"), "an address or login at the institute"),
    (re.compile(r"[A-Za-z]:\\+Users\\"), "a path in somebody's home folder"),
    (re.compile(r"Dropbox"), "a path in somebody's Dropbox"),
]
# lines that may stay: the test's own example address
ALLOWED = {("tests/test_arso_net.py", "u@atena.ijs.si")}
OPTIONAL = {"eccodes", "cdsapi", "copernicusmarine", "ee", "xarray", "netCDF4", "dask", "shapely", "openpyxl"}


def _text_files():
    # scripts/sentinel holds that machine's own paths; they move to its settings with the new host (plan 18)
    for base in (SRC, ROOT / "scripts" / "atena", ROOT / "tests", ROOT / "configs"):
        for f in base.rglob("*"):
            if f.is_file() and f.suffix in (".py", ".csv", ".sh", ".ps1", ".js", ".html", ".toml", ".example", ".md") \
                    and "vendor" not in f.parts and f.name != "test_repo_rules.py":
                yield f


def test_nothing_personal_in_the_code():
    found = []
    for f in _text_files():
        rel = f.relative_to(ROOT).as_posix()
        for n, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for rx, what in PERSONAL:
                m = rx.search(line)
                if m and (rel, m.group(0)) not in ALLOWED:
                    found.append(f"{rel}:{n}: {what}: {m.group(0)}")
    assert not found, "settings belong in configs/secrets.env:\n" + "\n".join(found)


def test_example_settings_name_everything_the_code_reads():
    from soca_fm import config
    example = config.parse_env((ROOT / "configs" / "secrets.env.example").read_text(encoding="utf-8"))
    assert all(v == "" for v in example.values()), "the example holds names only, no values"
    rx = re.compile(r"""(?:environ\.get|getenv|get_secret|setting|value|secret)\(\s*["']([A-Z][A-Z0-9_]{3,})["']""")
    read = set()
    for f in SRC.rglob("*.py"):
        read |= set(rx.findall(f.read_text(encoding="utf-8", errors="replace")))
    read -= {"PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "COMPUTERNAME", "SYSTEMROOT", "TEMP"}
    assert not read - set(example), f"add to configs/secrets.env.example: {sorted(read - set(example))}"


def _ingest_modules():
    import soca_fm.ingest as pkg
    return sorted(m.name for m in pkgutil.iter_modules(pkg.__path__)
                  if not m.name.startswith("_") and m.name not in ("cli", "common", "geo", "bulk"))


@pytest.mark.parametrize("name", _ingest_modules())
def test_ingest_module_is_complete(name):
    try:
        mod = importlib.import_module(f"soca_fm.ingest.{name}")
    except ImportError as e:
        if (e.name or "").split(".")[0] in OPTIONAL:
            pytest.skip(f"optional dependency {e.name} is not installed")
        raise
    if not hasattr(mod, "NAME"):
        return                      # a helper, not a source
    need = ["DOMAIN", "DESCRIPTION", "AUTH", "run"]
    if not hasattr(mod, "SPEC"):                  # the old form, until its migration (plan 09)
        need.append("add_arguments")
    if getattr(mod, "DOMAIN", "") != "meta":      # a report about our own files has no publisher
        need.append("PROVENANCE")
    missing = [a for a in need if not hasattr(mod, a)]
    assert not missing, f"source {name} lacks {missing}"


def test_settings_do_not_print_secrets(monkeypatch):
    from soca_fm import config
    monkeypatch.setenv("SOCA_FM_OPS_TOKEN", "s3cret-token")
    monkeypatch.setenv("SOCA_FM_ALERT_TO", "someone@example.org")
    monkeypatch.setenv("SOCA_FM_ATENA_HOST", "")
    try:
        s = config.reload()
        assert s.ops_token == "s3cret-token" and s.peer_host == ""       # set but empty counts as set
        assert "s3cret" not in repr(s) and "example.org" not in repr(s) and "ops_token" in repr(s)
    finally:
        monkeypatch.undo()
        config.reload()


def test_secrets_file_is_read_once_and_again_when_changed(tmp_path, monkeypatch):
    import os
    from soca_fm import config
    f = tmp_path / "secrets.env"
    f.write_text("# a comment\nA_KEY = 'one'\nEMPTY=\n", encoding="utf-8")
    monkeypatch.delenv("A_KEY", raising=False)
    assert config.secret("A_KEY", path=f) == "one" and config.value("EMPTY", "d", f) == "d"
    reads = []
    real = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (reads.append(self), real(self, *a, **k))[1])
    assert config.secret("A_KEY", path=f) == "one" and not reads
    monkeypatch.undo()
    f.write_text("A_KEY=two\n", encoding="utf-8")
    os.utime(f, (2e9, 2e9))
    assert config.secret("A_KEY", path=f) == "two"
    assert config.secret("NOT_THERE", required=False, path=f) is None
    with pytest.raises(RuntimeError, match="NOT_THERE"):
        config.secret("NOT_THERE", path=f)
