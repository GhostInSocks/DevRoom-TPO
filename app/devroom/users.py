"""User profiles (bio, profile picture, pins, boards), followers and following."""
import logging
import os

from flask import Blueprint, g, jsonify, request

from . import db, media
from .boards import boards_of
from .http import ApiError, body, login_required, text
from .notifications import notify
from .pins import query_pins

bp = Blueprint("users", __name__)
log = logging.getLogger("devroom.users")

AVATAR_MAX_BYTES = 5 * 1024 * 1024
BIO_MAX = 300


def _me() -> int | None:
    return g.user["id"] if g.user else None


def _find(username: str) -> dict:
    u = db.one("SELECT id, username FROM users WHERE lower(username) = lower(%s)", (username,))
    if u is None:
        raise ApiError(404, "User not found.")
    return u


def user_card(row: dict) -> dict:
    """Short user info for lists (followers, following)."""
    return {"username": row["username"], "bio": row["bio"], "avatar_url": media.media_url(row["avatar_path"]),
            "i_follow": row["i_follow"], "is_me": row["is_me"]}


@bp.get("/api/users/<username>")
def profile(username: str):
    u = _find(username)
    row = db.one(
        """SELECT u.username, u.bio, u.avatar_path, u.created_at,
                  (SELECT count(*) FROM follows WHERE followee_id = u.id) AS followers,
                  (SELECT count(*) FROM follows WHERE follower_id = u.id) AS following,
                  (SELECT count(*) FROM pins WHERE author_id = u.id AND (banned_at IS NULL OR u.id = %(me)s)) AS pin_count,
                  EXISTS (SELECT 1 FROM follows WHERE followee_id = u.id AND follower_id = %(me)s) AS i_follow
           FROM users u WHERE u.id = %(id)s""",
        {"id": u["id"], "me": _me()},
    )
    return jsonify(user={
        "username": row["username"], "bio": row["bio"], "avatar_url": media.media_url(row["avatar_path"]),
        "joined": row["created_at"].date().isoformat(), "followers": row["followers"],
        "following": row["following"], "pin_count": row["pin_count"], "i_follow": row["i_follow"],
        "is_me": u["id"] == _me(),
    })


@bp.get("/api/users/<username>/pins")
def user_pins(username: str):
    u = _find(username)
    # your own banned pins stay visible to you (with the reason), nobody else sees them
    return jsonify(pins=query_pins(author=u["id"], lim=200, banned=u["id"] == _me()))


@bp.get("/api/users/<username>/boards")
def user_boards(username: str):
    """Public boards; your own profile also shows your private boards."""
    u = _find(username)
    return jsonify(boards=boards_of(u["id"], include_private=u["id"] == _me()))


def _people(username: str, followers: bool):
    u = _find(username)
    # followers of X: rows where X is the followee; following of X: rows where X is the follower
    me_col, other_col = ("followee_id", "follower_id") if followers else ("follower_id", "followee_id")
    rows = db.all(
        f"""SELECT o.username, o.bio, o.avatar_path,
                   EXISTS (SELECT 1 FROM follows x WHERE x.follower_id = %(me)s AND x.followee_id = o.id) AS i_follow,
                   o.id = %(me)s AS is_me
            FROM follows f JOIN users o ON o.id = f.{other_col}
            WHERE f.{me_col} = %(id)s ORDER BY f.created_at DESC LIMIT 500""",
        {"id": u["id"], "me": _me()},
    )
    for r in rows:
        r["is_me"] = bool(r["is_me"])
    return jsonify(users=[user_card(r) for r in rows])


@bp.get("/api/users/<username>/followers")
def followers(username: str):
    return _people(username, followers=True)


@bp.get("/api/users/<username>/following")
def following(username: str):
    return _people(username, followers=False)


# ---------- follow / unfollow

def _other(username: str) -> int:
    u = _find(username)
    if u["id"] == g.user["id"]:
        raise ApiError(400, "You cannot follow yourself.")
    return u["id"]


def _state(uid: int) -> dict:
    return db.one(
        """SELECT (SELECT count(*) FROM follows WHERE followee_id = %(u)s) AS followers,
                  EXISTS (SELECT 1 FROM follows WHERE followee_id = %(u)s AND follower_id = %(me)s) AS following""",
        {"u": uid, "me": g.user["id"]},
    )


@bp.put("/api/users/<username>/follow")
@login_required
def follow(username: str):
    uid = _other(username)
    with db.transaction() as conn:
        if conn.execute("INSERT INTO follows (follower_id, followee_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                        (g.user["id"], uid)).rowcount:
            notify(conn, uid, g.user["id"], "follow")
    return jsonify(**_state(uid))


@bp.delete("/api/users/<username>/follow")
@login_required
def unfollow(username: str):
    uid = _other(username)
    db.execute("DELETE FROM follows WHERE follower_id = %s AND followee_id = %s", (g.user["id"], uid))
    return jsonify(**_state(uid))


# ---------- my profile: bio and profile picture

@bp.patch("/api/me/profile")
@login_required
def edit_profile():
    bio = text(body(), "bio", max_len=BIO_MAX, label="Bio")
    db.execute("UPDATE users SET bio = %s WHERE id = %s", (bio, g.user["id"]))
    return jsonify(bio=bio)


@bp.post("/api/me/avatar")
@login_required
def set_avatar():
    """multipart/form-data with "image". Replaces the old picture (the old file is deleted)."""
    data, ext, _w, _h = media.read_image(request.files.get("image"), AVATAR_MAX_BYTES, label="Profile picture")
    folder = media.upload_dir()
    name = media.new_name(ext)
    tmp = folder / (name + ".part")
    tmp.write_bytes(data)
    try:
        with db.transaction() as conn:
            old = conn.execute("SELECT avatar_path FROM users WHERE id = %s FOR UPDATE", (g.user["id"],)).fetchone()
            conn.execute("UPDATE users SET avatar_path = %s WHERE id = %s", (name, g.user["id"]))
        os.replace(tmp, folder / name)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    media.remove(old["avatar_path"])
    log.info("avatar changed user=%s bytes=%s", g.user["id"], len(data))
    return jsonify(avatar_url=media.media_url(name)), 201


@bp.delete("/api/me/avatar")
@login_required
def remove_avatar():
    with db.transaction() as conn:
        old = conn.execute("SELECT avatar_path FROM users WHERE id = %s FOR UPDATE", (g.user["id"],)).fetchone()
        conn.execute("UPDATE users SET avatar_path = NULL WHERE id = %s", (g.user["id"],))
    media.remove(old["avatar_path"])
    return jsonify(avatar_url=None)
