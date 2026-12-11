"""Grey-box: the database itself refuses bad data, even if the app had a bug."""
import psycopg
import pytest


@pytest.fixture
def ids(app, sql):
    u1 = sql.execute("INSERT INTO users (username, email, password_hash) VALUES ('alice', 'a@x.si', 'h') RETURNING id").fetchone()[0]
    u2 = sql.execute("INSERT INTO users (username, email, password_hash) VALUES ('bobby', 'b@x.si', 'h') RETURNING id").fetchone()[0]
    g = sql.execute("INSERT INTO games (developer_id, title) VALUES (%s, 'G') RETURNING id", (u1,)).fetchone()[0]
    p = sql.execute("INSERT INTO pins (author_id, game_id, image_path, width, height, title) VALUES (%s, %s, 'a.png', 1, 1, 'P') RETURNING id", (u1, g)).fetchone()[0]
    c = sql.execute("INSERT INTO comments (pin_id, author_id, x, y, body) VALUES (%s, %s, 0.5, 0.5, 'c') RETURNING id", (p, u2)).fetchone()[0]
    return {"u1": u1, "u2": u2, "g": g, "p": p, "c": c}


@pytest.mark.parametrize("x, y", [(1.5, 0.5), (0.5, -0.01)])
def test_check_coordinates_between_0_and_1(sql, ids, x, y):
    with pytest.raises(psycopg.errors.CheckViolation):
        sql.execute("INSERT INTO comments (pin_id, author_id, x, y, body) VALUES (%s, %s, %s, %s, 'c')",
                    (ids["p"], ids["u2"], x, y))


def test_check_thread_has_coordinates_and_reply_has_none(sql, ids):
    with pytest.raises(psycopg.errors.CheckViolation):  # thread without a spot
        sql.execute("INSERT INTO comments (pin_id, author_id, body) VALUES (%s, %s, 'c')", (ids["p"], ids["u2"]))
    with pytest.raises(psycopg.errors.CheckViolation):  # reply with its own spot
        sql.execute("INSERT INTO comments (pin_id, author_id, parent_id, x, y, body) VALUES (%s, %s, %s, 0.1, 0.1, 'r')",
                    (ids["p"], ids["u2"], ids["c"]))


@pytest.mark.parametrize("rating", [0, 6])
def test_check_rating_1_to_5(sql, ids, rating):
    with pytest.raises(psycopg.errors.CheckViolation):
        sql.execute("INSERT INTO reviews (game_id, author_id, rating) VALUES (%s, %s, %s)", (ids["g"], ids["u2"], rating))


def test_unique_review_per_user_and_game(sql, ids):
    sql.execute("INSERT INTO reviews (game_id, author_id, rating) VALUES (%s, %s, 4)", (ids["g"], ids["u2"]))
    with pytest.raises(psycopg.errors.UniqueViolation):
        sql.execute("INSERT INTO reviews (game_id, author_id, rating) VALUES (%s, %s, 5)", (ids["g"], ids["u2"]))


def test_unique_vote_per_user_and_comment(sql, ids):
    sql.execute("INSERT INTO comment_votes (comment_id, user_id) VALUES (%s, %s)", (ids["c"], ids["u1"]))
    with pytest.raises(psycopg.errors.UniqueViolation):
        sql.execute("INSERT INTO comment_votes (comment_id, user_id) VALUES (%s, %s)", (ids["c"], ids["u1"]))


def test_cannot_follow_yourself_and_category_is_checked(sql, ids):
    with pytest.raises(psycopg.errors.CheckViolation):
        sql.execute("INSERT INTO follows (follower_id, followee_id) VALUES (%s, %s)", (ids["u1"], ids["u1"]))
    with pytest.raises(psycopg.errors.CheckViolation):
        sql.execute("UPDATE pins SET category = 'Memes' WHERE id = %s", (ids["p"],))


def test_username_unique_ignoring_case_and_length_checked(sql, ids):
    with pytest.raises(psycopg.errors.UniqueViolation):
        sql.execute("INSERT INTO users (username, email, password_hash) VALUES ('ALICE', 'z@x.si', 'h')")
    with pytest.raises(psycopg.errors.CheckViolation):
        sql.execute("INSERT INTO users (username, email, password_hash) VALUES ('abc', 'y@x.si', 'h')")


def test_deleting_a_user_removes_their_content(sql, ids):
    sql.execute("DELETE FROM users WHERE id = %s", (ids["u1"],))
    assert sql.execute("SELECT count(*) FROM pins").fetchone()[0] == 0
    assert sql.execute("SELECT count(*) FROM comments").fetchone()[0] == 0  # cascades through the pin
