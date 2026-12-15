"""Likes, notifications, reports and bans, and several accounts in one browser."""


def _pin(c, **kw):
    r = c.upload(**kw)
    assert r.status_code == 201, r.get_json()
    return r.get_json()["pin"]


def _notes(c):
    d = c.get("/api/notifications").get_json()
    return d["unread"], [(n["kind"], n["actor"]) for n in d["notifications"]]


def _make_admin(sql, name):
    sql.execute("UPDATE users SET is_admin = true WHERE username = %s", (name,))


# ---------- likes

def test_like_unlike_and_counts(make_client):
    a, b = make_client("10.0.0.1"), make_client("10.0.0.2")
    a.register("anna_dev"); b.register("bob_player")
    pid = _pin(a)["id"]
    assert b.put(f"/api/pins/{pid}/like").get_json() == {"like_count": 1, "liked": True}
    assert b.put(f"/api/pins/{pid}/like").get_json() == {"like_count": 1, "liked": True}  # once per user
    p = b.get(f"/api/pins/{pid}").get_json()["pin"]
    assert p["like_count"] == 1 and p["liked"] is True
    assert a.get("/api/pins").get_json()["pins"][0]["liked"] is False
    assert b.delete(f"/api/pins/{pid}/like").get_json() == {"like_count": 0, "liked": False}
    assert make_client("10.0.0.3").put(f"/api/pins/{pid}/like").status_code == 401
    assert b.put("/api/pins/999/like").status_code == 404


# ---------- notifications

def test_notifications_for_like_follow_comment_reply_review(make_client):
    a, b, c = make_client("10.0.0.1"), make_client("10.0.0.2"), make_client("10.0.0.3")
    a.register("anna_dev"); b.register("bob_player"); c.register("cleo_art")
    pin = _pin(a)
    pid, gid = pin["id"], pin["game"]["id"]

    b.put(f"/api/pins/{pid}/like"); b.delete(f"/api/pins/{pid}/like"); b.put(f"/api/pins/{pid}/like")
    b.put("/api/users/anna_dev/follow"); b.delete("/api/users/anna_dev/follow"); b.put("/api/users/anna_dev/follow")
    cid = c.post(f"/api/pins/{pid}/comments", json={"x": 0.2, "y": 0.3, "body": "Nice lighting!"}).get_json()["id"]
    b.post(f"/api/pins/{pid}/comments", json={"parent_id": cid, "body": "Agreed"})
    b.put(f"/api/games/{gid}/review", json={"rating": 4})
    b.put(f"/api/games/{gid}/review", json={"rating": 5})  # an edit, not a new rating
    a.put(f"/api/pins/{pid}/like")  # your own actions never notify you

    unread, items = _notes(a)
    assert sorted(items) == sorted([("pin_like", "bob_player"), ("follow", "bob_player"),
                                    ("pin_comment", "cleo_art"), ("pin_comment", "bob_player"),
                                    ("game_review", "bob_player")])
    assert unread == 5
    assert a.get("/api/me").get_json()["unread"] == 5
    # cleo gets told about the reply to her comment
    assert _notes(c) == (1, [("comment_reply", "bob_player")])
    first = a.get("/api/notifications").get_json()["notifications"][0]
    assert first["kind"] == "game_review" and first["game"]["title"] == "Lantern Town" and first["message"] == "4/5"

    assert a.post("/api/notifications/read").get_json() == {"unread": 0}
    assert a.get("/api/notifications/unread").get_json() == {"unread": 0}
    assert all(n["read"] for n in a.get("/api/notifications").get_json()["notifications"])


def test_notifications_need_login(client):
    assert client.get("/api/notifications").status_code == 401
    assert client.post("/api/notifications/read").status_code == 401


# ---------- reports and bans

