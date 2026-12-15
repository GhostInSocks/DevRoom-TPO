"""Pins: browse/search, detail, upload (with game + tags), editing and deleting your own
pins, and serving the image files."""
import logging
import os
import re

import psycopg

from flask import Blueprint, current_app, g, jsonify, request, send_from_directory

from . import db, media
from .http import ApiError, body, like_pattern, login_required, text
from .notifications import notify

bp = Blueprint("pins", __name__)
log = logging.getLogger("devroom.pins")

CATEGORIES = ["Pixel art", "Environments", "Game UI", "Character design", "Level design", "3D voxel"]
TAG_RE = re.compile(r"^[a-z0-9][a-z0-9 \-]{0,29}$")
MEDIA_RE = re.compile(r"^[0-9a-f]{32}\.(png|jpg|gif|webp)$")

# One query used by the list and the detail view. Parameters:
#   uid   current user id (or NULL) -> "saved" and "liked" flags
#   pid   a single pin id (or NULL)
#   banned  true = also return banned pins (only for their author's own profile and moderators)
#   cat, q, fol, board, author, saved_by, lim, off  filters for the list
PIN_SQL = """
SELECT p.id, p.title, p.description, p.category, p.image_path, p.width, p.height, p.created_at,
       u.username AS author, u.avatar_path AS author_avatar,
       g.id AS game_id, g.title AS game_title,
       COALESCE((SELECT array_agg(t.name ORDER BY t.name) FROM pin_tags pt JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.pin_id = p.id), '{}') AS tags,
       r.avg_rating, r.review_count,
       (SELECT count(*) FROM comments c WHERE c.pin_id = p.id) AS comment_count,
       (SELECT count(*) FROM pin_likes l WHERE l.pin_id = p.id) AS like_count,
       EXISTS (SELECT 1 FROM pin_likes l WHERE l.pin_id = p.id AND l.user_id = %(uid)s) AS liked,
       p.banned_at IS NOT NULL AS banned, p.ban_reason, p.author_id,
       EXISTS (SELECT 1 FROM board_pins bp JOIN boards b ON b.id = bp.board_id
               WHERE bp.pin_id = p.id AND b.owner_id = %(uid)s) AS saved
FROM pins p
JOIN users u ON u.id = p.author_id
LEFT JOIN games g ON g.id = p.game_id
LEFT JOIN LATERAL (SELECT round(avg(rating), 1)::float AS avg_rating, count(*) AS review_count
                   FROM reviews WHERE game_id = p.game_id) r ON true
WHERE (%(pid)s::bigint IS NULL OR p.id = %(pid)s)
  AND (p.banned_at IS NULL OR %(banned)s)
  AND (%(cat)s::text IS NULL OR p.category = %(cat)s)
  AND (%(q)s::text IS NULL OR p.title ILIKE %(q)s OR u.username ILIKE %(q)s OR g.title ILIKE %(q)s
       OR EXISTS (SELECT 1 FROM pin_tags pt JOIN tags t ON t.id = pt.tag_id
                  WHERE pt.pin_id = p.id AND t.name ILIKE %(q)s))
  AND (%(fol)s::bigint IS NULL OR p.author_id IN (SELECT followee_id FROM follows WHERE follower_id = %(fol)s))
  AND (%(board)s::bigint IS NULL OR p.id IN (SELECT pin_id FROM board_pins WHERE board_id = %(board)s))
  AND (%(author)s::bigint IS NULL OR p.author_id = %(author)s)
  AND (%(saved_by)s::bigint IS NULL OR p.id IN (SELECT bp.pin_id FROM board_pins bp JOIN boards b ON b.id = bp.board_id
                                                WHERE b.owner_id = %(saved_by)s))
ORDER BY p.created_at DESC, p.id DESC
LIMIT %(lim)s OFFSET %(off)s
"""


def pin_json(row: dict) -> dict:
    out = {k: row[k] for k in ("id", "title", "description", "category", "width", "height", "author",
                               "tags", "comment_count", "saved", "like_count", "liked", "banned")}
    if row["banned"]:
        out["ban_reason"] = row["ban_reason"]
    out["author_id"] = row["author_id"]  # removed again by the views, used by can_see()
    out["image_url"] = media.media_url(row["image_path"])
    out["author_avatar"] = media.media_url(row["author_avatar"])
    out["created_at"] = row["created_at"].isoformat()
    out["game"] = ({"id": row["game_id"], "title": row["game_title"],
                    "rating": row["avg_rating"], "review_count": row["review_count"]}
                   if row["game_id"] else None)
    return out


