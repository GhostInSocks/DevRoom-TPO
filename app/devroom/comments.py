"""Spatial comments: a thread starts at a relative (x, y) spot on a pin's image,
replies go one level deep, users vote (thumbs up), the pin's author marks threads resolved."""
import psycopg
from flask import Blueprint, g, jsonify

from . import db
from .http import ApiError, body, login_required, text
from .notifications import notify
from .pins import visible_pin

bp = Blueprint("comments", __name__, url_prefix="/api")

COMMENTS_SQL = """
SELECT c.id, c.parent_id, c.x, c.y, c.body, c.resolved, c.created_at, u.username AS author,
       (SELECT count(*) FROM comment_votes v WHERE v.comment_id = c.id) AS votes,
       EXISTS (SELECT 1 FROM comment_votes v WHERE v.comment_id = c.id AND v.user_id = %(uid)s) AS my_vote
FROM comments c JOIN users u ON u.id = c.author_id
WHERE c.pin_id = %(pin)s
ORDER BY c.created_at, c.id
"""


def _comment_json(r: dict) -> dict:
    out = dict(r)
    out["created_at"] = r["created_at"].isoformat()
    return out


@bp.get("/pins/<int:pin_id>/comments")
def list_comments(pin_id: int):
    visible_pin(pin_id)
    rows = db.all(COMMENTS_SQL, {"uid": g.user["id"] if g.user else None, "pin": pin_id})
    threads, by_id = [], {}
    for r in rows:
        c = _comment_json(r)
        if c["parent_id"] is None:
            c["number"] = len(threads) + 1  # the marker number shown on the image
            c["replies"] = []
            threads.append(c)
            by_id[c["id"]] = c
        else:
            by_id[c["parent_id"]]["replies"].append(c)
    return jsonify(threads=threads)


def _coord(data: dict, key: str) -> float:
    v = data.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
        raise ApiError(400, f"{key} must be a number between 0 and 1.")
    return float(v)


@bp.post("/pins/<int:pin_id>/comments")
@login_required
def create_comment(pin_id: int):
    data = body()
    pin = visible_pin(pin_id)
    text_ = text(data, "body", min_len=1, max_len=2000, label="Comment")
    parent_id = data.get("parent_id")
    parent = None
    if parent_id is None:  # new thread on a spot of the image
        x, y = _coord(data, "x"), _coord(data, "y")
    else:  # reply: must target a thread (top-level comment) on the same pin
        parent = db.one("SELECT pin_id, parent_id, author_id FROM comments WHERE id = %s",
                        (parent_id if isinstance(parent_id, int) else -1,))
        if parent is None or parent["pin_id"] != pin_id:
            raise ApiError(404, "Thread not found.")
        if parent["parent_id"] is not None:
            raise ApiError(400, "Reply to the thread, not to a reply.")
        x = y = None
    try:
        with db.transaction() as conn:
            row = conn.execute(
                """INSERT INTO comments (pin_id, author_id, parent_id, x, y, body)
                   VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
                (pin_id, g.user["id"], parent_id, x, y, text_),
            ).fetchone()
            excerpt = text_ if len(text_) <= 120 else text_[:117] + "..."
            notify(conn, pin["author_id"], g.user["id"], "pin_comment", pin_id=pin_id, message=excerpt)
            if parent and parent["author_id"] != pin["author_id"]:  # the pin author already got one
                notify(conn, parent["author_id"], g.user["id"], "comment_reply", pin_id=pin_id, message=excerpt)
    except psycopg.errors.ForeignKeyViolation:
        raise ApiError(404, "Pin not found.") from None
    return jsonify(id=row["id"]), 201


@bp.post("/comments/<int:comment_id>/vote")
@login_required
def toggle_vote(comment_id: int):
    """Thumbs up, or take it back if already given. One vote per user per comment
    (the PRIMARY KEY on comment_votes guarantees it even under concurrent clicks)."""
    c = db.one("SELECT author_id FROM comments WHERE id = %s", (comment_id,))
    if c is None:
        raise ApiError(404, "Comment not found.")
    if c["author_id"] == g.user["id"]:
        raise ApiError(403, "You cannot vote for your own comment.")
    with db.transaction() as conn:
        removed = conn.execute("DELETE FROM comment_votes WHERE comment_id = %s AND user_id = %s",
                               (comment_id, g.user["id"])).rowcount
        if not removed:
            conn.execute("INSERT INTO comment_votes (comment_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                         (comment_id, g.user["id"]))
        votes = conn.execute("SELECT count(*) AS n FROM comment_votes WHERE comment_id = %s",
                             (comment_id,)).fetchone()["n"]
    return jsonify(votes=votes, my_vote=not removed)


@bp.post("/comments/<int:comment_id>/resolve")
@login_required
def toggle_resolved(comment_id: int):
    c = db.one("""SELECT c.parent_id, p.author_id AS pin_author FROM comments c JOIN pins p ON p.id = c.pin_id
                  WHERE c.id = %s""", (comment_id,))
    if c is None:
        raise ApiError(404, "Comment not found.")
    if c["parent_id"] is not None:
        raise ApiError(400, "Only a thread can be resolved, not a reply.")
    if c["pin_author"] != g.user["id"]:
        raise ApiError(403, "Only the author of the pin can resolve feedback.")
    row = db.one("UPDATE comments SET resolved = NOT resolved WHERE id = %s RETURNING resolved", (comment_id,))
    return jsonify(resolved=row["resolved"])
