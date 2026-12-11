"""Pins: browse/search, detail, upload (with game + tags) and serving the image files."""
import logging
import os
import re
import secrets
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, request, send_from_directory

from . import db
from .http import ApiError, like_pattern, login_required
from .images import sniff

bp = Blueprint("pins", __name__)
log = logging.getLogger("devroom.pins")

CATEGORIES = ["Pixel art", "Environments", "Game UI", "Character design", "Level design", "3D voxel"]
TAG_RE = re.compile(r"^[a-z0-9][a-z0-9 \-]{0,29}$")
MEDIA_RE = re.compile(r"^[0-9a-f]{32}\.(png|jpg|gif|webp)$")

# One query used by the list and the detail view. Parameters:
#   uid   current user id (or NULL) -> "saved" flag
#   pid   a single pin id (or NULL)
#   cat, q, fol, board, lim, off  filters for the list
PIN_SQL = """
SELECT p.id, p.title, p.description, p.category, p.image_path, p.width, p.height, p.created_at,
       u.username AS author,
       g.id AS game_id, g.title AS game_title,
       COALESCE((SELECT array_agg(t.name ORDER BY t.name) FROM pin_tags pt JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.pin_id = p.id), '{}') AS tags,
       r.avg_rating, r.review_count,
       (SELECT count(*) FROM comments c WHERE c.pin_id = p.id) AS comment_count,
       EXISTS (SELECT 1 FROM board_pins bp JOIN boards b ON b.id = bp.board_id
               WHERE bp.pin_id = p.id AND b.owner_id = %(uid)s) AS saved
FROM pins p
JOIN users u ON u.id = p.author_id
LEFT JOIN games g ON g.id = p.game_id
LEFT JOIN LATERAL (SELECT round(avg(rating), 1)::float AS avg_rating, count(*) AS review_count
                   FROM reviews WHERE game_id = p.game_id) r ON true
WHERE (%(pid)s::bigint IS NULL OR p.id = %(pid)s)
  AND (%(cat)s::text IS NULL OR p.category = %(cat)s)
  AND (%(q)s::text IS NULL OR p.title ILIKE %(q)s OR u.username ILIKE %(q)s OR g.title ILIKE %(q)s
       OR EXISTS (SELECT 1 FROM pin_tags pt JOIN tags t ON t.id = pt.tag_id
                  WHERE pt.pin_id = p.id AND t.name ILIKE %(q)s))
  AND (%(fol)s::bigint IS NULL OR p.author_id IN (SELECT followee_id FROM follows WHERE follower_id = %(fol)s))
  AND (%(board)s::bigint IS NULL OR p.id IN (SELECT pin_id FROM board_pins WHERE board_id = %(board)s))
ORDER BY p.created_at DESC, p.id DESC
LIMIT %(lim)s OFFSET %(off)s
"""


def pin_json(row: dict) -> dict:
    out = {k: row[k] for k in ("id", "title", "description", "category", "width", "height", "author",
                               "tags", "comment_count", "saved")}
    out["image_url"] = "/media/" + row["image_path"]
    out["created_at"] = row["created_at"].isoformat()
    out["game"] = ({"id": row["game_id"], "title": row["game_title"],
                    "rating": row["avg_rating"], "review_count": row["review_count"]}
                   if row["game_id"] else None)
    return out


def query_pins(**kw) -> list[dict]:
    params = {"uid": g.user["id"] if g.user else None, "pid": None, "cat": None, "q": None,
              "fol": None, "board": None, "lim": 60, "off": 0} | kw
    return [pin_json(r) for r in db.all(PIN_SQL, params)]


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


@bp.get("/api/pins/<int:pin_id>")
def get_pin(pin_id: int):
    rows = query_pins(pid=pin_id, lim=1)
    if not rows:
        raise ApiError(404, "Pin not found.")
    pin = rows[0]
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

    upload = request.files.get("image")
    if upload is None or not upload.filename:
        raise ApiError(400, "Choose an image to upload.")
    data = upload.read(current_app.config["MAX_IMAGE_BYTES"] + 1)
    if len(data) > current_app.config["MAX_IMAGE_BYTES"]:
        raise ApiError(413, "Image is too large (max 10 MB).")
    info = sniff(data)  # real type from the file header, not from the name
    if info is None:
        raise ApiError(415, "Only PNG, JPG, GIF or WebP images are supported.")
    ext, width, height = info

    game_id_raw, new_game = f.get("game_id", "").strip(), f.get("new_game", "").strip()
    if not game_id_raw and not new_game:
        raise ApiError(400, "Choose one of your games or name a new one.")
    if new_game and len(new_game) > 100:
        raise ApiError(400, "Game title is too long (max 100 characters).")

    upload_dir = Path(current_app.config["UPLOAD_DIR"])
    upload_dir.mkdir(parents=True, exist_ok=True)
    name = f"{secrets.token_hex(16)}.{ext}"  # random name: no path tricks, no guessing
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
            for t in tags:
                tag_id = conn.execute(
                    "INSERT INTO tags (name) VALUES (%s) ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id",
                    (t,),
                ).fetchone()["id"]
                conn.execute("INSERT INTO pin_tags (pin_id, tag_id) VALUES (%s, %s)", (pin_id, tag_id))
        os.replace(tmp, upload_dir / name)  # file appears only once the database row exists
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    log.info("pin created id=%s user=%s bytes=%s", pin_id, g.user["id"], len(data))
    return jsonify(pin=query_pins(pid=pin_id, lim=1)[0]), 201


@bp.get("/media/<name>")
def media(name: str):
    if not MEDIA_RE.match(name):
        raise ApiError(404, "Not found.")
    resp = send_from_directory(current_app.config["UPLOAD_DIR"], name, max_age=86400)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp
