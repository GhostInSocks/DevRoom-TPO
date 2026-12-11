-- 002: pin categories (filters on the explore page) and following users.

-- Category of a pin, used by the filter chips on the explore page.
ALTER TABLE pins ADD COLUMN category TEXT NOT NULL DEFAULT 'Pixel art'
    CHECK (category IN ('Pixel art', 'Environments', 'Game UI',
                        'Character design', 'Level design', '3D voxel'));
CREATE INDEX pins_category_idx ON pins (category, created_at DESC);

-- A user follows another user (e.g. a developer whose pins they want to see).
CREATE TABLE follows (
    follower_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    followee_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (follower_id, followee_id),  -- once per pair
    CHECK (follower_id <> followee_id)       -- you cannot follow yourself
);
CREATE INDEX follows_followee_idx ON follows (followee_id);  -- "who follows X" / follower counts
