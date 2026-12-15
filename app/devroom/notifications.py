"""Notifications: someone liked / commented on your pin, replied to you, followed you,
rated your game, or a moderator banned your pin."""
from flask import Blueprint, g, jsonify

from . import db, media
from .http import login_required

bp = Blueprint("notifications", __name__, url_prefix="/api/notifications")


def notify(conn, user_id: int, actor_id: int | None, kind: str, *, pin_id=None, game_id=None, message="") -> None:
    """Add a notification in the caller's transaction. Nothing happens for your own actions,
    and a like or follow is only announced once per person."""
    if actor_id is not None and actor_id == user_id:
        return
    conn.execute(
        """INSERT INTO notifications (user_id, actor_id, kind, pin_id, game_id, message)
           VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
        (user_id, actor_id, kind, pin_id, game_id, message[:300]),
    )


def unread_count(user_id: int) -> int:
    return db.one("SELECT count(*) AS n FROM notifications WHERE user_id = %s AND read_at IS NULL",
                  (user_id,))["n"]


@bp.get("")
@login_required
def list_notifications():
    rows = db.all(
        """SELECT n.id, n.kind, n.message, n.created_at, n.read_at IS NOT NULL AS read,
                  a.username AS actor, a.avatar_path AS actor_avatar,
                  p.id AS pin_id, p.title AS pin_title, p.image_path,
                  gm.id AS game_id, gm.title AS game_title,
                  (SELECT id FROM pins WHERE game_id = gm.id AND banned_at IS NULL
                   ORDER BY created_at DESC LIMIT 1) AS game_pin
           FROM notifications n
           LEFT JOIN users a ON a.id = n.actor_id
           LEFT JOIN pins p ON p.id = n.pin_id
           LEFT JOIN games gm ON gm.id = n.game_id
           WHERE n.user_id = %s ORDER BY n.created_at DESC, n.id DESC LIMIT 50""",
        (g.user["id"],),
    )
    out = []
    for r in rows:
        out.append({
            "id": r["id"], "kind": r["kind"], "message": r["message"], "read": r["read"],
            "created_at": r["created_at"].isoformat(),
            "actor": r["actor"], "actor_avatar": media.media_url(r["actor_avatar"]),
            "pin": {"id": r["pin_id"], "title": r["pin_title"], "image_url": media.media_url(r["image_path"])}
            if r["pin_id"] else None,
            "game": {"id": r["game_id"], "title": r["game_title"], "pin_id": r["game_pin"]} if r["game_id"] else None,
        })
    return jsonify(notifications=out, unread=unread_count(g.user["id"]))


@bp.get("/unread")
@login_required
def unread():
    return jsonify(unread=unread_count(g.user["id"]))


@bp.post("/read")
@login_required
def mark_read():
    db.execute("UPDATE notifications SET read_at = now() WHERE user_id = %s AND read_at IS NULL", (g.user["id"],))
    return jsonify(unread=0)