def test_report_ban_and_visibility(make_client, sql):
    a, b, mod, anon = (make_client(f"10.0.0.{i}") for i in (1, 2, 3, 4))
    a.register("anna_dev"); b.register("bob_player"); mod.register("moderator")
    _make_admin(sql, "moderator")
    pid = _pin(a, title="Spam giveaway")["id"]
    bid = b.post("/api/boards", json={"title": "Faves"}).get_json()["board"]["id"]
    b.put(f"/api/boards/{bid}/pins/{pid}")

    assert a.post(f"/api/pins/{pid}/report", json={"reason": "mine"}).status_code == 400  # not your own
    assert b.post(f"/api/pins/{pid}/report", json={"reason": ""}).status_code == 400
    assert b.post(f"/api/pins/{pid}/report", json={"reason": "Spam"}).status_code == 201
    assert b.post(f"/api/pins/{pid}/report", json={"reason": "Spam"}).status_code == 409
    assert b.get(f"/api/pins/{pid}").get_json()["pin"]["reported"] is True

    assert b.get("/api/admin/reports").status_code == 403  # only moderators
    rep = mod.get("/api/admin/reports").get_json()
    assert [(r["id"], r["reports"], r["reasons"]) for r in rep["reports"]] == [(pid, 1, ["Spam"])]

    assert mod.post(f"/api/admin/pins/{pid}/ban", json={"reason": "Spam / advertising"}).status_code == 200
    assert mod.post(f"/api/admin/pins/{pid}/ban", json={"reason": "again"}).status_code == 409
    rep = mod.get("/api/admin/reports").get_json()
    assert rep["reports"] == [] and rep["banned"][0]["ban_reason"] == "Spam / advertising"

    # hidden from everybody but the author and moderators
    for c in (b, anon):
        assert c.get(f"/api/pins/{pid}").status_code == 404
        assert c.get("/api/pins").get_json()["pins"] == []
        assert c.get("/api/users/anna_dev/pins").get_json()["pins"] == []
        assert c.get(f"/api/pins/{pid}/comments").status_code == 404
    assert b.get(f"/api/boards/{bid}").get_json()["pins"] == []
    assert b.put(f"/api/pins/{pid}/like").status_code == 404
    assert b.post(f"/api/pins/{pid}/comments", json={"x": 0.1, "y": 0.1, "body": "hi"}).status_code == 404
    assert b.get("/api/users/anna_dev").get_json()["user"]["pin_count"] == 0

    own = a.get(f"/api/pins/{pid}").get_json()["pin"]
    assert own["banned"] is True and own["ban_reason"] == "Spam / advertising"
    assert [p["banned"] for p in a.get("/api/users/anna_dev/pins").get_json()["pins"]] == [True]
    assert a.get("/api/pins").get_json()["pins"] == []  # not in the public feed, also not for the author
    assert mod.get(f"/api/pins/{pid}").status_code == 200
    assert _notes(a)[1][0] == ("pin_banned", None)

    assert mod.post(f"/api/admin/pins/{pid}/unban").status_code == 200
    assert b.get(f"/api/pins/{pid}").status_code == 200
    assert all(k != "pin_banned" for k, _ in _notes(a)[1])


def test_dismiss_reports(make_client, sql):
    a, b, mod = make_client("10.0.0.1"), make_client("10.0.0.2"), make_client("10.0.0.3")
    a.register("anna_dev"); b.register("bob_player"); mod.register("moderator")
    _make_admin(sql, "moderator")
    pid = _pin(a)["id"]
    b.post(f"/api/pins/{pid}/report", json={"reason": "I don't like it"})
    assert mod.post(f"/api/admin/pins/{pid}/dismiss").status_code == 200
    assert mod.get("/api/admin/reports").get_json()["reports"] == []
    assert b.get(f"/api/pins/{pid}").status_code == 200
    assert b.post(f"/api/admin/pins/{pid}/ban", json={"reason": "x"}).status_code == 403


# ---------- several accounts in one browser

def _login(c, name, add=True):
    r = c.post("/api/login", json={"login": name, "password": "correct-horse-1", "add": add})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_switch_between_accounts(make_client):
    setup = make_client("10.0.0.9")
    for n in ("anna_dev", "bob_player", "cleo_art"):
        setup.register(n)
        setup.post("/api/logout")
        setup.refresh()  # like the page: a new CSRF token after logging out
    c = make_client("10.0.0.1")
    _login(c, "anna_dev", add=False)
    _login(c, "bob_player")
    d = _login(c, "cleo_art")
    assert d["user"]["username"] == "cleo_art"
    assert [a["username"] for a in d["accounts"]] == ["bob_player", "anna_dev"]

    d = c.post("/api/accounts/switch", json={"username": "ANNA_DEV"}).get_json()
    assert d["user"]["username"] == "anna_dev"
    assert c.get("/api/me").get_json()["user"]["username"] == "anna_dev"
    assert c.post("/api/accounts/switch", json={"username": "nobody_here"}).status_code == 404

    d = c.post("/api/logout").get_json()  # only the active account
    assert d["user"]["username"] in ("cleo_art", "bob_player") and len(d["accounts"]) == 1
    assert c.post("/api/logout", json={"all": True}).get_json()["user"] is None
    assert c.get("/api/me").get_json()["user"] is None


def test_at_most_five_accounts(make_client):
    setup = make_client("10.0.0.9")
    names = [f"user_{i}x" for i in range(6)]
    for n in names:
        setup.register(n)
        setup.post("/api/logout")
        setup.refresh()  # like the page: a new CSRF token after logging out
    c = make_client("10.0.0.1")
    _login(c, names[0], add=False)
    for n in names[1:5]:
        _login(c, n)
    r = c.post("/api/login", json={"login": names[5], "password": "correct-horse-1", "add": True})
    assert r.status_code == 409
    _login(c, names[2])  # logging in again to one that is already here is fine
    assert len(c.get("/api/me").get_json()["accounts"]) == 4
    # a normal login (not "add account") replaces all of them
    d = _login(c, names[5], add=False)
    assert d["accounts"] == []


def test_session_does_not_survive_a_changed_user(make_client, sql):
    """A session is bound to the user's session_key, so after a database reset (ids reused)
    or "log out everywhere" an old cookie does not log you in as somebody else."""
    c = make_client("10.0.0.1")
    c.register("anna_dev")
    assert c.get("/api/me").get_json()["user"]["username"] == "anna_dev"
    sql.execute("UPDATE users SET session_key = gen_random_uuid() WHERE username = 'anna_dev'")
    assert c.get("/api/me").get_json()["user"] is None
