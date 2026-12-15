"""Games and their reviews (rating 1-5 with pros and cons, one review per user per game)."""
from flask import Blueprint, g, jsonify

from . import db
from .http import ApiError, body, login_required, text
from .notifications import notify

bp = Blueprint("games", __name__, url_prefix="/api/games")


@bp.get("/mine")
@login_required
def my_games():
    return jsonify(games=db.all("SELECT id, title FROM games WHERE developer_id = %s ORDER BY title",
                                (g.user["id"],)))


def _game(game_id: int) -> dict:
    game = db.one("SELECT id, title, developer_id FROM games WHERE id = %s", (game_id,))
    if game is None:
        raise ApiError(404, "Game not found.")
    return game


@bp.get("/<int:game_id>/reviews")
def reviews(game_id: int):
    _game(game_id)
    rows = db.all(
        """SELECT r.rating, r.pros, r.cons, r.body, r.updated_at, u.username AS author
           FROM reviews r JOIN users u ON u.id = r.author_id
           WHERE r.game_id = %s ORDER BY r.updated_at DESC""",
        (game_id,),
    )
    for r in rows:
        r["updated_at"] = r["updated_at"].isoformat()
    summary = db.one("SELECT round(avg(rating), 1)::float AS rating, count(*) AS review_count "
                     "FROM reviews WHERE game_id = %s", (game_id,))
    return jsonify(reviews=rows, **summary)


@bp.put("/<int:game_id>/review")
@login_required
def put_review(game_id: int):
    """Create my review, or update it if I already reviewed this game (UNIQUE (game_id, author_id))."""
    game = _game(game_id)
    if game["developer_id"] == g.user["id"]:
        raise ApiError(403, "You cannot rate your own game.")
    data = body()
    rating = data.get("rating")
    if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
        raise ApiError(400, "Rating must be a whole number from 1 to 5.")
    pros = text(data, "pros", max_len=2000)
    cons = text(data, "cons", max_len=2000)
    text_ = text(data, "body", max_len=2000)
    with db.transaction() as conn:
        row = conn.execute(
            """INSERT INTO reviews (game_id, author_id, rating, pros, cons, body) VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (game_id, author_id)
               DO UPDATE SET rating = EXCLUDED.rating, pros = EXCLUDED.pros, cons = EXCLUDED.cons,
                             body = EXCLUDED.body, updated_at = now()
               RETURNING (xmax = 0) AS created""",
            (game_id, g.user["id"], rating, pros, cons, text_),
        ).fetchone()
        if row["created"]:  # a new rating, not an edit of an old one
            notify(conn, game["developer_id"], g.user["id"], "game_review", game_id=game_id, message=f"{rating}/5")
    summary = db.one("SELECT round(avg(rating), 1)::float AS rating, count(*) AS review_count "
                     "FROM reviews WHERE game_id = %s", (game_id,))
    return jsonify(created=row["created"], **summary), 201 if row["created"] else 200
