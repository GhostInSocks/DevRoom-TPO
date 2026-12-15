"""Editing and deleting your own pins, and organising boards (rename, private, delete, move pins)."""
from pathlib import Path


def _pin(c, **kw):
    r = c.upload(**kw)
    assert r.status_code == 201, r.get_json()
    return r.get_json()["pin"]


def test_edit_own_pin(client):
    client.register("anna_dev")
    pin = _pin(client)
    r = client.patch(f"/api/pins/{pin['id']}", json={
        "title": "Moonlight market v2", "description": "Second lighting pass.",
        "category": "Level design", "tags": ["Night", "lighting", "night"]})
    assert r.status_code == 200, r.get_json()
    p = r.get_json()["pin"]
    assert (p["title"], p["description"], p["category"]) == ("Moonlight market v2", "Second lighting pass.", "Level design")
    assert p["tags"] == ["lighting", "night"]  # replaced, lowercased, no duplicates
    # fields that are not sent stay the same
    p2 = client.patch(f"/api/pins/{pin['id']}", json={"tags": "cozy"}).get_json()["pin"]
    assert p2["title"] == "Moonlight market v2" and p2["tags"] == ["cozy"]


def test_change_game_of_pin(client):
    client.register("anna_dev")
    pin = _pin(client, new_game="Lantern Town")
    p = client.patch(f"/api/pins/{pin['id']}", json={"new_game": "Night Shift"}).get_json()["pin"]
    assert p["game"]["title"] == "Night Shift"
    games = {g["title"]: g["id"] for g in client.get("/api/games/mine").get_json()["games"]}
    p = client.patch(f"/api/pins/{pin['id']}", json={"game_id": games["Lantern Town"]}).get_json()["pin"]
    assert p["game"]["title"] == "Lantern Town"


def test_cannot_use_someone_elses_game(make_client):
    a, b = make_client("10.0.0.1"), make_client("10.0.0.2")
    a.register("anna_dev"); b.register("bob_player")
    other_game = _pin(b, new_game="Bobs game")["game"]["id"]
    pin = _pin(a)
    assert a.patch(f"/api/pins/{pin['id']}", json={"game_id": other_game}).status_code == 404
    assert a.patch(f"/api/pins/{pin['id']}", json={"game_id": "1"}).status_code == 400


def test_edit_validation(client):
    client.register("anna_dev")
    pid = _pin(client)["id"]
    assert client.patch(f"/api/pins/{pid}", json={"title": ""}).status_code == 400
    assert client.patch(f"/api/pins/{pid}", json={"title": "x" * 101}).status_code == 400
    assert client.patch(f"/api/pins/{pid}", json={"category": "Memes"}).status_code == 400
    assert client.patch(f"/api/pins/{pid}", json={"tags": "<script>"}).status_code == 400
    assert client.patch(f"/api/pins/{pid}", json={"tags": 3}).status_code == 400
    assert client.patch("/api/pins/999", json={"title": "x"}).status_code == 404


def test_only_author_edits_or_deletes(make_client):
    a, b, anon = make_client("10.0.0.1"), make_client("10.0.0.2"), make_client("10.0.0.3")
    a.register("anna_dev"); b.register("bob_player")
    pid = _pin(a)["id"]
    assert b.patch(f"/api/pins/{pid}", json={"title": "mine now"}).status_code == 403
    assert b.delete(f"/api/pins/{pid}").status_code == 403
    assert anon.patch(f"/api/pins/{pid}", json={"title": "x"}).status_code == 401
    assert anon.delete(f"/api/pins/{pid}").status_code == 401
    assert a.get(f"/api/pins/{pid}").get_json()["pin"]["title"] == "Moonlight market"


def test_delete_pin_removes_file_comments_and_board_entries(app, make_client, sql):
    a, b = make_client("10.0.0.1"), make_client("10.0.0.2")
    a.register("anna_dev"); b.register("bob_player")
    pin = _pin(a)
    name = pin["image_url"].split("/")[-1]
    assert (Path(app.config["UPLOAD_DIR"]) / name).exists()
    b.post(f"/api/pins/{pin['id']}/comments", json={"x": 0.5, "y": 0.5, "body": "Nice"})
    bid = b.post("/api/boards", json={"title": "Faves"}).get_json()["board"]["id"]
    b.put(f"/api/boards/{bid}/pins/{pin['id']}")

    assert a.delete(f"/api/pins/{pin['id']}").status_code == 200
    assert a.get(f"/api/pins/{pin['id']}").status_code == 404
    assert not (Path(app.config["UPLOAD_DIR"]) / name).exists()
    assert sql.execute("SELECT count(*) FROM comments").fetchone()[0] == 0
    assert b.get(f"/api/boards/{bid}").get_json()["pins"] == []


