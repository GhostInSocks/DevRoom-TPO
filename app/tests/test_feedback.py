"""User stories: spatial comments with threads, thumbs-up votes, game reviews, following."""
import pytest


@pytest.fixture
def setup(make_client):
    dev = make_client(); dev.register("dev_one")
    pin = dev.upload().get_json()["pin"]
    a = make_client(); a.register("player_a")
    b = make_client(); b.register("player_b")
    return dev, a, b, pin


def test_spatial_comment_and_replies(setup):
    dev, a, b, pin = setup
    r = a.post(f"/api/pins/{pin['id']}/comments", json={"x": 0.2, "y": 0.62, "body": "Stairs need more glow"})
    assert r.status_code == 201
    root = r.get_json()["id"]
    assert b.post(f"/api/pins/{pin['id']}/comments", json={"parent_id": root, "body": "Agreed"}).status_code == 201
    threads = b.get(f"/api/pins/{pin['id']}/comments").get_json()["threads"]
    assert len(threads) == 1
    t = threads[0]
    assert (t["number"], t["x"], t["y"], t["author"]) == (1, pytest.approx(0.2), pytest.approx(0.62), "player_a")
    assert [rep["body"] for rep in t["replies"]] == ["Agreed"] and t["replies"][0]["x"] is None
    reply_id = t["replies"][0]["id"]
    assert a.post(f"/api/pins/{pin['id']}/comments", json={"parent_id": reply_id, "body": "x"}).status_code == 400


@pytest.mark.parametrize("payload", [
    {"x": 1.2, "y": 0.5, "body": "off image"},
    {"x": -0.1, "y": 0.5, "body": "off image"},
    {"x": "0.5", "y": 0.5, "body": "string"},
    {"x": 0.5, "body": "missing y"},
    {"x": 0.5, "y": 0.5, "body": "   "},
])
def test_spatial_comment_validation(setup, payload):
    _, a, _, pin = setup
    assert a.post(f"/api/pins/{pin['id']}/comments", json=payload).status_code == 400


def test_vote_once_per_user_toggle_and_not_own(setup):
    dev, a, b, pin = setup
    cid = a.post(f"/api/pins/{pin['id']}/comments", json={"x": 0.5, "y": 0.5, "body": "Nice"}).get_json()["id"]
    assert b.post(f"/api/comments/{cid}/vote").get_json() == {"votes": 1, "my_vote": True}
    assert dev.post(f"/api/comments/{cid}/vote").get_json() == {"votes": 2, "my_vote": True}
    assert b.post(f"/api/comments/{cid}/vote").get_json() == {"votes": 1, "my_vote": False}  # take it back
    assert a.post(f"/api/comments/{cid}/vote").status_code == 403


def test_only_pin_author_resolves(setup):
    dev, a, b, pin = setup
    cid = a.post(f"/api/pins/{pin['id']}/comments", json={"x": 0.5, "y": 0.5, "body": "Bug"}).get_json()["id"]
    assert a.post(f"/api/comments/{cid}/resolve").status_code == 403
    assert dev.post(f"/api/comments/{cid}/resolve").get_json() == {"resolved": True}
    assert dev.post(f"/api/comments/{cid}/resolve").get_json() == {"resolved": False}


def test_review_once_per_user_per_game(setup):
    dev, a, b, pin = setup
    game = pin["game"]["id"]
    r = a.put(f"/api/games/{game}/review", json={"rating": 4, "pros": "Palette", "cons": "Small text"})
    assert r.status_code == 201 and r.get_json()["rating"] == 4
    r = a.put(f"/api/games/{game}/review", json={"rating": 2})  # second time: updates, does not add
    assert r.status_code == 200 and r.get_json()["review_count"] == 1
    b.put(f"/api/games/{game}/review", json={"rating": 5})
    summary = a.get(f"/api/games/{game}/reviews").get_json()
    assert (summary["rating"], summary["review_count"]) == (3.5, 2)
    pin_view = a.get(f"/api/pins/{pin['id']}").get_json()["pin"]
    assert pin_view["game"]["rating"] == 3.5 and pin_view["game"]["my_review"]["rating"] == 2


@pytest.mark.parametrize("rating", [0, 6, 3.5, "5", True, None])
def test_review_rating_validation(setup, rating):
    _, a, _, pin = setup
    assert a.put(f"/api/games/{pin['game']['id']}/review", json={"rating": rating}).status_code == 400


def test_cannot_review_own_game(setup):
    dev, _, _, pin = setup
    assert dev.put(f"/api/games/{pin['game']['id']}/review", json={"rating": 5}).status_code == 403


def test_follow_and_following_feed(setup, make_client):
    dev, a, _, pin = setup
    other = make_client(); other.register("other_dev"); other.upload(title="Not followed", new_game="X")
    assert a.put("/api/users/dev_one/follow").get_json() == {"followers": 1, "following": True}
    assert a.put("/api/users/DEV_ONE/follow").get_json()["followers"] == 1  # idempotent
    assert [p["title"] for p in a.get("/api/pins?following=1").get_json()["pins"]] == ["Moonlight market"]
    assert a.get(f"/api/pins/{pin['id']}").get_json()["pin"]["author_following"] is True
    assert a.delete("/api/users/dev_one/follow").get_json() == {"followers": 0, "following": False}
    assert dev.put("/api/users/dev_one/follow").status_code == 400
    assert make_client().get("/api/pins?following=1").status_code == 401
