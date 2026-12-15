"""Profiles: public profile page, followers/following lists, bio and profile picture."""
import io
from pathlib import Path

from conftest import FIXTURES, png


def test_profile_counts_and_lists(make_client):
    a, b, c = make_client("10.0.0.1"), make_client("10.0.0.2"), make_client("10.0.0.3")
    a.register("anna_dev"); b.register("bob_player"); c.register("cleo_art")
    a.upload(title="One"); a.upload(title="Two", new_game="Other game")
    b.put("/api/users/anna_dev/follow"); c.put("/api/users/anna_dev/follow")
    a.put("/api/users/cleo_art/follow")

    anon = make_client("10.0.0.9")
    p = anon.get("/api/users/ANNA_DEV").get_json()["user"]  # case-insensitive
    assert p["username"] == "anna_dev"
    assert (p["followers"], p["following"], p["pin_count"]) == (2, 1, 2)
    assert p["is_me"] is False and p["i_follow"] is False and p["avatar_url"] is None

    assert a.get("/api/users/anna_dev").get_json()["user"]["is_me"] is True
    assert b.get("/api/users/anna_dev").get_json()["user"]["i_follow"] is True

    fol = c.get("/api/users/anna_dev/followers").get_json()["users"]
    assert sorted(u["username"] for u in fol) == ["bob_player", "cleo_art"]
    me_row = next(u for u in fol if u["username"] == "cleo_art")
    assert me_row["is_me"] is True
    assert next(u for u in fol if u["username"] == "bob_player")["i_follow"] is False

    ing = anon.get("/api/users/anna_dev/following").get_json()["users"]
    assert [u["username"] for u in ing] == ["cleo_art"]

    pins = anon.get("/api/users/anna_dev/pins").get_json()["pins"]
    assert [p["title"] for p in pins] == ["Two", "One"]  # newest first
    assert anon.get("/api/users/bob_player/pins").get_json()["pins"] == []


def test_unknown_user_is_404(client):
    for url in ("/api/users/nobody_here", "/api/users/nobody_here/pins", "/api/users/nobody_here/followers",
                "/api/users/nobody_here/following", "/api/users/nobody_here/boards"):
        assert client.get(url).status_code == 404


def test_profile_boards_hide_private_ones(make_client):
    a, b = make_client("10.0.0.1"), make_client("10.0.0.2")
    a.register("anna_dev"); b.register("bob_player")
    a.post("/api/boards", json={"title": "Open"})
    a.post("/api/boards", json={"title": "Secret", "is_public": False})
    assert [x["title"] for x in a.get("/api/users/anna_dev/boards").get_json()["boards"]] == ["Open", "Secret"]
    assert [x["title"] for x in b.get("/api/users/anna_dev/boards").get_json()["boards"]] == ["Open"]


def test_bio(client):
    client.register("anna_dev")
    assert client.patch("/api/me/profile", json={"bio": "  Pixel artist from Ljubljana.  "}).status_code == 200
    assert client.get("/api/users/anna_dev").get_json()["user"]["bio"] == "Pixel artist from Ljubljana."
    assert client.patch("/api/me/profile", json={"bio": "x" * 301}).status_code == 400
    assert client.patch("/api/me/profile", json={"bio": 5}).status_code == 400


def test_profile_changes_need_login(client):
    assert client.patch("/api/me/profile", json={"bio": "hi"}).status_code == 401
    r = client.post("/api/me/avatar", data={"image": (io.BytesIO(png()), "a.png")}, content_type="multipart/form-data")
    assert r.status_code == 401


def _files(app):
    return {p.name for p in Path(app.config["UPLOAD_DIR"]).iterdir()}


def test_avatar_upload_replace_and_remove(app, client):
    client.register("anna_dev")
    before = _files(app)
    r = client.post("/api/me/avatar", data={"image": (io.BytesIO(png(8, 8)), "me.png")},
                    content_type="multipart/form-data")
    assert r.status_code == 201
    first = r.get_json()["avatar_url"]
    assert first.startswith("/media/") and first.endswith(".png")
    assert client.get(first).status_code == 200
    assert client.get("/api/me").get_json()["user"]["avatar_url"] == first
    assert client.get("/api/users/anna_dev").get_json()["user"]["avatar_url"] == first

    jpg = (FIXTURES / "tiny.jpg").read_bytes()
    second = client.post("/api/me/avatar", data={"image": (io.BytesIO(jpg), "me.jpg")},
                         content_type="multipart/form-data").get_json()["avatar_url"]
    assert second.endswith(".jpg")
    assert first.split("/")[-1] not in _files(app)  # old file is deleted

    assert client.delete("/api/me/avatar").get_json()["avatar_url"] is None
    assert _files(app) == before
    assert client.get("/api/users/anna_dev").get_json()["user"]["avatar_url"] is None


def test_avatar_rejects_non_images(client):
    client.register("anna_dev")
    r = client.post("/api/me/avatar", data={"image": (io.BytesIO(b"<svg onload=alert(1)>"), "x.png")},
                    content_type="multipart/form-data")
    assert r.status_code == 415
    big = png() + b"\0" * (5 * 1024 * 1024)
    r = client.post("/api/me/avatar", data={"image": (io.BytesIO(big), "x.png")}, content_type="multipart/form-data")
    assert r.status_code == 413


def test_pin_author_avatar_shown_on_cards(client):
    client.register("anna_dev")
    url = client.post("/api/me/avatar", data={"image": (io.BytesIO(png()), "me.png")},
                      content_type="multipart/form-data").get_json()["avatar_url"]
    client.upload()
    assert client.get("/api/pins").get_json()["pins"][0]["author_avatar"] == url
