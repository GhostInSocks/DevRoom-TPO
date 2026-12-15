"""Moderation: reported pins, banning and unbanning (moderators only).

Make someone a moderator from the server:
    python3 -m devroom.admin grant <username>      (revoke <username> takes it back)
"""
import functools
import logging
import sys

import psycopg
from flask import Blueprint, g, jsonify

from . import config, db, media
from .http import ApiError, body, login_required, text
from .notifications import notify

bp = Blueprint("admin", __name__, url_prefix="/api/admin")
log = logging.getLogger("devroom.admin")


def admin_required(view):
    @functools.wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not g.user["is_admin"]:
            raise ApiError(403, "Only moderators can do that.")
        return view(*args, **kwargs)

    return wrapped


@bp.get("/reports")
@admin_required
def reports():
    """Open reports (pins that are reported and not banned yet) and the banned pins."""
    open_ = db.all(
        """SELECT p.id, p.title, p.image_path, u.username AS author, count(r.*) AS reports,
                  array_agg(r.reason ORDER BY r.created_at) AS reasons, max(r.created_at) AS last_report
           FROM pin_reports r JOIN pins p ON p.id = r.pin_id JOIN users u ON u.id = p.author_id
           WHERE p.banned_at IS NULL
           GROUP BY p.id, u.username ORDER BY count(r.*) DESC, max(r.created_at) DESC""")
    banned = db.all(
        """SELECT p.id, p.title, p.image_path, u.username AS author, p.ban_reason, p.banned_at
           FROM pins p JOIN users u ON u.id = p.author_id WHERE p.banned_at IS NOT NULL
           ORDER BY p.banned_at DESC LIMIT 100""")
    for r in open_:
        r["image_url"] = media.media_url(r.pop("image_path"))
        r["last_report"] = r["last_report"].isoformat()
    for r in banned:
        r["image_url"] = media.media_url(r.pop("image_path"))
        r["banned_at"] = r["banned_at"].isoformat()
    return jsonify(reports=open_, banned=banned)


def _pin(conn, pin_id: int) -> dict:
    pin = conn.execute("SELECT id, author_id, banned_at FROM pins WHERE id = %s FOR UPDATE", (pin_id,)).fetchone()
    if pin is None:
        raise ApiError(404, "Pin not found.")
    return pin


@bp.post("/pins/<int:pin_id>/ban")
@admin_required
def ban(pin_id: int):
    reason = text(body(), "reason", min_len=1, max_len=300, label="Reason")
    with db.transaction() as conn:
        pin = _pin(conn, pin_id)
        if pin["banned_at"] is not None:
            raise ApiError(409, "This pin is already banned.")
        conn.execute("UPDATE pins SET banned_at = now(), ban_reason = %s WHERE id = %s", (reason, pin_id))
        conn.execute("DELETE FROM pin_reports WHERE pin_id = %s", (pin_id,))
        notify(conn, pin["author_id"], None, "pin_banned", pin_id=pin_id, message=reason)
    log.warning("pin banned id=%s by=%s reason=%r", pin_id, g.user["id"], reason)
    return jsonify(ok=True)


@bp.post("/pins/<int:pin_id>/unban")
@admin_required
def unban(pin_id: int):
    with db.transaction() as conn:
        _pin(conn, pin_id)
        conn.execute("UPDATE pins SET banned_at = NULL, ban_reason = NULL WHERE id = %s", (pin_id,))
        conn.execute("DELETE FROM notifications WHERE pin_id = %s AND kind = 'pin_banned'", (pin_id,))
    log.warning("pin unbanned id=%s by=%s", pin_id, g.user["id"])
    return jsonify(ok=True)


@bp.post("/pins/<int:pin_id>/dismiss")
@admin_required
def dismiss(pin_id: int):
    """The reports were not justified: remove them, the pin stays."""
    db.execute("DELETE FROM pin_reports WHERE pin_id = %s", (pin_id,))
    return jsonify(ok=True)


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("grant", "revoke"):
        print("usage: python3 -m devroom.admin grant|revoke <username>")
        return 2
    with psycopg.connect(config.load()["DATABASE_URL"]) as conn:
        n = conn.execute("UPDATE users SET is_admin = %s WHERE lower(username) = lower(%s)",
                         (argv[0] == "grant", argv[1])).rowcount
    print(f"{argv[1]} is {'now' if argv[0] == 'grant' else 'no longer'} a moderator" if n else "no such user")
    return 0 if n else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
