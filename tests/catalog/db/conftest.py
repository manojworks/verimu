"""Database fixtures: a PostgreSQL 19 container with the catalog roles and migrations applied.

Each test runs inside a transaction that is rolled back, so append-only tables never need
cleaning. Tests that expect an error use `rejected()`, which wraps the statement in a
savepoint so the test's transaction stays usable.
"""

import itertools
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import URL, Connection, Engine, create_engine, exc, make_url, text

from verimu.catalog import db

ROOT = Path(__file__).resolve().parents[3]
OWNER_PASSWORD = "owner-test"
APP_PASSWORD = "app-test"
READER_PASSWORD = "player-test"

def _docker_available() -> bool:
    try:
        import docker

        docker.from_env().ping()
        return True
    except Exception:
        return False


@pytest.fixture(scope="session")
def admin_url() -> Iterator[URL]:
    """A PostgreSQL 19 container with the catalog roles created. Yields the superuser URL."""
    if not _docker_available():
        pytest.skip("Docker is not running: database tests need a PostgreSQL container.")
    # The Ryuk reaper container mounts the Docker socket, which Docker Desktop on macOS
    # refuses for the per-user socket path. The container below is stopped by its context
    # manager, so the reaper is not needed.
    os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer(os.environ.get("VERIMU_TEST_PG_IMAGE", "postgres:19-alpine"),
                           driver="psycopg") as pg:
        url = make_url(pg.get_connection_url())
        roles_sql = (ROOT / "deploy" / "sql" / "roles.sql").read_text()
        roles_sql = roles_sql.replace(":'owner_password'", f"'{OWNER_PASSWORD}'")
        roles_sql = roles_sql.replace(":'app_password'", f"'{APP_PASSWORD}'")
        reader_sql = (ROOT / "deploy" / "sql" / "reader_role.sql").read_text()
        reader_sql = reader_sql.replace(":'reader_password'", f"'{READER_PASSWORD}'")
        admin = create_engine(url, isolation_level="AUTOCOMMIT")
        with admin.connect() as conn:
            conn.connection.driver_connection.execute(roles_sql)
            conn.connection.driver_connection.execute(reader_sql)
        admin.dispose()
        yield url


def create_catalog_db(admin_url: URL, name: str) -> dict[str, str]:
    """Create a catalog database, migrate it, and return its owner and app URLs."""
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.exec_driver_sql(f"CREATE DATABASE {name} OWNER verimu_owner")
    admin.dispose()
    base = admin_url.set(database=name)
    urls = {
        "owner": base.set(username="verimu_owner", password=OWNER_PASSWORD)
        .render_as_string(hide_password=False),
        "app": base.set(username="verimu_app", password=APP_PASSWORD)
        .render_as_string(hide_password=False),
        "reader": base.set(username="verimu_reader", password=READER_PASSWORD)
        .render_as_string(hide_password=False),
    }
    db.upgrade(urls["owner"])
    return urls


@pytest.fixture(scope="session")
def catalog_urls(admin_url) -> dict[str, str]:
    """The shared catalog database. Tests on it must roll back what they write."""
    return create_catalog_db(admin_url, "verimu_catalog")


_fresh_counter = itertools.count(1)


@pytest.fixture
def fresh_catalog(admin_url) -> Iterator[Engine]:
    """A new, empty catalog database for tests whose stages commit (as the app role)."""
    urls = create_catalog_db(admin_url, f"verimu_catalog_{next(_fresh_counter)}")
    engine = db.make_engine(urls["app"])
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def owner_engine(catalog_urls) -> Iterator[Engine]:
    engine = db.make_engine(catalog_urls["owner"])
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_engine(catalog_urls) -> Iterator[Engine]:
    engine = db.make_engine(catalog_urls["app"])
    yield engine
    engine.dispose()


def _rolled_back(engine: Engine) -> Iterator[Connection]:
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            yield conn
        finally:
            trans.rollback()


@pytest.fixture
def app_conn(app_engine) -> Iterator[Connection]:
    yield from _rolled_back(app_engine)


@pytest.fixture
def owner_conn(owner_engine) -> Iterator[Connection]:
    yield from _rolled_back(owner_engine)


@contextmanager
def _rejected(conn: Connection, match: str) -> Iterator[None]:
    with pytest.raises(exc.DBAPIError) as info, conn.begin_nested():
        yield
    assert match in str(info.value.orig), str(info.value.orig)


@pytest.fixture
def rejected():
    """`with rejected(conn, "message part"): ...` asserts the block fails with that message.

    The block runs in a savepoint, so the test's transaction stays usable afterwards.
    """
    return _rejected


@pytest.fixture
def sql():
    """`sql(conn, "SELECT ...", name=value)` runs a textual statement."""
    return lambda conn, statement, **params: conn.execute(text(statement), params)


SOURCE_PASSWORD = "reader-test"


def create_source_db(admin_url: URL, name: str, setup_sql: str) -> str:
    """A source database read through a read-only account, like the real one. Returns its URL."""
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.exec_driver_sql(f"CREATE DATABASE {name}")
        conn.exec_driver_sql(
            "DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'source_reader') "
            f"THEN CREATE ROLE source_reader LOGIN PASSWORD '{SOURCE_PASSWORD}'; END IF; END $$")
    admin.dispose()
    owner = create_engine(admin_url.set(database=name), isolation_level="AUTOCOMMIT")
    with owner.connect() as conn:
        conn.connection.driver_connection.execute(setup_sql)
        conn.exec_driver_sql("GRANT SELECT ON ALL TABLES IN SCHEMA public TO source_reader")
    owner.dispose()
    return admin_url.set(database=name, username="source_reader",
                         password=SOURCE_PASSWORD).render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def seed_source_url(admin_url) -> str:
    """The source database of seed_data.py, created once."""
    from .seed_data import SOURCE_SQL

    return create_source_db(admin_url, "verimu_source_seed", SOURCE_SQL)
