"""Boards: personal collections of pins. The same pin can be on many boards.
The owner can rename a board, make it private, delete it, and move or remove its pins."""
import psycopg
from flask import Blueprint, g, jsonify

from . import db, media
from .http import ApiError, body, login_required, text
from .pins import query_pins, visible_pin

bp = Blueprint("boards", __name__, url_prefix="/api/boards")


def boards_of(owner_id: int, include_private: bool) -> list[dict]:
    """Boards with pin count and the newest pin as cover (used by "my boards" and profiles)."""
    rows = db.all(
        """SELECT b.id, b.title, b.description, b.is_public,
                  (SELECT count(*) FROM board_pins bp WHERE bp.board_id = b.id) AS pin_count,
                  (SELECT array_agg(c.image_path) FROM (
                       SELECT p.image_path FROM board_pins bp JOIN pins p ON p.id = bp.pin_id
                       WHERE bp.board_id = b.id AND p.banned_at IS NULL
                       ORDER BY bp.added_at DESC, p.id DESC LIMIT 3) c) AS covers,
                  coalesce((SELECT max(bp.added_at) FROM board_pins bp WHERE bp.board_id = b.id), b.created_at) AS updated
           FROM boards b WHERE b.owner_id = %s AND (b.is_public OR %s)
           ORDER BY b.created_at, b.id""",
        (owner_id, include_private),
    )
    for r in rows:
        covers = [media.media_url(c) for c in (r.pop("covers") or [])]
        r["covers"] = covers                       # up to 3 newest pins, for the collage
        r["cover_url"] = covers[0] if covers else None
        r["updated"] = r["updated"].isoformat()  # last time a pin was added
    return rows


@bp.get("")
@login_required
def my_boards():
    return jsonify(boards=boards_of(g.user["id"], include_private=True))


@bp.get("/saved")
@login_required
def saved_pins():
    """Every pin I saved on any of my boards ("Your saved ideas" -> Pins)."""
    return jsonify(pins=query_pins(saved_by=g.user["id"], lim=200))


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
    row["pin_count"], row["cover_url"], row["covers"] = 0, None, []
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
                          "is_public": b["is_public"], "owner": b["owner"],
                          "is_mine": bool(g.user) and b["owner_id"] == g.user["id"]},
                   pins=query_pins(board=board_id, lim=100))


@bp.patch("/<int:board_id>")
@login_required
def edit_board(board_id: int):
    """JSON with any of: title, description, is_public."""
    _board_for(board_id, must_own=True)
    data = body()
    changes = {}
    if "title" in data:
        changes["title"] = text(data, "title", min_len=1, max_len=60)
    if "description" in data:
        changes["description"] = text(data, "description", max_len=500)
    if "is_public" in data:
        if not isinstance(data["is_public"], bool):
            raise ApiError(400, "is_public must be true or false.")
        changes["is_public"] = data["is_public"]
    if changes:
        cols = ", ".join(f"{k} = %({k})s" for k in changes)  # keys come from the fixed list above
        try:
            db.execute(f"UPDATE boards SET {cols} WHERE id = %(id)s", changes | {"id": board_id})
        except psycopg.errors.UniqueViolation:
            raise ApiError(409, "You already have a board with that name.") from None
    row = db.one("SELECT id, title, description, is_public FROM boards WHERE id = %s", (board_id,))
    return jsonify(board=row)


@bp.delete("/<int:board_id>")
@login_required
def delete_board(board_id: int):
    """Deletes the board only; the pins themselves stay (ON DELETE CASCADE on board_pins)."""
    _board_for(board_id, must_own=True)
    db.execute("DELETE FROM boards WHERE id = %s", (board_id,))
    return jsonify(ok=True)


@bp.put("/<int:board_id>/pins/<int:pin_id>")
@login_required
def add_pin(board_id: int, pin_id: int):
    _board_for(board_id, must_own=True)
    visible_pin(pin_id)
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


@bp.post("/<int:board_id>/pins/<int:pin_id>/move")
@login_required
def move_pin(board_id: int, pin_id: int):
    """JSON {"to": other_board_id}: moves the pin from this board to another board of mine."""
    to = body().get("to")
    if not isinstance(to, int) or isinstance(to, bool):
        raise ApiError(400, "Choose the board to move the pin to.")
    if to == board_id:
        raise ApiError(400, "The pin is already on this board.")
    _board_for(board_id, must_own=True)
    _board_for(to, must_own=True)
    with db.transaction() as conn:
        gone = conn.execute("DELETE FROM board_pins WHERE board_id = %s AND pin_id = %s RETURNING pin_id",
                            (board_id, pin_id)).fetchone()
        if gone is None:
            raise ApiError(404, "That pin is not on this board.")
        conn.execute("INSERT INTO board_pins (board_id, pin_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (to, pin_id))
    return jsonify(ok=True)
