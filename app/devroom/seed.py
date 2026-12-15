"""Demo content so a fresh install is not empty.

Run:  python3 -m devroom.seed      (with the same environment as the app, e.g. after loading .env)

Adds 22 demo users (with bios and pixel-art profile pictures, one moderator), their games,
100 pixel-art pins (landscapes, character sprites and game UI screens, all drawn here as real
PNG files; the first 10 with the same algorithm as the original design mock), boards, follows,
likes, spatial comments with replies and votes, reviews, open reports, one banned pin and the
notifications that all of this produced. Safe to run again: does nothing if the demo users
already exist. All demo users share the password DEMO_PASSWORD.
"""
import logging
import math
import random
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
    "desert": (["#3a2a5a", "#a0507a", "#f08a5a", "#ffd08a"], ["#d89a5a", "#c07a40", "#9a5a30", "#6a3a20"], "#fff2c0", False),
    "snow": (["#1a2a5a", "#3a5a9a", "#7aa0d8", "#d0e8ff"], ["#e8f4ff", "#b8d0ee", "#8aa8d0", "#5a78a8"], "#ffffff", False),
    "lava": (["#1a0a0a", "#4a1010", "#8a2a10", "#e06a20"], ["#3a1a1a", "#2a1010", "#1a0a0a", "#ff8a2a"], "#ffd080", False),
    "candy": (["#4a2a6a", "#8a5aaa", "#e8a0d0", "#ffe0f0"], ["#b07ad0", "#9060b8", "#7048a0", "#503080"], "#fff8c0", True),
    "dusk": (["#1a1a3a", "#4a2a5a", "#c05a6a", "#f8a070"], ["#3a2a4a", "#2a1e3a", "#1c142a", "#120c1c"], "#ffe0a0", True),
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
# More demo pins. Kind "name" = landscape, "sprite:name" = character, "ui:name" = game UI screen.
PINS += [
    ("Desert caravan at dusk", "dunewalker", "desert", 11, "Environments", (48, 52), ["desert", "environment"], "Dune Runner", "Caravan camp, testing a warm-to-cold gradient."),
    ("Sandworm boss arena", "dunewalker", "desert", 12, "Level design", (48, 40), ["boss", "level design"], "Dune Runner", "Arena layout for the first boss."),
    ("Glacier pass", "frostbyte", "snow", 13, "Environments", (48, 60), ["snow", "environment"], "Frostbyte Peaks", "Second biome, very blue. Too cold?"),
    ("Yeti shopkeeper", "frostbyte", "sprite:snow", 14, "Character design", (24, 28), ["character", "sprites"], "Frostbyte Peaks", "Friendly NPC, 24 px tall."),
    ("Forge of embers", "emberlynx", "lava", 15, "Environments", (48, 56), ["lava", "lighting"], "Ember Hollow", "Volcano interior, lava glow test."),
    ("Ember fox familiar", "emberlynx", "sprite:lava", 16, "Character design", (24, 24), ["sprites", "pet"], "Ember Hollow", "Companion sprite, idle frame."),
    ("Health and mana HUD", "emberlynx", "ui:lava", 17, "Game UI", (48, 32), ["game ui", "hud"], "Ember Hollow", "HUD bars. Is the mana bar readable?"),
    ("Moonpetal garden", "lunadraws", "candy", 18, "Environments", (48, 64), ["cozy", "garden"], "Moonpetal", "Pastel garden at night."),
    ("Petal hero", "lunadraws", "sprite:candy", 19, "Character design", (24, 28), ["sprites", "cute"], "Moonpetal", "Main character, first draft."),
    ("Dream shop menu", "lunadraws", "ui:candy", 20, "Game UI", (48, 40), ["game ui", "shop"], "Moonpetal", "Shop screen, prices on the right."),
    ("Voxel harbor", "voxelvera", "sea", 21, "3D voxel", (48, 50), ["voxel", "harbor"], "Blockhaven", "Harbor town, block by block."),
    ("Block forest", "voxelvera", "forest", 22, "3D voxel", (48, 58), ["voxel", "forest"], "Blockhaven", "Tree density test."),
    ("Builder's hotbar", "voxelvera", "ui:sea", 23, "Game UI", (48, 28), ["game ui", "toolbar"], "Blockhaven", "Hotbar for building mode."),
    ("Kitchen rush hour", "kaijukid", "dusk", 24, "Level design", (48, 44), ["level design", "arcade"], "Kaiju Kitchen", "Kitchen layout with three stations."),
    ("Chef kaiju", "kaijukid", "sprite:forest", 25, "Character design", (24, 26), ["character", "monster"], "Kaiju Kitchen", "The chef, 26 px. Too cute?"),
    ("Order tickets", "kaijukid", "ui:dusk", 26, "Game UI", (48, 36), ["game ui", "arcade"], "Kaiju Kitchen", "Orders slide in from the top."),
    ("Tiny tile town", "tinytiles", "island", 27, "Level design", (48, 48), ["tiles", "isometric"], "Tiny Tiles", "Puzzle level 3, island layout."),
    ("Tile picker", "tinytiles", "ui:island", 28, "Game UI", (48, 32), ["tiles", "game ui"], "Tiny Tiles", "Tile picker for the level editor."),
    ("Lighthouse on the cliff", "softspoke", "dusk", 29, "Environments", (48, 66), ["landscape", "lighting"], "Softspoke", "Mood for the ending scene."),
    ("Wandering bard", "softspoke", "sprite:sun", 30, "Character design", (24, 28), ["character", "npc"], "Softspoke", "Bard NPC who sings hints."),
    ("Coral caves", "tidebits", "sea", 31, "Environments", (48, 54), ["underwater", "caves"], "Tidebits", "Deeper level, less light."),
    ("Diver", "tidebits", "sprite:sea", 32, "Character design", (24, 26), ["sprites", "underwater"], "Tidebits", "Player diver, swim frame."),
    ("Alley behind the bar", "nightshift", "night", 33, "Environments", (48, 58), ["city", "neon"], "Night Shift", "Side alley, more neon signs coming."),
    ("Hacker terminal", "nightshift", "ui:night", 34, "Game UI", (48, 36), ["game ui", "cyberpunk"], "Night Shift", "Terminal mini game screen."),
    ("Rune crafting table", "pixelforge", "ui:ruin", 35, "Game UI", (48, 40), ["game ui", "crafting"], "Rune Forge", "Crafting grid, 3 by 3."),
    ("Forge golem", "pixelforge", "sprite:ruin", 36, "Character design", (24, 28), ["enemy", "sprites"], "Rune Forge", "Mini boss made of stone and runes."),
    ("Copper mines", "copperquest", "lava", 37, "Level design", (48, 46), ["dungeon", "level design"], "Copper Quest", "Dungeon 2 with mine carts."),
    ("Village friends", "fernandfox", "sprite:forest", 38, "Character design", (24, 24), ["sprites", "animals"], "Fern & Fox", "Side characters for the village."),
    ("Floating market", "skyloft", "island", 39, "3D voxel", (48, 52), ["voxel", "market"], "Skyloft", "A market on a sky island."),
    ("Shrine at sunrise", "bitbyte", "sun", 40, "Environments", (48, 50), ["environment", "shrine"], "Sunken Shrine", "The shrine before it sank."),
]
REVIEWERS = ["junjan_exe", "gigaperview", "pixelpal", "questlog", "moderator"]
MODERATOR = "moderator"
SPAMMER = "freebies4u"


