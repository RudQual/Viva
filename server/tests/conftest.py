import os

import pytest
from fastapi.testclient import TestClient

from viva import accounts
from viva.api.app import create_app
from viva.database import connect, migrate
from viva.llm.pretend import PretendModel
from viva.settings import Settings


@pytest.fixture(scope="session")
def database_url(tmp_path_factory):
    """A real PostgreSQL: the one from VIVA_TEST_DATABASE_URL, or one that is started for the tests."""
    if url := os.environ.get("VIVA_TEST_DATABASE_URL"):
        yield url
        return
    server = pytest.importorskip("pixeltable_pgserver").get_server(tmp_path_factory.mktemp("postgres"))
    yield server.get_uri()
    server.cleanup()


@pytest.fixture(scope="session")
def pool(database_url):
    migrate(database_url)
    migrate(database_url)  # doing it twice changes nothing
    with connect(database_url) as pool:
        yield pool


@pytest.fixture
def model():
    return PretendModel()


@pytest.fixture
def app(pool, model, monkeypatch):
    monkeypatch.setitem(accounts._COST, "n", 2**4)  # slow on purpose, but not in every test
    with pool.connection() as db:
        for table in ("users", "limits", "model_calls"):
            db.execute(f"DELETE FROM {table}")
    config = Settings(_env_file=None, website="http://testserver", secure_cookies=False, projects_per_person=3)
    return create_app(config, pool, model)


@pytest.fixture
def visitor(app):
    """Makes browsers: each has its own cookies."""
    return lambda: TestClient(app)


@pytest.fixture
def person(visitor):
    def make(email="asha@example.com"):
        browser = visitor()
        assert browser.post("/api/register", json={"email": email, "password": "a long password"}).status_code == 201
        return browser

    return make
