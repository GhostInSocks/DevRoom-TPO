"""Registration, login, sessions in Redis, CSRF and rate limiting."""
from devroom.migrate import migrate
from conftest import DB_URL


def test_migrations_are_idempotent(app):
    assert migrate(DB_URL) == []  # everything already applied by the fixture


def test_healthz(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.get_json()["status"] == "ok"


def test_register_logs_in_and_me(client):
    user = client.register("Nika_dev")
    assert user["username"] == "Nika_dev"
    assert client.get("/api/me").get_json()["user"]["username"] == "Nika_dev"


def test_register_validation(client):
    r = client.post("/api/register", json={"username": "ab", "email": "nope", "password": "short"})
    assert r.status_code == 400
    assert set(r.get_json()["fields"]) == {"username", "email", "password"}


def test_password_needs_10_characters(client):
    r = client.post("/api/register", json={"username": "player1", "email": "p@x.si", "password": "123456789"})
    assert r.status_code == 400 and "password" in r.get_json()["fields"]


def test_duplicate_username_is_case_insensitive(make_client):
    make_client().register("Pixel")
    r = make_client().post("/api/register", json={"username": "PIXEL", "email": "other@x.si",
                                                  "password": "correct-horse-1"})
    assert r.status_code == 409 and "username" in r.get_json()["fields"]


def test_login_logout(make_client):
    make_client().register("player1")
    c = make_client()
    r = c.post("/api/login", json={"login": "PLAYER1@example.com", "password": "correct-horse-1", "next": "//evil"})
    assert r.status_code == 200 and r.get_json()["next"] == "/"
    assert c.post("/api/logout").status_code == 200
    c.refresh()
    assert c.get("/api/me").get_json()["user"] is None


def test_wrong_password_and_unknown_user_look_the_same(make_client):
    make_client().register("player1")
    c = make_client()
    a = c.post("/api/login", json={"login": "player1", "password": "wrong-password"})
    b = c.post("/api/login", json={"login": "nobody", "password": "wrong-password"})
    assert a.status_code == b.status_code == 401
    assert a.get_json() == b.get_json()


def test_post_without_csrf_token_is_rejected(client):
    r = client.post("/api/register", csrf=False, json={"username": "player1", "email": "p@x.si",
                                                        "password": "correct-horse-1"})
    assert r.status_code == 400 and "session" in r.get_json()["error"].lower()


def test_session_lives_in_redis_and_id_changes_on_login(app, client):
    client.refresh()
    before = set(app.extensions["redis"].keys("session:*"))
    client.register("player1")
    after = set(app.extensions["redis"].keys("session:*"))
    assert len(after) == 1 and after != before  # old anonymous session replaced (no fixation)
    client.post("/api/logout")
    assert app.extensions["redis"].keys("session:*") == []  # logout deletes it server-side


def test_login_rate_limit_returns_429_with_retry_after(make_client):
    make_client().register("victim")
    c = make_client(ip="10.9.9.9")
    codes = [c.post("/api/login", json={"login": "victim", "password": "guess"}).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    r = c.post("/api/login", json={"login": "victim", "password": "correct-horse-1"})
    assert r.status_code == 429 and 0 < r.get_json()["retry_after"] <= 600  # even the right password waits


def test_protected_endpoints_need_login(client):
    assert client.post("/api/boards", json={"title": "x"}).status_code == 401
    assert client.get("/api/games/mine").status_code == 401