def _more_pins(n: int) -> list[tuple]:
    """n extra pins built from word lists, the same on every install."""
    rnd = random.Random(99)
    devs = {p[1]: p[7] for p in PINS}  # author -> first game
    authors = sorted(devs)
    lands = ["sun", "night", "sea", "forest", "ruin", "island", "desert", "snow", "lava", "candy", "dusk"]
    adj = ["Misty", "Sunken", "Forgotten", "Glowing", "Quiet", "Stormy", "Golden", "Frozen", "Overgrown",
           "Hidden", "Floating", "Rainy", "Ancient", "Neon", "Cozy", "Windy", "Crystal", "Sleepy"]
    place = ["harbor", "library", "bazaar", "canyon", "greenhouse", "observatory", "bridge", "village", "lagoon",
             "mine", "tower", "cathedral", "orchard", "station", "workshop", "marsh", "temple", "rooftops"]
    chars = ["Moth knight", "Cactus bandit", "Owl librarian", "Robot gardener", "Frog wizard", "Slime merchant",
             "Crab pirate", "Ghost chef", "Mushroom scout", "Star witch", "Lantern spirit", "Pigeon courier",
             "Snail blacksmith", "Bat detective", "Cloud whale", "Toaster hero"]
    uis = ["Quest log", "Map screen", "Dialogue box", "Skill tree", "Pause menu", "Save slots", "Crafting queue",
           "Fishing HUD", "Character select", "Achievement popup", "Recipe book", "Bestiary page"]
    levels = ["Grapple tutorial", "Boss arena blockout", "Speedrun shortcut", "Puzzle room", "Hub world layout",
              "Stealth corridor", "Water temple flow", "Secret area"]
    voxels = ["Voxel lighthouse", "Block canyon", "Cube village", "Voxel airship", "Voxel waterfall", "Block castle"]
    descs = {"Environments": "Mood and lighting test.", "Character design": "First pass, feedback welcome.",
             "Game UI": "Is this readable at a glance?", "Level design": "Blockout, not final art.",
             "3D voxel": "Built block by block.", "Pixel art": "Practising palettes."}
    used, out = {p[0] for p in PINS}, []
    while len(out) < n:
        roll = rnd.random()
        pal = rnd.choice(lands)
        if roll < 0.35:
            title, kind, cat, size, tags = f"{rnd.choice(adj)} {rnd.choice(place)}", pal, "Environments", \
                (48, rnd.choice([40, 48, 56, 64])), ["environment", rnd.choice(["lighting", "concept", "cozy", "landscape"])]
        elif roll < 0.55:
            title, kind, cat, size, tags = rnd.choice(chars), "sprite:" + pal, "Character design", \
                (24, rnd.choice([24, 26, 28])), ["sprites", rnd.choice(["character", "npc", "enemy", "cute"])]
        elif roll < 0.7:
            title, kind, cat, size, tags = rnd.choice(uis), "ui:" + pal, "Game UI", \
                (48, rnd.choice([28, 32, 40])), ["game ui", rnd.choice(["hud", "menu", "inventory"])]
        elif roll < 0.82:
            title, kind, cat, size, tags = rnd.choice(levels), pal, "Level design", \
                (48, rnd.choice([40, 46, 52])), ["level design", rnd.choice(["blockout", "puzzle", "platformer"])]
        elif roll < 0.92:
            title, kind, cat, size, tags = rnd.choice(voxels), pal, "3D voxel", (48, rnd.choice([44, 52])), ["voxel"]
        else:
            title, kind, cat, size, tags = f"{rnd.choice(adj)} palette study", pal, "Pixel art", (48, 48), \
                ["pixel art", "palette"]
        if title in used:
            title = f"{title} {['II', 'III', 'IV', 'V'][sum(t.startswith(title) for t in used) - 1]}" \
                if sum(t.startswith(title) for t in used) <= 4 else None
        if not title or title in used:
            continue
        used.add(title)
        author = rnd.choice(authors)
        out.append((title, author, kind, 100 + len(out), cat, size, tags, devs[author], descs[cat]))
    return out


