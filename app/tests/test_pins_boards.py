"""User stories: publish pins with a game and tags; browse, search and save pins to boards."""
from conftest import FIXTURES, png


def test_publish_pin_with_new_game_and_tags(client):
    client.register("dev_one")
    r = client.upload(tags="Night, #Pixel  Art, night")
    assert r.status_code == 201, r.get_json()
    pin = r.get_json()["pin"]
    assert pin["tags"] == ["night", "pixel art"]  # normalised and de-duplicated
    assert pin["game"]["title"] == "Lantern Town" and pin["game"]["rating"] is None
    assert (pin["width"], pin["height"]) == (4, 3)
    img = client.get(pin["image_url"])
    assert img.status_code == 200 and img.headers["X-Content-Type-Options"] == "nosniff"
    assert client.get("/api/games/mine").get_json()["games"] == [{"id": pin["game"]["id"], "title": "Lantern Town"}]


def test_publish_to_existing_game(client):
    client.register("dev_one")
    game_id = client.upload().get_json()["pin"]["game"]["id"]
    r = client.upload(title="Second", game_id=game_id, new_game=None)
    assert r.status_code == 201 and r.get_json()["pin"]["game"]["id"] == game_id


def test_cannot_publish_to_someone_elses_game(make_client):
    a, b = make_client(), make_client()
    a.register("dev_one"); b.register("dev_two")
    game_id = a.upload().get_json()["pin"]["game"]["id"]
    assert b.upload(game_id=game_id, new_game=None).status_code == 404


def test_upload_validation(client):
    client.register("dev_one")
    assert client.upload(image=b"<?php system($_GET[1]);").status_code == 415
    assert client.upload(image=b"<script>", filename="evil.png").status_code == 415  # name doesn't matter
    assert client.upload(title="").status_code == 400
    assert client.upload(category="Memes").status_code == 400
    assert client.upload(new_game=None).status_code == 400
    assert client.upload(tags="ok, bad<tag>").status_code == 400
    jpg = (FIXTURES / "tiny.jpg").read_bytes()
    assert client.upload(image=jpg, filename="photo.jpeg").get_json()["pin"]["image_url"].endswith(".jpg")


def test_upload_needs_login(client):
    assert client.upload().status_code == 401


def test_media_path_cannot_escape(client):
    assert client.get("/media/../../etc/passwd").status_code == 404
    assert client.get("/media/" + "a" * 32 + ".png").status_code == 404


def test_browse_search_and_filter(make_client):
    dev = make_client(); dev.register("mossbyte")
    dev.upload(title="Moonlight market", category="Environments", tags="night")
    dev.upload(title="Inventory, but magic", category="Game UI", tags="inventory", new_game="Potion Shop")
    anon = make_client()
    titles = lambda r: [p["title"] for p in r.get_json()["pins"]]
    assert titles(anon.get("/api/pins")) == ["Inventory, but magic", "Moonlight market"]  # newest first
    assert titles(anon.get("/api/pins?category=Game%20UI")) == ["Inventory, but magic"]
    assert titles(anon.get("/api/pins?q=NIGHT")) == ["Moonlight market"]       # by tag
    assert titles(anon.get("/api/pins?q=potion")) == ["Inventory, but magic"]  # by game
    assert len(titles(anon.get("/api/pins?q=mossbyte"))) == 2                 # by author
    assert titles(anon.get("/api/pins?q=%25")) == []                          # % is literal, not a wildcard
    assert anon.get("/api/pins?category=Nope").status_code == 400


def test_save_pin_to_several_boards(make_client):
    dev = make_client(); dev.register("dev_one")
    pin_id = dev.upload().get_json()["pin"]["id"]
    u = make_client(); u.register("player1")
    b1 = u.post("/api/boards", json={"title": "Cyberpunk UI"}).get_json()["board"]["id"]
    b2 = u.post("/api/boards", json={"title": "Night scenes", "is_public": False}).get_json()["board"]["id"]
    assert u.post("/api/boards", json={"title": "Cyberpunk UI"}).status_code == 409
    for b in (b1, b2, b1):  # the second save to b1 is a no-op
        assert u.put(f"/api/boards/{b}/pins/{pin_id}").status_code == 200
    detail = u.get(f"/api/pins/{pin_id}").get_json()["pin"]
    assert detail["saved"] and sorted(detail["my_board_ids"]) == sorted([b1, b2])
    boards = {b["title"]: b for b in u.get("/api/boards").get_json()["boards"]}
    assert boards["Cyberpunk UI"]["pin_count"] == 1 and boards["Night scenes"]["cover_url"].startswith("/media/")
    assert [p["id"] for p in u.get(f"/api/boards/{b1}").get_json()["pins"]] == [pin_id]
    u.delete(f"/api/boards/{b1}/pins/{pin_id}")
    assert u.get(f"/api/boards/{b1}").get_json()["pins"] == []


def test_private_board_is_hidden_and_others_cannot_modify(make_client):
    dev = make_client(); dev.register("dev_one")
    pin_id = dev.upload().get_json()["pin"]["id"]
    u = make_client(); u.register("player1")
    private = u.post("/api/boards", json={"title": "Secret", "is_public": False}).get_json()["board"]["id"]
    public = u.post("/api/boards", json={"title": "Open"}).get_json()["board"]["id"]
    assert make_client().get(f"/api/boards/{private}").status_code == 404
    assert make_client().get(f"/api/boards/{public}").status_code == 200
    assert dev.put(f"/api/boards/{public}/pins/{pin_id}").status_code == 404  # not dev's board
    assert u.put(f"/api/boards/{public}/pins/999999").status_code == 404
