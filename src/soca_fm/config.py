"""Settings of this installation, read in one place.

A setting comes from the environment or, if it is not there, from ``configs/secrets.env`` (a file of
``NAME=value`` lines that is never committed; ``configs/secrets.env.example`` lists the names). A
variable that is set but empty counts as set: ``SOCA_FM_ATENA_HOST=`` means "no such machine".

Nothing here names a person, a machine or a path: what an installation needs is in its own settings.

    from soca_fm.config import get_settings, value, secret
    get_settings().data_dir
    value("SOCA_FM_SITE_URL")
    secret("ENTSOE_TOKEN")              # raises with an explanation if it is missing

Standard library only, and no import of the rest of the package: ``ingest`` and ``jobs`` import it.
"""
from __future__ import annotations

import dataclasses
import os
import threading
from pathlib import Path
from typing import Dict, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SECRETS_FILE = PROJECT_ROOT / "configs" / "secrets.env"

_lock = threading.Lock()
_files: Dict[str, Tuple[int, int, Dict[str, str]]] = {}        # secrets file -> (mtime_ns, size, its values)
_settings: Optional["Settings"] = None


def parse_env(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def secrets_file(path: Optional[Path] = None) -> Dict[str, str]:
    """The values in the secrets file. The file is read again only when it has changed."""
    path = Path(path) if path is not None else SECRETS_FILE
    try:
        st = path.stat()
    except OSError:
        return {}
    key = str(path)
    hit = _files.get(key)
    if hit is None or hit[:2] != (st.st_mtime_ns, st.st_size):
        try:
            hit = (st.st_mtime_ns, st.st_size, parse_env(path.read_text(encoding="utf-8")))
        except OSError:
            return hit[2] if hit else {}
        with _lock:
            _files[key] = hit
    return hit[2]


def value(name: str, default: str = "", path: Optional[Path] = None) -> str:
    """A setting: the environment (also when empty), else the secrets file, else the default."""
    if name in os.environ:
        return os.environ[name]
    return secrets_file(path).get(name) or default


def secret(name: str, required: bool = True, path: Optional[Path] = None) -> Optional[str]:
    """A credential; a missing one raises with what to do about it, unless ``required`` is False."""
    val = os.environ.get(name) or secrets_file(path).get(name)
    if required and not val:
        raise RuntimeError(
            f"Missing credential {name!r}. Set it as an environment variable or "
            f"add '{name}=...' to {path or SECRETS_FILE} (see configs/secrets.env.example)."
        )
    return val or None


@dataclasses.dataclass(frozen=True)
class Settings:
    data_dir: Path
    role: str                   # "sentinel" (collects, serves the site) or "atena" (backup collector)
    site_url: str               # the public site; empty: what needs it is off
    peer_host: str              # user@host of the other machine, for ssh; empty: no fallback, no off-site copy
    ssh_program: str
    backup_dir: str             # where jobs.backup copies to; empty: no backup (reported as a failure)
    ops_token: str = dataclasses.field(repr=False, default="")
    ops_networks: str = ""
    alert_to: str = dataclasses.field(repr=False, default="")
    smtp_host: str = ""
    database_url: str = dataclasses.field(repr=False, default="")
    no_compact: bool = False

    def __repr__(self) -> str:      # nothing that should not end up in a log
        shown = {f.name: getattr(self, f.name) for f in dataclasses.fields(self) if f.repr}
        hidden = [f.name for f in dataclasses.fields(self) if not f.repr and getattr(self, f.name)]
        return "Settings(" + ", ".join(f"{k}={v!r}" for k, v in shown.items()) + (
            ", set: " + ", ".join(hidden) if hidden else "") + ")"


def _read() -> Settings:
    return Settings(
        data_dir=Path(os.environ.get("SOCA_FM_DATA_DIR") or PROJECT_ROOT / "data"),
        role=value("SOCA_FM_ROLE", "sentinel"),
        site_url=value("SOCA_FM_SITE_URL").rstrip("/"),
        peer_host=value("SOCA_FM_ATENA_HOST"),
        ssh_program=value("SOCA_FM_SSH", "ssh"),
        backup_dir=value("SOCA_FM_BACKUP_DIR"),
        ops_token=value("SOCA_FM_OPS_TOKEN"),
        ops_networks=value("SOCA_FM_OPS_NETWORKS"),
        alert_to=value("SOCA_FM_ALERT_TO"),
        smtp_host=value("SOCA_FM_SMTP"),
        database_url=value("SOCA_FM_DATABASE_URL"),
        no_compact=value("SOCA_FM_NO_COMPACT") not in ("", "0", "false", "no"),
    )


def get_settings() -> Settings:
    """The settings as they were when first asked for (a long-running process keeps its own)."""
    global _settings
    if _settings is None:
        _settings = _read()
    return _settings


def reload() -> Settings:
    """Read everything again (tests; after the secrets file was edited)."""
    global _settings
    _files.clear()
    _settings = _read()
    return _settings