PINS += _more_pins(60)
# The one banned demo pin: spam from a fake account, so the moderation flow can be shown.
SPAM_PIN = ("FREE GIVEAWAY click my link", SPAMMER, "candy", 666, "Pixel art", (48, 40), ["free", "giveaway"],
            "Free Stuff", "Win 1000 coins!!! Visit my site in bio")
REPORTED = [("Neon after hours", [("pixelpal", "Looks like a copy of another artist's work"),
                                  ("questlog", "Stolen art?")]),
            ("Order tickets", [("junjan_exe", "Spam")])]

BIOS = {
    "mossbyte": "Solo dev making Lantern Town, a cozy night-market sim. Lighting nerd.",
    "bitbyte": "Ruins, shrines and glowing things. Working on Sunken Shrine.",
    "nightshift": "Cyberpunk at 3 am. Night Shift is my first commercial game.",
    "fernandfox": "Hand-made sprites for Fern & Fox. Foxes are always the answer.",
    "pixelforge": "UI and crafting systems. Rune Forge, coming 2027.",
    "copperquest": "Tiny knights, big dungeons. Copper Quest dev.",
    "softspoke": "Quiet games about walking and listening.",
    "tidebits": "Underwater worlds. Tidebits is in early access soon.",
    "skyloft": "Voxel islands in the sky.",
    "lunadraws": "Pastel pixels and soft music. Making Moonpetal.",
    "voxelvera": "Block by block. Blockhaven dev, voxel teacher.",
    "kaijukid": "Arcade cooking chaos with monsters.",
    "dunewalker": "Deserts, caravans and giant worms.",
    "frostbyte": "Cold biomes and warm characters.",
    "emberlynx": "Fire, lava and cute familiars. Ember Hollow.",
    "tinytiles": "Puzzle games on tiny islands.",
    "junjan_exe": "Playtester. I comment on everything.",
    "gigaperview": "Indie game reviewer. Honest, never mean.",
    "pixelpal": "Pixel art fan, collecting cozy worlds.",
    "questlog": "Player. My backlog is longer than my life.",
    "moderator": "DevRoom moderator. Report anything that breaks the rules.",
    "freebies4u": "free coins free skins click link",
}
NO_AVATAR = {"copperquest", "skyloft", "tinytiles", "questlog", "softspoke", "freebies4u"}  # shown with their initial

