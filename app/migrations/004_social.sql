-- 004: likes, notifications, reports and bans, admins, and a per-user session key.

-- Moderators can ban pins (python3 -m devroom.admin grant <username>).
ALTER TABLE users ADD COLUMN is_admin BOOLEAN NOT NULL DEFAULT false;
-- A random key per user, stored in the session next to the user id. A session only counts if
-- both match, so an old session can never point at another user (for example after the
-- database was reset and ids were reused). Changing the key logs that user out everywhere.
ALTER TABLE users ADD COLUMN session_key UUID NOT NULL DEFAULT gen_random_uuid();

-- Heart on a pin: one like per user per pin.
CREATE TABLE pin_likes (
    pin_id     BIGINT NOT NULL REFERENCES pins(id)  ON DELETE CASCADE,
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (pin_id, user_id)
);
CREATE INDEX pin_likes_user_idx ON pin_likes (user_id);

-- A banned pin is hidden from everybody except its author (who sees why) and moderators.
ALTER TABLE pins ADD COLUMN banned_at  TIMESTAMPTZ;
ALTER TABLE pins ADD COLUMN ban_reason TEXT CHECK (length(ban_reason) <= 300);

-- "Report" on a pin: once per user per pin.
CREATE TABLE pin_reports (
    pin_id      BIGINT NOT NULL REFERENCES pins(id)  ON DELETE CASCADE,
    reporter_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    reason      TEXT NOT NULL CHECK (length(reason) BETWEEN 1 AND 300),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (pin_id, reporter_id)
);

CREATE TABLE notifications (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,   -- who gets it
    actor_id   BIGINT REFERENCES users(id) ON DELETE CASCADE,            -- who did it; NULL = moderators
    kind       TEXT NOT NULL CHECK (kind IN ('pin_like', 'pin_comment', 'comment_reply',
                                             'follow', 'game_review', 'pin_banned')),
    pin_id     BIGINT REFERENCES pins(id)  ON DELETE CASCADE,
    game_id    BIGINT REFERENCES games(id) ON DELETE CASCADE,
    message    TEXT NOT NULL DEFAULT '' CHECK (length(message) <= 300),  -- ban reason, comment excerpt
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    read_at    TIMESTAMPTZ,
    CHECK (actor_id IS NULL OR actor_id <> user_id)                      -- never about yourself
);
CREATE INDEX notifications_user_idx ON notifications (user_id, created_at DESC);
-- Likes and follows notify only once per person (no spam from clicking like/unlike).
CREATE UNIQUE INDEX notifications_once_uq ON notifications (user_id, actor_id, kind, coalesce(pin_id, 0))
    WHERE kind IN ('pin_like', 'follow');
