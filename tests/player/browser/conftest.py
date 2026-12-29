"""Browser tests of the web pages (music player plan §7.3; slice P3).

The real player (API and built pages) runs on a real PostgreSQL with the sample catalog, as
`verimu_reader`, twice: once as in production (internal view not allowed) and once as for
testers. Playwright drives Chromium at desktop and phone sizes.
"""

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn

from tests.catalog.db.conftest import admin_url, create_catalog_db  # noqa: F401
from tests.player.db.sample import load
from verimu.catalog import db
from verimu.player.app import WEB, create_app, make_engine

pytestmark = [pytest.mark.db, pytest.mark.browser]

DESKTOP = {"width": 1280, "height": 900}
PHONE = {"width": 390, "height": 844}


def pytest_collection_modifyitems(items):
    if not (WEB / "index.html").is_file():
        skip = pytest.mark.skip(reason="pages not built: npm run build in web/player")
        here = Path(__file__).parent
        for item in items:
            if item.path.is_relative_to(here):
                item.add_marker(skip)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _serve(app) -> Iterator[str]:
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)


@pytest.fixture(scope="session")
def sample_db(admin_url):  # noqa: F811
    urls = create_catalog_db(admin_url, "verimu_player_web")
    owner = db.make_engine(urls["owner"])
    with owner.begin() as conn:
        ids = load(conn)
    owner.dispose()
    engine = make_engine(urls["reader"])
    yield engine, ids
    engine.dispose()


@pytest.fixture(scope="session")
def ids(sample_db) -> dict[str, int]:
    return sample_db[1]


@pytest.fixture(scope="session")
def public_url(sample_db) -> Iterator[str]:
    """As in production: the internal view is not allowed."""
    yield from _serve(create_app(sample_db[0], internal_allowed=False))


@pytest.fixture(scope="session")
def tester_url(sample_db) -> Iterator[str]:
    """As on the home-network server for testers: the internal view is allowed."""
    yield from _serve(create_app(sample_db[0], internal_allowed=True))


@pytest.fixture(params=["desktop", "phone"])
def size(request) -> str:
    return request.param


@pytest.fixture
def page(browser, size):
    """A fresh browser context (no remembered settings) at desktop or phone size."""
    ctx = browser.new_context(viewport=DESKTOP if size == "desktop" else PHONE,
                              is_mobile=size == "phone", has_touch=size == "phone")
    p = ctx.new_page()
    errors: list[str] = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.errors = errors
    yield p
    ctx.close()
    assert not errors, f"page errors: {errors}"
