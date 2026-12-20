import os
import shutil
import tempfile
from pathlib import Path

import pytest

# Never write into the real data directory during tests.
os.environ.setdefault("SOCA_FM_DATA_DIR", tempfile.mkdtemp(prefix="soca_fm_test_"))

# The region boundaries (Eurostat GISCO NUTS 2021, (c) EuroGeographics; the 12 regions of Slovenia only)
# are in the cache before any test asks for them: plans over "regions" must not need the network.
NUTS3 = Path(__file__).parent / "fixtures" / "NUTS_RG_20M_2021_4326_LEVL_3.geojson"


def seed_cache(cache_dir) -> None:
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    shutil.copyfile(NUTS3, Path(cache_dir) / NUTS3.name)


seed_cache(Path(os.environ["SOCA_FM_DATA_DIR"]) / "_cache")


def pytest_addoption(parser):
    parser.addoption("--network", action="store_true", help="run live API smoke tests")


def pytest_configure(config):
    config.addinivalue_line("markers", "network: live HTTP smoke test (run with --network)")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--network"):
        return
    skip = pytest.mark.skip(reason="needs --network")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)


# ------------------------------------------------------------------ database (plan 04)
class Schema:
    """A throw-away schema with all migrations applied."""

    def __init__(self, url, name, alembic_config):
        self.url, self.name, self.alembic = url, name, alembic_config

    def connect(self, **kw):
        import psycopg

        return psycopg.connect(self.url, options=f"-c search_path={self.name},public", connect_timeout=10, **kw)


@pytest.fixture
def db_schema():
    """Skips unless SOCA_FM_TEST_DATABASE_URL names a database the tests may create schemas in."""
    from pathlib import Path

    from soca_fm import config

    url = config.value("SOCA_FM_TEST_DATABASE_URL")
    if not url and os.environ.get("SOCA_FM_REQUIRE_DATABASE"):       # CI's database job: a skip would hide a failure
        pytest.fail("SOCA_FM_REQUIRE_DATABASE is set, but SOCA_FM_TEST_DATABASE_URL is not")
    if not url:
        pytest.skip("SOCA_FM_TEST_DATABASE_URL is not set")
    psycopg = pytest.importorskip("psycopg")
    pytest.importorskip("alembic")
    import secrets

    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[1]
    name = "t_" + secrets.token_hex(6)
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    cfg.attributes.update(url=url, schema=name)
    try:
        command.upgrade(cfg, "head")
        yield Schema(url, name, cfg)
    finally:
        with psycopg.connect(url, autocommit=True, connect_timeout=10) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')


@pytest.fixture
def db(db_schema):
    """A connection into a fresh schema of the test database; the schema is dropped afterwards."""
    conn = db_schema.connect()
    try:
        yield conn
    finally:
        conn.close()
