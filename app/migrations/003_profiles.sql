-- 003: user profiles (short bio and profile picture) and the profile page queries.

ALTER TABLE users ADD COLUMN bio TEXT NOT NULL DEFAULT '' CHECK (length(bio) <= 300);
-- Random file name in the upload folder (like pins.image_path); NULL = show the initial.
ALTER TABLE users ADD COLUMN avatar_path TEXT UNIQUE;

-- "All pins by this user, newest first" on the profile page.
CREATE INDEX pins_author_idx ON pins (author_id, created_at DESC);