def test_rename_and_privacy_of_board(make_client):
    a, b = make_client("10.0.0.1"), make_client("10.0.0.2")
    a.register("anna_dev"); b.register("bob_player")
    bid = a.post("/api/boards", json={"title": "Cyberpunk UI"}).get_json()["board"]["id"]
    a.post("/api/boards", json={"title": "Taken"})
    assert a.get(f"/api/boards/{bid}").get_json()["board"]["is_mine"] is True
    assert b.get(f"/api/boards/{bid}").get_json()["board"]["is_mine"] is False

    r = a.patch(f"/api/boards/{bid}", json={"title": "Neon UI", "is_public": False})
    assert r.get_json()["board"] == {"id": bid, "title": "Neon UI", "description": "", "is_public": False}
    assert b.get(f"/api/boards/{bid}").status_code == 404  # now private
    assert a.patch(f"/api/boards/{bid}", json={"title": "Taken"}).status_code == 409
    assert a.patch(f"/api/boards/{bid}", json={"is_public": "yes"}).status_code == 400
    assert a.patch(f"/api/boards/{bid}", json={"title": ""}).status_code == 400
    assert b.patch(f"/api/boards/{bid}", json={"title": "Hacked"}).status_code == 404


def test_delete_board_keeps_pins(make_client):
    a, b = make_client("10.0.0.1"), make_client("10.0.0.2")
    a.register("anna_dev"); b.register("bob_player")
    pid = _pin(a)["id"]
    bid = a.post("/api/boards", json={"title": "Faves"}).get_json()["board"]["id"]
    a.put(f"/api/boards/{bid}/pins/{pid}")
    assert b.delete(f"/api/boards/{bid}").status_code == 404
    assert a.delete(f"/api/boards/{bid}").status_code == 200
    assert a.get(f"/api/boards/{bid}").status_code == 404
    assert a.get(f"/api/pins/{pid}").status_code == 200


def test_move_pin_between_boards(make_client):
    a, b = make_client("10.0.0.1"), make_client("10.0.0.2")
    a.register("anna_dev"); b.register("bob_player")
    pid = _pin(a)["id"]
    one = a.post("/api/boards", json={"title": "One"}).get_json()["board"]["id"]
    two = a.post("/api/boards", json={"title": "Two"}).get_json()["board"]["id"]
    others = b.post("/api/boards", json={"title": "Bobs"}).get_json()["board"]["id"]
    a.put(f"/api/boards/{one}/pins/{pid}")

    assert a.post(f"/api/boards/{one}/pins/{pid}/move", json={"to": two}).status_code == 200
    assert a.get(f"/api/boards/{one}").get_json()["pins"] == []
    assert [p["id"] for p in a.get(f"/api/boards/{two}").get_json()["pins"]] == [pid]

    assert a.post(f"/api/boards/{one}/pins/{pid}/move", json={"to": two}).status_code == 404  # not on board one
    assert a.post(f"/api/boards/{two}/pins/{pid}/move", json={"to": two}).status_code == 400
    assert a.post(f"/api/boards/{two}/pins/{pid}/move", json={"to": others}).status_code == 404  # not my board
    assert a.post(f"/api/boards/{two}/pins/{pid}/move", json={}).status_code == 400
    assert [p["id"] for p in a.get(f"/api/boards/{two}").get_json()["pins"]] == [pid]  # nothing changed


def test_saved_pins_and_board_covers(make_client):
    a, b = make_client("10.0.0.1"), make_client("10.0.0.2")
    a.register("anna_dev"); b.register("bob_player")
    p1, p2, p3, p4 = (_pin(a, title=t)["id"] for t in ("One", "Two", "Three", "Four"))
    x = b.post("/api/boards", json={"title": "X"}).get_json()["board"]["id"]
    y = b.post("/api/boards", json={"title": "Y"}).get_json()["board"]["id"]
    for pid in (p1, p2, p3, p4):
        b.put(f"/api/boards/{x}/pins/{pid}")
    b.put(f"/api/boards/{y}/pins/{p1}")
    saved = b.get("/api/boards/saved").get_json()["pins"]
    assert sorted(p["id"] for p in saved) == [p1, p2, p3, p4]  # each pin once, from all boards
    assert a.get("/api/boards/saved").get_json()["pins"] == []
    bx = next(bd for bd in b.get("/api/boards").get_json()["boards"] if bd["id"] == x)
    assert len(bx["covers"]) == 3 and bx["cover_url"] == bx["covers"][0] and bx["updated"]