# owner, title, public, pin titles
BOARDS = [
    ("pixelpal", "Cozy worlds", True, ["Moonlight market", "Potion shop, open late", "Moonpetal garden", "Tiny tile town", "Floating market", "A place to get lost"]),
    ("pixelpal", "UI ideas", True, ["Inventory, but make it magic", "Dream shop menu", "Health and mana HUD", "Tile picker"]),
    ("gigaperview", "Character inspo", True, ["Little forest keeper", "Petal hero", "Yeti shopkeeper", "Chef kaiju", "Forge golem"]),
    ("gigaperview", "Private stash", False, ["Hacker terminal", "Diver", "Copper mines"]),
    ("junjan_exe", "Neon nights", True, ["Neon after hours", "Alley behind the bar", "Hacker terminal", "Moonlight market"]),
    ("mossbyte", "Lighting refs", True, ["The last save point", "Forge of embers", "Lighthouse on the cliff", "Coral caves"]),
    ("questlog", "Want to play", True, ["Cloudbound islands", "Kitchen rush hour", "Desert caravan at dusk", "Glacier pass", "Beneath the blue", "Voxel harbor"]),
    ("lunadraws", "Palette studies", True, ["Moonpetal garden", "Shrine at sunrise", "Desert caravan at dusk", "Cloudbound islands"]),
]

COMMENT_TEXTS = [
    "The silhouette reads really well at this size.", "Could the light source be a bit warmer?",
    "This corner feels empty compared to the rest.", "Love the palette, very calm.",
    "The contrast here makes it hard to read.", "Is this tileable? Would be great for backgrounds.",
    "The perspective looks a little off here.", "I'd play this right now.",
    "Maybe one more highlight on the edge?", "This spot draws my eye first, nice composition.",
    "The text in this box is too small on a phone.", "Great mood! What size is the canvas?",
    "The outline is thicker on this side.", "Feels a bit noisy, maybe fewer colors?",
    "Super readable, good job.", "The shadow direction does not match the moon.",
]
REPLY_TEXTS = ["Thanks, good catch!", "Fixed in the next version.", "Agreed!", "Haha, same.",
               "It's 48 x 64, scaled 4x.", "I tried that, it got muddy. Will try again.",
               "+1, I noticed that too.", "Thank you so much!"]

# pin title, (x, y), author, text, replies [(author, text)], voters
SPOT_COMMENTS = [
    ("Inventory, but make it magic", (0.3, 0.55), "pixelpal", "The slot borders are a bit thin, hard to see on a laptop screen.",
     [("pixelforge", "Fair, I'll try 2 px borders.")], ["gigaperview", "junjan_exe"]),
    ("Little forest keeper", (0.5, 0.35), "gigaperview", "Love the silhouette. The eyes could be one pixel higher.",
     [("fernandfox", "Ooh, you're right, she looks sleepy now.")], ["pixelpal", "lunadraws", "questlog"]),
    ("Neon after hours", (0.65, 0.4), "junjan_exe", "Which way is the exit? I'd add a small light near the door.", [], ["questlog"]),
    ("Health and mana HUD", (0.25, 0.3), "pixelpal", "Mana bar blends into the background on the left side.",
     [("emberlynx", "Adding a dark outline, thanks!"), ("gigaperview", "Maybe also a tiny icon?")], ["junjan_exe", "frostbyte"]),
    ("Glacier pass", (0.4, 0.7), "dunewalker", "Not too cold for me, but the path is hard to read against the snow.", [], ["pixelpal"]),
    ("Chef kaiju", (0.5, 0.5), "questlog", "Not too cute. Perfect amount of cute.", [("kaijukid", "Haha, thank you!")], ["lunadraws", "gigaperview", "pixelpal"]),
    ("Dream shop menu", (0.8, 0.45), "voxelvera", "Prices on the right are great, but the coin icon is the same color as the text.", [], ["tinytiles"]),
    ("Coral caves", (0.3, 0.8), "softspoke", "The bottom feels empty. Some bubbles or fish?", [], ["tidebits"]),
    ("Forge golem", (0.55, 0.25), "frostbyte", "The runes on the head are a nice touch. Do they glow when it attacks?",
     [("pixelforge", "That's the plan!")], ["emberlynx"]),
    ("Kitchen rush hour", (0.2, 0.6), "junjan_exe", "Station 3 is too far from the counter, I always run out of time.", [], ["gigaperview", "questlog"]),
]

# game, [(reviewer, rating, pros, cons)]
MORE_REVIEWS = [
    ("Rune Forge", [("gigaperview", 4, "Crafting feels great.", "Menus are a bit dark."), ("questlog", 5, "Lost three hours in the demo.", "")]),
    ("Kaiju Kitchen", [("junjan_exe", 4, "Chaotic in a good way.", "Station 3 is too far away."), ("pixelpal", 5, "The chef!", "")]),
    ("Fern & Fox", [("gigaperview", 5, "Charming sprites, lovely music.", "")]),
    ("Night Shift", [("junjan_exe", 3, "Amazing mood.", "Hard to find the way, levels need more signs.")]),
    ("Moonpetal", [("pixelpal", 5, "So soft and pretty.", "Shop text is small."), ("questlog", 4, "Relaxing.", "Short demo.")]),
    ("Tidebits", [("gigaperview", 4, "Underwater feels real.", "Caves are empty.")]),
]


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


def _mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def draw_sprite(kind: str, seed: int, w: int, h: int) -> list[list[tuple]]:
    """A small symmetric character on a gradient, like a sprite sheet frame."""
    sky, layers, orb, _ = PAL[kind]
    r = _rng(seed * 31 + 7)
    top, bottom = _rgb(sky[1]), _rgb(sky[3])
    px = [[_mix(top, bottom, y / (h - 1))] * w for y in range(h)]
    px = [list(row) for row in px]
    body, shade, eye = _rgb(layers[0]), _rgb(layers[2]), _rgb(orb)
    cw, ch = 6, 9  # half width and height of the character mask, in 2x2 cells
    ox, oy = w // 2, h - 2 - ch * 2
    for cy in range(ch):
        for cx in range(cw):
            # rounder near the top, denser in the middle
            p = 0.75 - abs(cx - 1.5) * 0.12 - (0.3 if cy == 0 and cx > 2 else 0)
            if r() < p:
                col = shade if cy >= ch - 2 or r() < 0.2 else body
                for dx in range(2):
                    for dy in range(2):
                        for x in (ox + cx * 2 + dx, ox - 1 - cx * 2 - dx):
                            y = oy + cy * 2 + dy
                            if 0 <= x < w and 0 <= y < h:
                                px[y][x] = col
    ey = oy + 4
    for x in (ox - 3, ox + 2):  # two eyes
        if 0 <= x < w and 0 <= ey < h:
            px[ey][x] = eye
            px[ey + 1][x] = (20, 20, 30)
    for x in range(w):  # ground
        px[h - 2][x] = px[h - 1][x] = _rgb(layers[3])
    return px


