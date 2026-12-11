"""Demo content so a fresh install is not empty.

Run:  python3 -m devroom.seed      (with the same environment as the app, e.g. after loading .env)

Adds demo users with games, the 10 pixel-art pins from the original design (drawn here as real
PNG files with the same algorithm as the frontend mock), a spatial comment with votes and replies,
and a few reviews. Safe to run again: does nothing if the demo users already exist.
All demo users share the password DEMO_PASSWORD.
"""
import logging
import math
import secrets
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from . import config
from .images import write_png
from .security import hash_password

DEMO_PASSWORD = "devroom-demo"
SCALE = 4  # each art pixel becomes 4x4 in the PNG

log = logging.getLogger("devroom.seed")

PAL = {
    "sun": (["#2b1b5a", "#7a3b8f", "#e8607a", "#ffb35c"], ["#6a4a9c", "#47306f", "#2a1d46", "#1a1230"], "#ffe9a0", False),
    "night": (["#0b0820", "#1a1040", "#3a1a6a", "#6a2a8a"], ["#2a1a50", "#1a1038", "#100a28", "#0a0618"], "#d8e6ff", True),
    "sea": (["#072a4a", "#0b4d78", "#1380a0", "#2fb0b8"], ["#0e5a80", "#0a4468", "#07304f", "#041f36"], "#7ff0e0", False),
    "forest": (["#1c3a2a", "#2c5a3a", "#4c8a4a", "#a0c060"], ["#2f6a3a", "#245530", "#1a4026", "#10301c"], "#fff0a0", False),
    "ruin": (["#0a1e2a", "#0f3a4a", "#136a78", "#1fb0a8"], ["#1a4a58", "#123846", "#0c2a36", "#071c26"], "#8ffff0", False),
    "island": (["#78c0f0", "#a0d8f8", "#d0ecff", "#f8f0d8"], ["#78b868", "#58a050", "#3c7e3c", "#2a5c2e"], "#fff6b0", False),
}

# title, author, palette, seed, category, (w, h), tags, game, description
PINS = [
    ("Moonlight market", "mossbyte", "night", 1, "Environments", (48, 64), ["environment", "pixel art"], "Lantern Town", "Night market district, first lighting pass."),
    ("The last save point", "bitbyte", "ruin", 2, "Environments", (48, 40), ["environment", "lighting"], "Sunken Shrine", "Glowing ruins where the player saves."),
    ("Neon after hours", "nightshift", "night", 3, "Level design", (48, 60), ["concept", "lighting"], "Night Shift", "Rooftop level blockout with city lights."),
    ("Little forest keeper", "fernandfox", "forest", 4, "Character design", (48, 44), ["sprites"], "Fern & Fox", "Main character idle pose, 48 px."),
    ("Potion shop, open late", "mossbyte", "sun", 5, "Environments", (48, 52), ["isometric", "cozy"], "Lantern Town", "Interior mood for the potion shop."),
    ("Inventory, but make it magic", "pixelforge", "night", 6, "Game UI", (48, 56), ["game ui", "inventory"], "Rune Forge", "Inventory screen draft. Is the grid readable?"),
    ("A knight's tiny adventure", "copperquest", "ruin", 7, "Character design", (48, 36), ["character", "sprites"], "Copper Quest", "Knight sprite in the first dungeon."),
    ("A place to get lost", "softspoke", "sun", 8, "Level design", (48, 66), ["landscape", "worldbuilding"], "Softspoke", "Overworld vista from the first hill."),
    ("Beneath the blue", "tidebits", "sea", 9, "3D voxel", (48, 62), ["underwater", "concept"], "Tidebits", "Underwater biome concept."),
    ("Cloudbound islands", "skyloft", "island", 10, "3D voxel", (48, 46), ["voxel", "worldbuilding"], "Skyloft", "Floating islands for the second act."),
]
REVIEWERS = ["junjan_exe", "gigaperview", "pixelpal"]


def _rgb(hex_):
    return tuple(int(hex_[i:i + 2], 16) for i in (1, 3, 5))


def _rng(seed):
    """Same generator as the frontend mock (JavaScript Math.imul arithmetic on 32-bit ints)."""
    M = 0xFFFFFFFF
    s = seed & M

    def r():
        nonlocal s
        s = ((s ^ (s >> 15)) * (s | 1)) & M
        s ^= (s + (((s ^ (s >> 7)) * (s | 61)) & M)) & M
        return ((s ^ (s >> 14)) & M) / 4294967296

    return r


