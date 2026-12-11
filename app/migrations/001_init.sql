-- DevRoom database schema (PostgreSQL 16)
-- Sessions live in Redis, image files live on disk (served by nginx).
-- The DB only stores metadata and the path to each image.

-- Anonymous visitors can browse everything (enforced in the app, not here).
-- Any registered, logged-in user can post, save, review, comment and vote.
CREATE TABLE users (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username      TEXT NOT NULL CHECK (length(username) BETWEEN 4 AND 16),
    email         TEXT NOT NULL,
    password_hash TEXT NOT NULL,                     -- argon2id
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- case-insensitive uniqueness ("Nika" == "nika")
CREATE UNIQUE INDEX users_username_uq ON users (lower(username));
CREATE UNIQUE INDEX users_email_uq    ON users (lower(email));

-- A game/prototype a developer presents. Reviews attach here.
CREATE TABLE games (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    developer_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title        TEXT NOT NULL,
    description  TEXT NOT NULL DEFAULT '',
    external_url TEXT,                               -- itch.io / Steam / build link
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX games_developer_idx ON games (developer_id);

-- A pin = one uploaded image/GIF. Optionally belongs to a game.
CREATE TABLE pins (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    author_id   BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    game_id     BIGINT REFERENCES games(id) ON DELETE SET NULL,
    image_path  TEXT NOT NULL UNIQUE,                -- random filename, never user-supplied
    width       INT NOT NULL CHECK (width > 0),
    height      INT NOT NULL CHECK (height > 0),
    title       TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX pins_created_idx ON pins (created_at DESC); -- main feed
CREATE INDEX pins_game_idx    ON pins (game_id);

-- Boards are personal collections ("Cyberpunk UI").
CREATE TABLE boards (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_public   BOOLEAN NOT NULL DEFAULT true,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (owner_id, title)
);

-- Saving any pin (yours or someone else's) to a board. Many-to-many.
CREATE TABLE board_pins (
    board_id BIGINT NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    pin_id   BIGINT NOT NULL REFERENCES pins(id)   ON DELETE CASCADE,
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (board_id, pin_id)
);

CREATE TABLE tags (
    id   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (name = lower(name))
);

CREATE TABLE pin_tags (
    pin_id BIGINT NOT NULL REFERENCES pins(id) ON DELETE CASCADE,
    tag_id BIGINT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (pin_id, tag_id)
);
CREATE INDEX pin_tags_tag_idx ON pin_tags (tag_id); -- "all pins with tag X"

-- One review per user per game; can be edited.
CREATE TABLE reviews (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    game_id    BIGINT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    author_id  BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    rating     SMALLINT NOT NULL CHECK (rating BETWEEN 1 AND 5),
    pros       TEXT NOT NULL DEFAULT '',
    cons       TEXT NOT NULL DEFAULT '',
    body       TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (game_id, author_id)
);

-- Image-anchored feedback.
-- Thread root: parent_id IS NULL, has x/y (relative 0..1, independent of display size).
-- Reply:       parent_id set, no x/y (inherits the root's spot).
CREATE TABLE comments (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pin_id     BIGINT NOT NULL REFERENCES pins(id)     ON DELETE CASCADE,
    author_id  BIGINT NOT NULL REFERENCES users(id)    ON DELETE CASCADE,
    parent_id  BIGINT          REFERENCES comments(id) ON DELETE CASCADE,
    x          REAL CHECK (x BETWEEN 0 AND 1),
    y          REAL CHECK (y BETWEEN 0 AND 1),
    body       TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 2000),
    resolved   BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (
        (parent_id IS NULL     AND x IS NOT NULL AND y IS NOT NULL) OR
        (parent_id IS NOT NULL AND x IS NULL     AND y IS NULL AND resolved = false)
    )
);
CREATE INDEX comments_pin_roots_idx ON comments (pin_id) WHERE parent_id IS NULL;
CREATE INDEX comments_parent_idx    ON comments (parent_id);

-- Thumbs up only: a row exists = user liked the comment. One per user per comment.
CREATE TABLE comment_votes (
    comment_id BIGINT NOT NULL REFERENCES comments(id) ON DELETE CASCADE,
    user_id    BIGINT NOT NULL REFERENCES users(id)    ON DELETE CASCADE,
    PRIMARY KEY (comment_id, user_id)
);