def draw_ui(kind: str, seed: int, w: int, h: int) -> list[list[tuple]]:
    """A game UI panel: title bar and a grid of item slots with gems and bars."""
    sky, layers, orb, _ = PAL[kind]
    r = _rng(seed * 17 + 3)
    bg, panel, border, light = _rgb(sky[0]), _rgb(layers[2]), _rgb(layers[0]), _rgb(orb)
    px = [[bg] * w for _ in range(h)]
    px = [list(row) for row in px]

    def rect(x0, y0, x1, y1, c):
        for y in range(max(0, y0), min(h, y1)):
            for x in range(max(0, x0), min(w, x1)):
                px[y][x] = c

    rect(1, 1, w - 1, h - 1, border)
    rect(2, 2, w - 2, h - 2, panel)
    rect(2, 2, w - 2, 6, border)                       # title bar
    for i in range(3, 3 + int(r() * 10) + 6, 2):       # "title text"
        rect(i, 3, i + 1, 5, light)
    items = [_rgb(c) for c in (sky[2], sky[3], orb, "#6bdc8c", "#ff6b6b", "#7ff0e0")]
    for y0 in range(8, h - 6, 7):
        for x0 in range(4, w - 6, 7):
            rect(x0, y0, x0 + 6, y0 + 6, border)
            rect(x0 + 1, y0 + 1, x0 + 5, y0 + 5, bg)
            if r() < 0.65:                              # an item: small gem shape
                c = items[int(r() * len(items))]
                rect(x0 + 2, y0 + 1, x0 + 4, y0 + 5, c)
                rect(x0 + 1, y0 + 2, x0 + 5, y0 + 4, c)
                px[min(h - 1, y0 + 2)][min(w - 1, x0 + 2)] = light
    fill = int((w - 8) * (0.3 + r() * 0.6))            # a bar at the bottom
    rect(4, h - 5, w - 4, h - 3, bg)
    rect(4, h - 5, 4 + fill, h - 3, items[4 if seed % 2 else 0])
    return px


def draw_avatar(seed: int) -> list[list[tuple]]:
    """10x10 symmetric pixel face for a profile picture."""
    r = _rng(seed * 7919 + 13)
    pal = list(PAL.values())[seed % len(PAL)]
    bg, fg, accent = _rgb(pal[0][1]), _rgb(pal[2]), _rgb(pal[0][3])
    px = [[bg] * 10 for _ in range(10)]
    for y in range(1, 9):
        for x in range(1, 5):
            if r() < 0.55:
                c = accent if r() < 0.25 else fg
                px[y][x] = px[y][9 - x] = c
    return px


def _png(px: list[list[tuple]], scale: int) -> bytes:
    rows = []
    for row in px:
        line = b"".join(bytes(c) * scale for c in row)
        rows.extend([line] * scale)
    return write_png(len(px[0]) * scale, len(px) * scale, rows)


def pin_scale(kind: str) -> int:
    return 8 if kind.startswith("sprite:") else SCALE


def png_for(kind, seed, w, h) -> bytes:
    if kind.startswith("sprite:"):
        return _png(draw_sprite(kind[7:], seed, w, h), 8)
    if kind.startswith("ui:"):
        return _png(draw_ui(kind[3:], seed, w, h), SCALE)
    return _png(draw(kind, seed, w, h), SCALE)


