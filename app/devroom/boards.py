"""Boards: personal collections of pins. The same pin can be on many boards."""
import psycopg
from flask import Blueprint, g, jsonify

from . import db
from .http import ApiError, body, login_required, text
from .pins import query_pins

bp = Blueprint("boards", __name__, url_prefix="/api/boards")


@bp.get("")
@login_required
def my_boards():
    rows = db.all(
        """SELECT b.id, b.title, b.description, b.is_public,
                  (SELECT count(*) FROM board_pins bp WHERE bp.board_id = b.id) AS pin_count,
                  (SELECT p.image_path FROM board_pins bp JOIN pins p ON p.id = bp.pin_id
                   WHERE bp.board_id = b.id ORDER BY bp.added_at DESC LIMIT 1) AS cover
           FROM boards b WHERE b.owner_id = %s ORDER BY b.created_at, b.id""",
        (g.user["id"],),
    )
    for r in rows:
        r["cover_url"] = "/media/" + r.pop("cover") if r["cover"] else None
    return jsonify(boards=rows)


@bp.post("")
@login_required
def create_board():
    data = body()
    title = text(data, "title", min_len=1, max_len=60)
    description = text(data, "description", max_len=500)
    is_public = data.get("is_public", True) is not False
    try:
        row = db.one(
            """INSERT INTO boards (owner_id, title, description, is_public) VALUES (%s, %s, %s, %s)
               RETURNING id, title, description, is_public""",
            (g.user["id"], title, description, is_public),
        )
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, "You already have a board with that name.") from None
    row["pin_count"], row["cover_url"] = 0, None
    return jsonify(board=row), 201


def _board_for(board_id: int, *, must_own: bool) -> dict:
    b = db.one("SELECT b.*, u.username AS owner FROM boards b JOIN users u ON u.id = b.owner_id WHERE b.id = %s",
               (board_id,))
    uid = g.user["id"] if g.user else None
    # A private board looks exactly like a missing one to everybody except its owner.
    if b is None or (b["owner_id"] != uid and (must_own or not b["is_public"])):
        raise ApiError(404, "Board not found.")
    return b


@bp.get("/<int:board_id>")
def get_board(board_id: int):
    b = _board_for(board_id, must_own=False)
    return jsonify(board={"id": b["id"], "title": b["title"], "description": b["description"],
                          "is_public": b["is_public"], "owner": b["owner"]},
                   pins=query_pins(board=board_id, lim=100))


@bp.put("/<int:board_id>/pins/<int:pin_id>")
@login_required
def add_pin(board_id: int, pin_id: int):
    _board_for(board_id, must_own=True)
    try:
        db.execute("INSERT INTO board_pins (board_id, pin_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                   (board_id, pin_id))
    except psycopg.errors.ForeignKeyViolation:
        raise ApiError(404, "Pin not found.") from None
    return jsonify(ok=True)


@bp.delete("/<int:board_id>/pins/<int:pin_id>")
@login_required
def remove_pin(board_id: int, pin_id: int):
    _board_for(board_id, must_own=True)
    db.execute("DELETE FROM board_pins WHERE board_id = %s AND pin_id = %s", (board_id, pin_id))
    return jsonify(ok=True)
