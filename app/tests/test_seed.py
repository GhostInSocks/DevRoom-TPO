"""The demo seed fills an empty database once and is safe to run again."""
from pathlib import Path

from conftest import DB_URL
from devroom.images import sniff
from devroom.seed import PINS, seed


def test_seed_once_and_images_are_valid(app, client, tmp_path):
    assert seed(DB_URL, tmp_path) is True
    assert seed(DB_URL, tmp_path) is False  # second run does nothing
    pins = client.get("/api/pins").get_json()["pins"]
    assert len(pins) == len(PINS)
    files = list(Path(tmp_path).iterdir())
    assert len(files) == len(PINS) and all(sniff(f.read_bytes())[0] == "png" for f in files)
    first = next(p for p in pins if p["title"] == "Moonlight market")
    assert first["game"]["rating"] == 4.5 and first["comment_count"] == 3
    assert client.post("/api/login", json={"login": "mossbyte", "password": "devroom-demo"}).status_code == 200