def query_pins(**kw) -> list[dict]:
    """Pins as JSON dicts. The internal author_id is kept only with keep_ids=True."""
    keep = kw.pop("keep_ids", False)
    params = {"uid": g.user["id"] if g.user else None, "pid": None, "cat": None, "q": None,
              "fol": None, "board": None, "author": None, "saved_by": None, "banned": False, "lim": 60, "off": 0} | kw
    pins = [pin_json(r) for r in db.all(PIN_SQL, params)]
    if not keep:
        for p in pins:
            p.pop("author_id")
    return pins


def _int_arg(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return min(max(int(request.args.get(name, default)), lo), hi)
    except ValueError:
        raise ApiError(400, f"{name} must be a number.") from None


@bp.get("/api/pins")
def list_pins():
    cat = request.args.get("category") or None
    if cat and cat not in CATEGORIES:
        raise ApiError(400, "Unknown category.")
    q = (request.args.get("q") or "").strip()[:100]
    fol = None
    if request.args.get("following") == "1":
        if g.user is None:
            raise ApiError(401, "Log in to see pins from people you follow.")
        fol = g.user["id"]
    pins = query_pins(cat=cat, q=like_pattern(q) if q else None, fol=fol,
                      lim=_int_arg("limit", 60, 1, 100), off=_int_arg("offset", 0, 0, 100_000))
    return jsonify(pins=pins, categories=CATEGORIES)


def can_see(pin_row: dict | None) -> bool:
    """A banned pin is visible only to its author and to moderators."""
    if pin_row is None:
        return False
    if not pin_row.get("banned"):
        return True
    return bool(g.user) and (g.user["id"] == pin_row["author_id"] or g.user["is_admin"])


def visible_pin(pin_id: int) -> dict:
    """The pin's row for actions (like, comment, save, report); 404 if it does not exist or is hidden."""
    row = db.one("SELECT id, author_id, title, banned_at IS NOT NULL AS banned FROM pins WHERE id = %s", (pin_id,))
    if not can_see(row):
        raise ApiError(404, "Pin not found.")
    return row


@bp.get("/api/pins/<int:pin_id>")
def get_pin(pin_id: int):
    rows = query_pins(pid=pin_id, lim=1, banned=True, keep_ids=True)
    if not rows or not can_see(rows[0]):
        raise ApiError(404, "Pin not found.")
    pin = rows[0]
    pin.pop("author_id")
    uid = g.user["id"] if g.user else None
    extra = db.one(
        """SELECT (SELECT count(*) FROM follows f WHERE f.followee_id = u.id) AS followers,
                  EXISTS (SELECT 1 FROM follows f WHERE f.followee_id = u.id AND f.follower_id = %(uid)s) AS following,
                  (SELECT coalesce(array_agg(bp.board_id), '{}') FROM board_pins bp JOIN boards b ON b.id = bp.board_id
                   WHERE bp.pin_id = p.id AND b.owner_id = %(uid)s) AS my_board_ids
           FROM pins p JOIN users u ON u.id = p.author_id WHERE p.id = %(pid)s""",
        {"uid": uid, "pid": pin_id},
    )
    pin["author_followers"] = extra["followers"]
    pin["author_following"] = extra["following"]
    pin["my_board_ids"] = extra["my_board_ids"]
    pin["is_mine"] = bool(g.user) and g.user["username"] == pin["author"]
    pin["reported"] = bool(uid) and db.one("SELECT 1 FROM pin_reports WHERE pin_id = %s AND reporter_id = %s",
                                            (pin_id, uid)) is not None
    if pin["game"]:
        mine = db.one("SELECT rating, pros, cons, body FROM reviews WHERE game_id = %s AND author_id = %s",
                      (pin["game"]["id"], uid)) if uid else None
        pin["game"]["my_review"] = mine
        dev = db.one("SELECT developer_id FROM games WHERE id = %s", (pin["game"]["id"],))
        pin["game"]["is_mine"] = uid is not None and dev["developer_id"] == uid
    return jsonify(pin=pin)


def _parse_tags(raw: str) -> list[str]:
    tags = []
    for t in raw.split(","):
        t = re.sub(r"\s+", " ", t.strip().lstrip("#").lower())
        if not t:
            continue
        if not TAG_RE.match(t):
            raise ApiError(400, f"Tag \"{t[:30]}\" may use only letters, numbers, spaces and dashes (max 30).")
        if t not in tags:
            tags.append(t)
    if len(tags) > 10:
        raise ApiError(400, "At most 10 tags.")
    return tags


@bp.post("/api/pins")
@login_required
def create_pin():
    """multipart/form-data: image, title, description, category, tags (comma separated),
    and either game_id (one of my games) or new_game (title of a new game)."""
    f = request.form
    title = f.get("title", "").strip()
    if not 1 <= len(title) <= 100:
        raise ApiError(400, "Title is required (max 100 characters).")
    description = f.get("description", "").strip()
    if len(description) > 2000:
        raise ApiError(400, "Description is too long (max 2000 characters).")
    category = f.get("category", "")
    if category not in CATEGORIES:
        raise ApiError(400, "Choose a category.")
    tags = _parse_tags(f.get("tags", ""))

    data, ext, width, height = media.read_image(request.files.get("image"),
                                                current_app.config["MAX_IMAGE_BYTES"])

    game_id_raw, new_game = f.get("game_id", "").strip(), f.get("new_game", "").strip()
    if not game_id_raw and not new_game:
        raise ApiError(400, "Choose one of your games or name a new one.")
    if new_game and len(new_game) > 100:
        raise ApiError(400, "Game title is too long (max 100 characters).")

    upload_dir = media.upload_dir()
    name = media.new_name(ext)  # random name: no path tricks, no guessing
    tmp = upload_dir / (name + ".part")
    tmp.write_bytes(data)
    try:
        with db.transaction() as conn:
            uid = g.user["id"]
            if game_id_raw:
                game = conn.execute("SELECT id FROM games WHERE id = %s AND developer_id = %s",
                                    (int(game_id_raw) if game_id_raw.isdigit() else -1, uid)).fetchone()
                if game is None:
                    raise ApiError(404, "Game not found among your games.")
                game_id = game["id"]
            else:
                game_id = conn.execute("INSERT INTO games (developer_id, title) VALUES (%s, %s) RETURNING id",
                                       (uid, new_game)).fetchone()["id"]
            pin_id = conn.execute(
                """INSERT INTO pins (author_id, game_id, image_path, width, height, title, description, category)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (uid, game_id, name, width, height, title, description, category),
            ).fetchone()["id"]
            _set_tags(conn, pin_id, tags)
        os.replace(tmp, upload_dir / name)  # file appears only once the database row exists
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    log.info("pin created id=%s user=%s bytes=%s", pin_id, g.user["id"], len(data))
    return jsonify(pin=query_pins(pid=pin_id, lim=1, banned=True)[0]), 201


def _set_tags(conn, pin_id: int, tags: list[str]) -> None:
    conn.execute("DELETE FROM pin_tags WHERE pin_id = %s", (pin_id,))
    for t in tags:
        tag_id = conn.execute(
            "INSERT INTO tags (name) VALUES (%s) ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id",
            (t,),
        ).fetchone()["id"]
        conn.execute("INSERT INTO pin_tags (pin_id, tag_id) VALUES (%s, %s)", (pin_id, tag_id))


def _own_pin(conn, pin_id: int) -> dict:
    pin = conn.execute("SELECT id, author_id, image_path FROM pins WHERE id = %s FOR UPDATE", (pin_id,)).fetchone()
    if pin is None:
        raise ApiError(404, "Pin not found.")
    if pin["author_id"] != g.user["id"]:
        raise ApiError(403, "You can only change your own pins.")
    return pin


@bp.patch("/api/pins/<int:pin_id>")
@login_required
def edit_pin(pin_id: int):
    """JSON with any of: title, description, category, tags (list or comma separated),
    game_id (one of my games) or new_game (title of a new game). Only the given fields change."""
    data = body()
    changes = {}
    if "title" in data:
        changes["title"] = text(data, "title", min_len=1, max_len=100)
    if "description" in data:
        changes["description"] = text(data, "description", max_len=2000)
    if "category" in data:
        if data["category"] not in CATEGORIES:
            raise ApiError(400, "Choose a category.")
        changes["category"] = data["category"]
    tags = None
    if "tags" in data:
        raw = data["tags"]
        if isinstance(raw, list) and all(isinstance(t, str) for t in raw):
            raw = ",".join(raw)
        if not isinstance(raw, str):
            raise ApiError(400, "Tags must be text.")
        tags = _parse_tags(raw)
    new_game = text(data, "new_game", max_len=100) if "new_game" in data else ""

    with db.transaction() as conn:
        _own_pin(conn, pin_id)
        uid = g.user["id"]
        if new_game:
            changes["game_id"] = conn.execute("INSERT INTO games (developer_id, title) VALUES (%s, %s) RETURNING id",
                                              (uid, new_game)).fetchone()["id"]
        elif "game_id" in data:
            gid = data["game_id"]
            if not isinstance(gid, int) or isinstance(gid, bool):
                raise ApiError(400, "game_id must be a number.")
            if conn.execute("SELECT 1 FROM games WHERE id = %s AND developer_id = %s", (gid, uid)).fetchone() is None:
                raise ApiError(404, "Game not found among your games.")
            changes["game_id"] = gid
        if changes:
            cols = ", ".join(f"{k} = %({k})s" for k in changes)  # keys come from the fixed list above
            conn.execute(f"UPDATE pins SET {cols} WHERE id = %(id)s", changes | {"id": pin_id})
        if tags is not None:
            _set_tags(conn, pin_id, tags)
    log.info("pin edited id=%s user=%s fields=%s", pin_id, g.user["id"], sorted(changes) + (["tags"] if tags is not None else []))
    return jsonify(pin=query_pins(pid=pin_id, lim=1, banned=True)[0])


@bp.delete("/api/pins/<int:pin_id>")
@login_required
def delete_pin(pin_id: int):
    """Deletes the pin with its comments, votes and board entries (ON DELETE CASCADE), then the file."""
    with db.transaction() as conn:
        pin = _own_pin(conn, pin_id)
        conn.execute("DELETE FROM pins WHERE id = %s", (pin_id,))
    media.remove(pin["image_path"])  # only after the row is really gone
    log.info("pin deleted id=%s user=%s", pin_id, g.user["id"])
    return jsonify(ok=True)


def _like_state(pin_id: int) -> dict:
    return db.one("""SELECT (SELECT count(*) FROM pin_likes WHERE pin_id = %(p)s) AS like_count,
                            EXISTS (SELECT 1 FROM pin_likes WHERE pin_id = %(p)s AND user_id = %(u)s) AS liked""",
                  {"p": pin_id, "u": g.user["id"]})


@bp.put("/api/pins/<int:pin_id>/like")
@login_required
def like(pin_id: int):
    pin = visible_pin(pin_id)
    with db.transaction() as conn:
        added = conn.execute("INSERT INTO pin_likes (pin_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                             (pin_id, g.user["id"])).rowcount
        if added:
            notify(conn, pin["author_id"], g.user["id"], "pin_like", pin_id=pin_id)
    return jsonify(**_like_state(pin_id))


@bp.delete("/api/pins/<int:pin_id>/like")
@login_required
def unlike(pin_id: int):
    visible_pin(pin_id)
    db.execute("DELETE FROM pin_likes WHERE pin_id = %s AND user_id = %s", (pin_id, g.user["id"]))
    return jsonify(**_like_state(pin_id))


@bp.post("/api/pins/<int:pin_id>/report")
@login_required
def report(pin_id: int):
    """Report a pin to the moderators, once per user per pin."""
    pin = visible_pin(pin_id)
    if pin["author_id"] == g.user["id"]:
        raise ApiError(400, "You cannot report your own pin.")
    reason = text(body(), "reason", min_len=1, max_len=300, label="Reason")
    try:
        db.execute("INSERT INTO pin_reports (pin_id, reporter_id, reason) VALUES (%s, %s, %s)",
                   (pin_id, g.user["id"], reason))
    except psycopg.errors.UniqueViolation:
        raise ApiError(409, "You already reported this pin. Thanks, a moderator will look at it.") from None
    log.info("pin reported id=%s by=%s", pin_id, g.user["id"])
    return jsonify(ok=True), 201


@bp.get("/media/<name>")
def serve_media(name: str):
    if not MEDIA_RE.match(name):
        raise ApiError(404, "Not found.")
    resp = send_from_directory(current_app.config["UPLOAD_DIR"], name, max_age=86400)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp
