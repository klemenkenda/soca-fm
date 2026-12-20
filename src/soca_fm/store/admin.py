"""Roles, databases and passwords of one installation. Run on the machine that holds the database.

    python -m soca_fm.store.admin secrets      write the missing database settings to configs/secrets.env
    python -m soca_fm.store.admin compose ...  docker compose for the database container, e.g. "compose up -d"
    python -m soca_fm.store.admin bootstrap    create or update roles, databases, extensions (as superuser)
    python -m soca_fm.store.admin check        what is there: versions, extensions, revision, tables, rights

Three roles, named by the three addresses in the settings:

    SOCA_FM_DATABASE_OWNER_URL   owns the tables and runs the migrations (``alembic upgrade head``)
    SOCA_FM_DATABASE_URL         the application: reads and writes data, no DDL
    SOCA_FM_DATABASE_RO_URL      read only: Grafana, analysts

``secrets`` makes the passwords up on the machine and never prints them. ``bootstrap`` may be run
again at any time: it changes only what differs, and sets the passwords to those of the settings.
"""

from __future__ import annotations

import argparse
import logging
import os
import secrets as pysecrets
import subprocess
import sys
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from soca_fm import config

from . import grants
from .queries import system

log = logging.getLogger("soca_fm.store.admin")

DATABASE = "twin"
TEST_DATABASE = "twin_test"
OWNER_ROLE = "twin_owner"
EXTENSIONS = ("timescaledb", "postgis", "pg_trgm", "btree_gist")


def _port() -> str:
    return config.value("SOCA_FM_DB_PORT", "5432")


def _generated() -> dict[str, str]:
    """The settings ``secrets`` writes, each with a fresh password."""
    owner, app, ro = (pysecrets.token_urlsafe(24) for _ in range(3))
    at = f"@127.0.0.1:{_port()}/"
    return {
        "SOCA_FM_DB_ADMIN_PASSWORD": pysecrets.token_urlsafe(24),
        "SOCA_FM_DATABASE_OWNER_URL": f"postgresql://{OWNER_ROLE}:{owner}{at}{DATABASE}",
        "SOCA_FM_DATABASE_URL": f"postgresql://{grants.APP_ROLE}:{app}{at}{DATABASE}",
        "SOCA_FM_DATABASE_RO_URL": f"postgresql://{grants.RO_ROLE}:{ro}{at}{DATABASE}",
        "SOCA_FM_TEST_DATABASE_URL": f"postgresql://{OWNER_ROLE}:{owner}{at}{TEST_DATABASE}",
    }


def write_secrets(path: Path | None = None) -> list[str]:
    """Append the database settings that the secrets file lacks; return their names."""
    path = path or config.SECRETS_FILE
    have = config.secrets_file(path)
    new = _generated()
    if have.get("SOCA_FM_DATABASE_OWNER_URL"):  # the test database is the owner's: keep one password
        pw = conninfo_to_dict(have["SOCA_FM_DATABASE_OWNER_URL"]).get("password", "")
        new["SOCA_FM_TEST_DATABASE_URL"] = f"postgresql://{OWNER_ROLE}:{pw}@127.0.0.1:{_port()}/{TEST_DATABASE}"
    missing = {k: v for k, v in new.items() if not have.get(k)}
    if missing:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        lines = [
            "" if text.endswith("\n") or not text else "\n",
            "# --- database (python -m soca_fm.store.admin secrets)\n",
        ]
        lines += [f"{k}={v}\n" for k, v in missing.items()]
        with path.open("a", encoding="utf-8") as f:
            f.writelines(lines)
    return sorted(missing)


def compose(args: list[str]) -> int:
    """``docker compose`` for the database container, with what the compose files ask for taken from the settings.

    The secrets file itself is not handed to Docker. SOCA_FM_DB_PROFILE=<name> adds deploy/compose.<name>.yml.
    """
    deploy = config.PROJECT_ROOT / "deploy"
    files = [deploy / "compose.dev.yml"]
    profile = config.value("SOCA_FM_DB_PROFILE")
    if profile:
        files.append(deploy / f"compose.{profile}.yml")
    env = dict(os.environ, SOCA_FM_DB_ADMIN_PASSWORD=config.secret("SOCA_FM_DB_ADMIN_PASSWORD") or "")
    for name in ("SOCA_FM_DB_PORT", "SOCA_FM_DB_DATA"):
        if config.value(name):
            env[name] = config.value(name)
    cmd = ["docker", "compose", *(x for f in files for x in ("-f", str(f))), *args]
    return subprocess.run(cmd, env=env, check=False).returncode


def admin_url() -> str:
    """The superuser's address: SOCA_FM_DATABASE_ADMIN_URL, or postgres with SOCA_FM_DB_ADMIN_PASSWORD on this machine."""
    url = config.value("SOCA_FM_DATABASE_ADMIN_URL")
    if url:
        return url
    return f"postgresql://postgres:{config.secret('SOCA_FM_DB_ADMIN_PASSWORD')}@127.0.0.1:{_port()}/postgres"


def _roles() -> dict[str, str]:
    """{role: password} from the three addresses in the settings."""
    out = {}
    for name in ("SOCA_FM_DATABASE_OWNER_URL", "SOCA_FM_DATABASE_URL", "SOCA_FM_DATABASE_RO_URL"):
        info = conninfo_to_dict(config.secret(name) or "")
        if not info.get("user") or not info.get("password"):
            raise RuntimeError(f"{name} must name a user and a password")
        out[str(info["user"])] = str(info["password"])
    return out


def _in_database(url: str, database: str) -> psycopg.Connection[Any]:
    return psycopg.connect(url, dbname=database, autocommit=True, connect_timeout=10)


def bootstrap(url: str | None = None, databases: tuple[str, ...] = (DATABASE, TEST_DATABASE)) -> None:
    """Create or update the roles, the databases and their extensions. Needs a superuser."""
    url = url or admin_url()
    roles = _roles()
    owner, app, ro = roles  # in the order of _roles()
    with psycopg.connect(url, autocommit=True, connect_timeout=10) as conn:
        for role, password in roles.items():
            ident = sql.Identifier(role)
            if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role]).fetchone():
                conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(ident))
                log.info("role %s created", role)
            conn.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(ident, sql.Literal(password)))
        conn.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(sql.Identifier(ro)))
        conn.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '60s'").format(sql.Identifier(ro)))
        for database in databases:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", [database]).fetchone():
                conn.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(database), sql.Identifier(owner))
                )
                log.info("database %s created", database)
            d = sql.Identifier(database)
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(d))
            conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}").format(d, *map(sql.Identifier, (app, ro))))
            # the registry and the loader stage their rows in temporary tables (D-030)
            conn.execute(sql.SQL("GRANT TEMPORARY ON DATABASE {} TO {}").format(d, sql.Identifier(app)))
    for database in databases:
        with _in_database(url, database) as conn:
            for ext in EXTENSIONS:
                conn.execute(
                    sql.SQL("CREATE EXTENSION IF NOT EXISTS {} WITH SCHEMA public").format(sql.Identifier(ext))
                )
            log.info(
                "database %s: extensions %s",
                database,
                ", ".join(f"{k} {v}" for k, v in system.extensions(conn).items()),
            )


def check(url: str | None = None) -> dict[str, Any]:
    """What the owner sees: versions, extensions, revision, tables, and what the other two roles may read."""
    url = url or config.secret("SOCA_FM_DATABASE_OWNER_URL") or ""
    with psycopg.connect(url, connect_timeout=10) as conn:
        tables = system.tables(conn)
        rights = conn.execute(
            """SELECT r, count(*) FILTER (WHERE has_table_privilege(r, c.oid, 'SELECT')),
                      count(*) FILTER (WHERE has_table_privilege(r, c.oid, 'INSERT'))
               FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace, unnest(%s::text[]) AS r
               WHERE n.nspname = current_schema() AND c.relkind = 'r' AND c.relname = ANY (%s)
                 AND EXISTS (SELECT FROM pg_roles WHERE rolname = r)
               GROUP BY r ORDER BY r""",
            [[grants.APP_ROLE, grants.RO_ROLE], [t["name"] for t in tables]],
        ).fetchall()
        return {
            "server": system.server_version(conn),
            "database": conn.info.dbname,
            "extensions": system.extensions(conn),
            "revision": system.revision(conn),
            "tables": tables,
            "rights": {r: {"select": s, "insert": i} for r, s, i in rights},
        }


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="python -m soca_fm.store.admin", description=(__doc__ or "").split("\n")[0])
    p.add_argument("what", choices=("secrets", "compose", "bootstrap", "check"))
    args, rest = p.parse_known_args(argv)
    if args.what == "compose":
        return compose(rest)
    if rest:
        p.error(f"unexpected: {' '.join(rest)}")
    if args.what == "secrets":
        names = write_secrets()
        log.info(
            "written to %s: %s", config.SECRETS_FILE.name, ", ".join(names) if names else "nothing, all were there"
        )
    elif args.what == "bootstrap":
        bootstrap()
    else:
        info = check()
        log.info("PostgreSQL %s, database %s, revision %s", info["server"], info["database"], info["revision"])
        log.info("extensions: %s", ", ".join(f"{k} {v}" for k, v in info["extensions"].items()))
        hyper = [t["name"] for t in info["tables"] if t["hypertable"]]
        log.info("%d tables; hypertables: %s", len(info["tables"]), ", ".join(hyper) or "none")
        for role, n in info["rights"].items():
            log.info("%s may read %d and write %d of them", role, n["select"], n["insert"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