def draw(kind: str, seed: int, w: int, h: int) -> list[list[tuple]]:
    sky, layers, orb, city = PAL[kind]
    r = _rng(seed)
    px = [[_rgb(sky[min(3, math.floor(y / h * 4.6))])] * w for y in range(h)]
    px = [list(row) for row in px]

    def put(x, y, c):
        if 0 <= x < w and 0 <= y < h:
            px[y][x] = c

    if kind in ("night", "ruin"):  # stars: white at ~53 % opacity
        for _ in range(30):
            x, y = int(r() * w), int(r() * h * 0.5)
            if 0 <= x < w and 0 <= y < h:
                px[y][x] = tuple(round(v + (255 - v) * 0x88 / 255) for v in px[y][x])
    ox, oy, orad = w * (0.25 + r() * 0.5), h * (0.18 + r() * 0.2), w * 0.09
    j = -orad
    while j <= orad:
        i = -orad
        while i <= orad:
            if i * i + j * j <= orad * orad:
                put(int(ox + i), int(oy + j), _rgb(orb))
            i += 1
        j += 1
    for l, col in enumerate(layers):
        base, a, f, ph = h * (0.42 + l * 0.14), h * (0.1 - l * 0.015), 0.08 + r() * 0.1, r() * 6
        c = _rgb(col)
        for i in range(w):
            y = int(base - a * (math.sin(i * f + ph) + math.sin(i * f * 2.3 + ph * 2) * 0.5))
            for yy in range(max(y, 0), h):
                px[yy][i] = c
            if city and l >= 2 and r() < 0.12:
                put(i, y + 2 + int(r() * 8), _rgb("#ffd25e"))
            if kind in ("sea", "ruin") and l == 3 and r() < 0.05:
                put(i, y + int(r() * 6), _rgb("#7ff0e0"))
    return px


def png_for(kind, seed, w, h) -> bytes:
    px = draw(kind, seed, w, h)
    rows = []
    for row in px:
        line = b"".join(bytes(c) * SCALE for c in row)
        rows.extend([line] * SCALE)
    return write_png(w * SCALE, h * SCALE, rows)


def seed(database_url: str, upload_dir: Path) -> bool:
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        if conn.execute("SELECT 1 FROM users WHERE username = 'mossbyte'").fetchone():
            log.info("demo content already present, nothing to do")
            return False
        upload_dir.mkdir(parents=True, exist_ok=True)
        pw = hash_password(DEMO_PASSWORD)
        users = {}
        for name in sorted({p[1] for p in PINS}) + REVIEWERS:
            users[name] = conn.execute(
                "INSERT INTO users (username, email, password_hash) VALUES (%s, %s, %s) RETURNING id",
                (name, f"{name}@demo.devroom", pw)).fetchone()["id"]
        games, pin_ids = {}, []
        for title, author, kind, s, cat, (w, h), tags, game, desc in PINS:
            if game not in games:
                games[game] = conn.execute("INSERT INTO games (developer_id, title) VALUES (%s, %s) RETURNING id",
                                           (users[author], game)).fetchone()["id"]
            name = f"{secrets.token_hex(16)}.png"
            (upload_dir / name).write_bytes(png_for(kind, s, w, h))
            pid = conn.execute(
                """INSERT INTO pins (author_id, game_id, image_path, width, height, title, description, category)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (users[author], games[game], name, w * SCALE, h * SCALE, title, desc, cat)).fetchone()["id"]
            pin_ids.append(pid)
            for t in tags:
                tid = conn.execute("INSERT INTO tags (name) VALUES (%s) ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name "
                                   "RETURNING id", (t,)).fetchone()["id"]
                conn.execute("INSERT INTO pin_tags (pin_id, tag_id) VALUES (%s, %s)", (pid, tid))

        # Feedback on the first pin, like the original mock
        first = pin_ids[0]
        c1 = conn.execute("""INSERT INTO comments (pin_id, author_id, x, y, body) VALUES (%s, %s, 0.2, 0.62, %s) RETURNING id""",
                          (first, users["junjan_exe"], "The warm lanterns pull you right into the scene. "
                                                       "Could the stairs catch a little more of that glow?")).fetchone()["id"]
        conn.execute("INSERT INTO comments (pin_id, author_id, parent_id, body) VALUES (%s, %s, %s, %s)",
                     (first, users["mossbyte"], c1, "Good call, I'll add a bounce light on the steps."))
        c2 = conn.execute("""INSERT INTO comments (pin_id, author_id, x, y, body) VALUES (%s, %s, 0.72, 0.3, %s) RETURNING id""",
                          (first, users["pixelpal"], "The moon blends into the sky a bit. More contrast?")).fetchone()["id"]
        for voter in ["gigaperview", "pixelpal", "bitbyte", "nightshift", "tidebits"]:
            conn.execute("INSERT INTO comment_votes (comment_id, user_id) VALUES (%s, %s)", (c1, users[voter]))
        conn.execute("INSERT INTO comment_votes (comment_id, user_id) VALUES (%s, %s)", (c2, users["junjan_exe"]))
        for who, rating, pros, cons in [
            ("gigaperview", 5, "A world I want to live in. Beautiful atmosphere.", ""),
            ("pixelpal", 4, "Gorgeous palette.", "UI text could be a bit sharper."),
        ]:
            conn.execute("INSERT INTO reviews (game_id, author_id, rating, pros, cons) VALUES (%s, %s, %s, %s, %s)",
                         (games["Lantern Town"], users[who], rating, pros, cons))
        conn.execute("INSERT INTO follows (follower_id, followee_id) VALUES (%s, %s), (%s, %s)",
                     (users["pixelpal"], users["mossbyte"], users["gigaperview"], users["mossbyte"]))
    log.info("seeded %d users, %d games, %d pins (password: %s)", len(users), len(games), len(pin_ids), DEMO_PASSWORD)
    return True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    cfg = config.load()
    try:
        seed(cfg["DATABASE_URL"], Path(cfg["UPLOAD_DIR"]))
    except psycopg.Error as e:
        sys.exit(f"seed failed: {e}")
