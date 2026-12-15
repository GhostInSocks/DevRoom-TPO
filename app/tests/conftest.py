"""Test setup: a real PostgreSQL and Redis (the same ones the app uses in production).

Needs two environment variables (CI sets them; locally see README):
  DEVROOM_TEST_DATABASE_URL  e.g. postgresql://devroom:devpass@localhost:5432/devroom_test
  DEVROOM_TEST_REDIS_URL     e.g. redis://localhost:6379/15
The test database is wiped: never point these at real data.
"""
import io
import os
from pathlib import Path

import psycopg
import pytest

from devroom.images import write_png

DB_URL = os.environ.get("DEVROOM_TEST_DATABASE_URL")
REDIS_URL = os.environ.get("DEVROOM_TEST_REDIS_URL", "redis://localhost:6379/15")
FIXTURES = Path(__file__).parent / "fixtures"
TABLES = "notifications, pin_reports, pin_likes, comment_votes, comments, reviews, board_pins, boards, pin_tags, tags, pins, games, follows, users"


@pytest.fixture(scope="session")
def app(tmp_path_factory):
    if not DB_URL:
        pytest.skip("DEVROOM_TEST_DATABASE_URL is not set")
    with psycopg.connect(DB_URL, autocommit=True) as conn:  # fresh schema
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    os.environ.update(
        DEVROOM_DATABASE_URL=DB_URL,
        DEVROOM_REDIS_URL=REDIS_URL,
        DEVROOM_SECRET_KEY="test-secret",
        DEVROOM_COOKIE_SECURE="false",
        DEVROOM_TRUSTED_PROXIES="0",
        DEVROOM_UPLOAD_DIR=str(tmp_path_factory.mktemp("uploads")),
    )
    from devroom import create_app
    from devroom.migrate import migrate

    migrate(DB_URL)
    application = create_app()
    application.config["TESTING"] = True
    return application


@pytest.fixture(autouse=True)
def clean(request):
    """Empty every table and Redis before each test that uses the app."""
    if "app" not in request.fixturenames:
        yield
        return
    app = request.getfixturevalue("app")
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE")
    app.extensions["redis"].flushdb()
    yield


@pytest.fixture
def sql():
    """Run SQL directly against the test database (for constraint tests)."""
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        yield conn


class Client:
    """Flask test client that behaves like the frontend: fetches the CSRF token and sends it back."""

    def __init__(self, app, ip="10.0.0.1"):
        self.c = app.test_client()
        self.ip = ip
        self.token = None

    def refresh(self):
        self.token = self.c.get("/api/me", environ_base={"REMOTE_ADDR": self.ip}).get_json()["csrf_token"]

    def _call(self, method, url, csrf=True, **kw):
        if method != "GET" and csrf:
            if self.token is None:
                self.refresh()
            kw.setdefault("headers", {})["X-CSRFToken"] = self.token
        r = self.c.open(url, method=method, environ_base={"REMOTE_ADDR": self.ip}, **kw)
        data = r.get_json(silent=True) or {}
        if "csrf_token" in data:
            self.token = data["csrf_token"]
        return r

    def get(self, url, **kw): return self._call("GET", url, **kw)
    def post(self, url, **kw): return self._call("POST", url, **kw)
    def put(self, url, **kw): return self._call("PUT", url, **kw)
    def delete(self, url, **kw): return self._call("DELETE", url, **kw)
    def patch(self, url, **kw): return self._call("PATCH", url, **kw)

    # shortcuts
    def register(self, username, password="correct-horse-1", email=None):
        r = self.post("/api/register", json={"username": username, "password": password,
                                             "email": email or f"{username.lower()}@example.com"})
        assert r.status_code == 201, r.get_json()
        return r.get_json()["user"]

    def upload(self, title="Moonlight market", category="Environments", tags="night, pixel art",
               image=None, new_game="Lantern Town", game_id=None, filename="art.png"):
        form = {"title": title, "category": category, "tags": tags,
                "image": (io.BytesIO(image if image is not None else png()), filename)}
        if game_id is not None:
            form["game_id"] = str(game_id)
        elif new_game is not None:
            form["new_game"] = new_game
        return self.post("/api/pins", data=form, content_type="multipart/form-data")


def png(w=4, h=3):
    return write_png(w, h, [bytes([200, 50, 90]) * w for _ in range(h)])


@pytest.fixture
def client(app):
    return Client(app)


@pytest.fixture
def make_client(app):
    return lambda ip="10.0.0.1": Client(app, ip)
