"""The demo seed fills an empty database once and is safe to run again."""
from pathlib import Path

from conftest import DB_URL
from devroom.images import sniff
from devroom.seed import BIOS, BOARDS, NO_AVATAR, PINS, seed


def test_seed_once_and_images_are_valid(app, client, tmp_path):
    assert seed(DB_URL, tmp_path) is True
    assert seed(DB_URL, tmp_path) is False  # second run does nothing
    pins = client.get("/api/pins").get_json()["pins"]
    assert len(pins) == len(PINS)
    files = list(Path(tmp_path).iterdir())
    avatars = len(BIOS) - len(NO_AVATAR)
    assert len(files) == len(PINS) + avatars and all(sniff(f.read_bytes())[0] == "png" for f in files)
    first = next(p for p in pins if p["title"] == "Moonlight market")
    assert first["game"]["rating"] == 4.5 and first["comment_count"] == 3
    assert client.post("/api/login", json={"login": "mossbyte", "password": "devroom-demo"}).status_code == 200


def test_seed_profiles_boards_and_follows(app, client, tmp_path):
    seed(DB_URL, tmp_path)
    p = client.get("/api/users/mossbyte").get_json()["user"]
    assert p["bio"] and p["avatar_url"] and p["followers"] >= 2 and p["pin_count"] == 2
    assert client.get("/api/users/questlog").get_json()["user"]["avatar_url"] is None
    public = [b for b in BOARDS if b[2]]
    shown = sum(len(client.get(f"/api/users/{o}/boards").get_json()["boards"]) for o in {b[0] for b in BOARDS})
    assert shown == len(public)  # the private board is hidden from visitors
    kinds = {p["category"] for p in client.get("/api/pins?limit=100").get_json()["pins"]}
    assert kinds == {"Pixel art", "Environments", "Game UI", "Character design", "Level design", "3D voxel"} - {"Pixel art"}
