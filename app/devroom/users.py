"""Following other users."""
from flask import Blueprint, g, jsonify

from . import db
from .http import ApiError, login_required

bp = Blueprint("users", __name__, url_prefix="/api/users")


def _user_id(username: str) -> int:
    u = db.one("SELECT id FROM users WHERE lower(username) = lower(%s)", (username,))
    if u is None:
        raise ApiError(404, "User not found.")
    if u["id"] == g.user["id"]:
        raise ApiError(400, "You cannot follow yourself.")
    return u["id"]


def _state(uid: int) -> dict:
    return db.one(
        """SELECT (SELECT count(*) FROM follows WHERE followee_id = %(u)s) AS followers,
                  EXISTS (SELECT 1 FROM follows WHERE followee_id = %(u)s AND follower_id = %(me)s) AS following""",
        {"u": uid, "me": g.user["id"]},
    )


@bp.put("/<username>/follow")
@login_required
def follow(username: str):
    uid = _user_id(username)
    db.execute("INSERT INTO follows (follower_id, followee_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
               (g.user["id"], uid))
    return jsonify(**_state(uid))


@bp.delete("/<username>/follow")
@login_required
def unfollow(username: str):
    uid = _user_id(username)
    db.execute("DELETE FROM follows WHERE follower_id = %s AND followee_id = %s", (g.user["id"], uid))
    return jsonify(**_state(uid))