def seed(database_url: str, upload_dir: Path) -> bool:
    rnd = random.Random(2026)  # same demo data on every install
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        if conn.execute("SELECT 1 FROM users WHERE username = 'mossbyte'").fetchone():
            log.info("demo content already present, nothing to do")
            return False
        upload_dir.mkdir(parents=True, exist_ok=True)
        pw = hash_password(DEMO_PASSWORD)
        users = {}
        names = sorted({p[1] for p in PINS}) + [n for n in REVIEWERS if n not in {p[1] for p in PINS}] + [SPAMMER]
        for i, name in enumerate(names):
            avatar = None
            if name not in NO_AVATAR:
                avatar = f"{secrets.token_hex(16)}.png"
                (upload_dir / avatar).write_bytes(_png(draw_avatar(i + 1), 12))
            users[name] = conn.execute(
                """INSERT INTO users (username, email, password_hash, bio, avatar_path, created_at)
                   VALUES (%s, %s, %s, %s, %s, now() - make_interval(days => %s)) RETURNING id""",
                (name, f"{name}@demo.devroom", pw, BIOS.get(name, ""), avatar, 200 - i * 7)).fetchone()["id"]

        # Pins get different ages, so the feed mixes authors (the 10 original pins are newest).
        order = list(range(10, len(PINS)))
        rnd.shuffle(order)
        order = list(range(10)) + order
        games, pin_ids = {}, {}
        for age, idx in enumerate(order + [len(PINS)]):
            title, author, kind, s, cat, (w, h), tags, game, desc = (PINS + [SPAM_PIN])[idx]
            if game not in games:
                games[game] = conn.execute("INSERT INTO games (developer_id, title) VALUES (%s, %s) RETURNING id",
                                           (users[author], game)).fetchone()["id"]
            name = f"{secrets.token_hex(16)}.png"
            (upload_dir / name).write_bytes(png_for(kind, s, w, h))
            sc = pin_scale(kind)
            pid = conn.execute(
                """INSERT INTO pins (author_id, game_id, image_path, width, height, title, description, category, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now() - make_interval(mins => %s)) RETURNING id""",
                (users[author], games[game], name, w * sc, h * sc, title, desc, cat, age * 47)).fetchone()["id"]
            pin_ids[title] = pid
            for t in tags:
                tid = conn.execute("INSERT INTO tags (name) VALUES (%s) ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name "
                                   "RETURNING id", (t,)).fetchone()["id"]
                conn.execute("INSERT INTO pin_tags (pin_id, tag_id) VALUES (%s, %s)", (pid, tid))

        # Feedback on the first pin, like the original mock
        first = pin_ids["Moonlight market"]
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
        for title, (x, y), who, text, replies, voters in SPOT_COMMENTS:
            cid = conn.execute("INSERT INTO comments (pin_id, author_id, x, y, body) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                               (pin_ids[title], users[who], x, y, text)).fetchone()["id"]
            for rwho, rtext in replies:
                conn.execute("INSERT INTO comments (pin_id, author_id, parent_id, body) VALUES (%s, %s, %s, %s)",
                             (pin_ids[title], users[rwho], cid, rtext))
            for v in voters:
                conn.execute("INSERT INTO comment_votes (comment_id, user_id) VALUES (%s, %s)", (cid, users[v]))

        for who, rating, pros, cons in [
            ("gigaperview", 5, "A world I want to live in. Beautiful atmosphere.", ""),
            ("pixelpal", 4, "Gorgeous palette.", "UI text could be a bit sharper."),
        ]:
            conn.execute("INSERT INTO reviews (game_id, author_id, rating, pros, cons) VALUES (%s, %s, %s, %s, %s)",
                         (games["Lantern Town"], users[who], rating, pros, cons))
        for game, revs in MORE_REVIEWS:
            for who, rating, pros, cons in revs:
                conn.execute("INSERT INTO reviews (game_id, author_id, rating, pros, cons) VALUES (%s, %s, %s, %s, %s)",
                             (games[game], users[who], rating, pros, cons))

        for owner, title, public, titles in BOARDS:
            bid = conn.execute("INSERT INTO boards (owner_id, title, is_public) VALUES (%s, %s, %s) RETURNING id",
                               (users[owner], title, public)).fetchone()["id"]
            for i, t in enumerate(titles):
                conn.execute("INSERT INTO board_pins (board_id, pin_id, added_at) VALUES (%s, %s, now() - make_interval(mins => %s))",
                             (bid, pin_ids[t], i))

        conn.execute("UPDATE users SET is_admin = true WHERE username = %s", (MODERATOR,))
        people = [n for n in users if n not in (SPAMMER, MODERATOR)]

        # A follow network: everybody follows a few others; mossbyte is the popular one.
        pairs = {("pixelpal", "mossbyte"), ("gigaperview", "mossbyte")}
        for name in people:
            for other in rnd.sample([n for n in people if n != name], rnd.randint(2, 6)):
                pairs.add((name, other))
        for name in people:
            if name != "mossbyte" and rnd.random() < 0.6:
                pairs.add((name, "mossbyte"))
        for a, b in sorted(pairs):
            conn.execute("INSERT INTO follows (follower_id, followee_id, created_at) VALUES "
                         "(%s, %s, now() - make_interval(hours => %s))", (users[a], users[b], rnd.randint(1, 600)))

        # Likes: every pin gets a few (newer pins a bit fewer).
        likes = 0
        for title, pid in pin_ids.items():
            if title == SPAM_PIN[0]:
                continue
            for who in rnd.sample(people, rnd.randint(0, 12)):
                conn.execute("INSERT INTO pin_likes (pin_id, user_id, created_at) VALUES "
                             "(%s, %s, now() - make_interval(hours => %s))", (pid, users[who], rnd.randint(1, 400)))
                likes += 1

        # More spot comments with replies and votes on random pins (not on "Moonlight market").
        authors_of = {p[0]: p[1] for p in PINS}
        for title in rnd.sample([t for t in pin_ids if t not in ("Moonlight market", SPAM_PIN[0])], 35):
            who = rnd.choice([n for n in people if n != authors_of[title]])
            cid = conn.execute(
                """INSERT INTO comments (pin_id, author_id, x, y, body, created_at)
                   VALUES (%s, %s, %s, %s, %s, now() - make_interval(hours => %s)) RETURNING id""",
                (pin_ids[title], users[who], round(rnd.uniform(0.1, 0.9), 2), round(rnd.uniform(0.1, 0.9), 2),
                 rnd.choice(COMMENT_TEXTS), rnd.randint(2, 300))).fetchone()["id"]
            for _ in range(rnd.randint(0, 2)):
                rwho = rnd.choice([authors_of[title]] + people)
                conn.execute("INSERT INTO comments (pin_id, author_id, parent_id, body, created_at) "
                             "VALUES (%s, %s, %s, %s, now() - make_interval(hours => %s))",
                             (pin_ids[title], users[rwho], cid, rnd.choice(REPLY_TEXTS), rnd.randint(1, 2)))
            for v in rnd.sample([n for n in people if n != who], rnd.randint(0, 5)):
                conn.execute("INSERT INTO comment_votes (comment_id, user_id) VALUES (%s, %s)", (cid, users[v]))

        # Moderation: open reports, and the spam pin is banned.
        for title, reps in REPORTED:
            for who, reason in reps:
                conn.execute("INSERT INTO pin_reports (pin_id, reporter_id, reason) VALUES (%s, %s, %s)",
                             (pin_ids[title], users[who], reason))
        conn.execute("UPDATE pins SET banned_at = now() - interval '2 hours', ban_reason = %s WHERE id = %s",
                     ("Spam and links to an outside site.", pin_ids[SPAM_PIN[0]]))

        _notifications(conn)
    log.info("seeded %d users, %d games, %d pins, %d boards, %d follows, %d likes (password: %s)",
             len(users), len(games), len(pin_ids), len(BOARDS), len(pairs), likes, DEMO_PASSWORD)
    return True


def _notifications(conn) -> None:
    """The notifications the demo activity would have produced; older than a day = already read."""
    conn.execute("""
        INSERT INTO notifications (user_id, actor_id, kind, pin_id, game_id, message, created_at)
        SELECT f.followee_id, f.follower_id, 'follow', NULL::bigint, NULL::bigint, '', f.created_at FROM follows f
        UNION ALL
        SELECT p.author_id, l.user_id, 'pin_like', p.id, NULL, '', l.created_at
          FROM pin_likes l JOIN pins p ON p.id = l.pin_id WHERE l.user_id <> p.author_id
        UNION ALL
        SELECT p.author_id, c.author_id, 'pin_comment', p.id, NULL, left(c.body, 120), c.created_at
          FROM comments c JOIN pins p ON p.id = c.pin_id WHERE c.author_id <> p.author_id
        UNION ALL
        SELECT t.author_id, c.author_id, 'comment_reply', c.pin_id, NULL, left(c.body, 120), c.created_at
          FROM comments c JOIN comments t ON t.id = c.parent_id JOIN pins p ON p.id = c.pin_id
          WHERE c.author_id <> t.author_id AND t.author_id <> p.author_id
        UNION ALL
        SELECT gm.developer_id, r.author_id, 'game_review', NULL, gm.id, r.rating || '/5', r.created_at
          FROM reviews r JOIN games gm ON gm.id = r.game_id WHERE r.author_id <> gm.developer_id
        UNION ALL
        SELECT author_id, NULL, 'pin_banned', id, NULL, ban_reason, banned_at FROM pins WHERE banned_at IS NOT NULL
        ON CONFLICT DO NOTHING""")
    conn.execute("UPDATE notifications SET read_at = created_at + interval '1 hour' "
                 "WHERE created_at < now() - interval '1 day'")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    cfg = config.load()
    try:
        seed(cfg["DATABASE_URL"], Path(cfg["UPLOAD_DIR"]))
    except psycopg.Error as e:
        sys.exit(f"seed failed: {e}")
