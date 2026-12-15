# DevRoom app

A visual board platform for indie game developers ("Pinterest for indie devs"): pins of concepts, pixel art and mechanics, boards, game reviews, following, and comments anchored to an exact spot on an image.

The frontend is a single page (`devroom/static/index.html`) served by Flask at `/`. It talks to a JSON API under `/api`. Sessions live in Redis, data in PostgreSQL, uploaded images on disk.

## User stories → API

| Story | Endpoints |
|---|---|
| Register / log in / log out | `POST /api/register`, `POST /api/login`, `POST /api/logout`, `GET /api/me` |
| Developer publishes pins (image, tags, game) | `POST /api/pins` (multipart), `GET /api/games/mine`, `GET /media/<file>` |
| Browse, search, filter | `GET /api/pins?q=&category=&following=1`, `GET /api/pins/<id>` |
| Save pins to boards (one pin on many boards) | `GET/POST /api/boards`, `GET /api/boards/<id>`, `PUT/DELETE /api/boards/<id>/pins/<pin>`, `GET /api/boards/saved` (all pins I saved) |
| Comment on an exact spot (x, y), reply in threads | `GET/POST /api/pins/<id>/comments`, `POST /api/comments/<id>/resolve` (pin author) |
| Rate a game 1–5 with pros/cons, once per user | `GET /api/games/<id>/reviews`, `PUT /api/games/<id>/review` |
| Thumbs up for useful comments, once per user | `POST /api/comments/<id>/vote` (toggle) |
| Follow a developer | `PUT/DELETE /api/users/<name>/follow` |
| Profiles: followers, following, pins, boards | `GET /api/users/<name>`, `GET /api/users/<name>/followers`, `.../following`, `.../pins`, `.../boards` (private boards only for the owner) |
| Own profile: bio and profile picture | `PATCH /api/me/profile`, `POST/DELETE /api/me/avatar` (multipart, max 5 MB) |
| Edit or delete your own pin | `PATCH /api/pins/<id>` (title, description, category, tags, game), `DELETE /api/pins/<id>` (author only) |
| Organize boards | `PATCH/DELETE /api/boards/<id>` (name, description, private), `POST /api/boards/<id>/pins/<pin>/move` |
| Like a pin (heart) | `PUT/DELETE /api/pins/<id>/like` |
| Notifications (like, comment, reply, follow, game rating, pin banned) | `GET /api/notifications`, `GET /api/notifications/unread`, `POST /api/notifications/read` |
| Report a pin; moderators ban or unban it | `POST /api/pins/<id>/report`, `GET /api/admin/reports`, `POST /api/admin/pins/<id>/ban`, `.../unban`, `.../dismiss` |
| Several accounts in one browser (max 5) | `POST /api/login` / `POST /api/register` with `"add": true`, `POST /api/accounts/switch`, `POST /api/logout` (`{"all": true}` logs out of all) |

Visitors who are not logged in can browse for a few seconds; after about 5 seconds of scrolling a login wall
(like Pinterest) asks them to log in or register. After logging in they return to the page they were on.
"+ Create pin" is only shown to logged-in users.

**Moderators.** Give someone moderator rights on the server with `python3 -m devroom.admin grant <username>`
(`revoke` takes them away). A banned pin disappears for everybody except its author (who sees the reason and
gets a notification) and the moderators. In the demo data the moderator is `moderator`.

**Sessions.** A login lasts 30 days. Each user has a random `session_key`; the session stores it next to the user
id and only counts while both match. So an old cookie can never log you in as somebody else (for example after
the database was reset and the ids were reused).

All POST/PUT/DELETE requests need the CSRF token from `GET /api/me` in the `X-CSRFToken` header. Errors are JSON: `{"error": "..."}`.

## Layout

```
devroom/
  __init__.py   create_app(): config, DB pool, Redis sessions, CSRF, JSON errors, blueprints
  config.py     settings from DEVROOM_* environment variables
  db.py         psycopg pool; one()/all()/execute()/transaction() helpers (plain SQL, no ORM)
  http.py       ApiError, input parsing, login_required
  sessions.py   server-side sessions in Redis (cookie holds only a random id)
  security.py   argon2id hashing, Redis rate limiter, safe_next
  images.py     image type/size from file headers + PNG writer (no Pillow needed)
  media.py      storing/deleting uploaded files with random names (pins, profile pictures)
  auth.py       register/login/logout/me
  pins.py       pins, search, upload, /media
  boards.py     boards
  comments.py   spatial comments, replies, votes, resolve
  games.py      my games, reviews
  users.py      profiles, followers/following, bio, profile picture, follow
  notifications.py  notify() helper and the notifications API
  admin.py      moderation API (reports, ban, unban) and the "grant moderator" command
  main.py       / (frontend), /healthz
  migrate.py    applies migrations/*.sql once each
  seed.py       demo content: 22 users (1 moderator), 100 pins, boards, follows, likes, comments, reviews,
                reports, a banned pin and the notifications they produced
  static/index.html   the frontend
migrations/     001_init.sql (schema), 002_categories_follows.sql, 003_profiles.sql, 004_social.sql
tests/          pytest suite (unit, API/E2E over HTTP, DB constraints)
```

## Run locally (Ubuntu 24.04)

```bash
sudo apt install -y $(cat packages.txt) postgresql redis-server
sudo -u postgres psql -c "CREATE ROLE devroom LOGIN PASSWORD 'devpass'" -c "CREATE DATABASE devroom OWNER devroom"
cp .env.example .env          # edit the values
set -a; . ./.env; set +a
python3 -m devroom.migrate
python3 -m devroom.seed       # optional demo content; demo users' password: devroom-demo
gunicorn wsgi:app             # http://127.0.0.1:8000
```

No new packages were added for the frontend/backend connection: images are checked with our own code in `images.py`, so Vagrant and cloud-init need no changes.

## Tests

```bash
sudo apt install -y python3-pytest
sudo -u postgres psql -c "CREATE DATABASE devroom_test OWNER devroom"
export DEVROOM_TEST_DATABASE_URL=postgresql://devroom:devpass@localhost:5432/devroom_test
export DEVROOM_TEST_REDIS_URL=redis://localhost:6379/15
python3 -m pytest
```

The test database and Redis DB 15 are wiped by the tests: never point them at real data.

| Kind | Files | Examples |
|---|---|---|
| Functional / E2E (black box, over HTTP) | `test_pins_boards.py`, `test_feedback.py`, `test_auth.py`, `test_profiles.py`, `test_editing.py`, `test_social.py` | every user story, search, private boards, follow feed, profiles, profile pictures, editing and deleting pins, organizing boards, likes, notifications, reports and bans, switching accounts |
| Integration (grey box, real DB/Redis) | `test_auth.py`, `test_db_constraints.py`, `test_seed.py` | migrations, UNIQUE/CHECK constraints, sessions in Redis, 429 rate limit, CSRF |
| Unit (white box) | `test_unit.py` | image header parsing, `safe_next`, Argon2id |

Running the whole suite on every change is the regression test.

## Security

| Measure | Where |
|---|---|
| argon2id password hashing, auto-rehash on login | `security.py` |
| Same error and timing for unknown user vs wrong password | `security.py`, `auth.py` |
| Server-side sessions, id regenerated on login, deleted on logout | `sessions.py`, `auth.py` |
| CSRF token on every POST/PUT/DELETE | `flask_wtf.CSRFProtect` |
| Login rate limit 20/10 min per IP, 10/10 min per account → 429 with `retry_after` | `auth.py` |
| Parameterised SQL only | everywhere |
| Uploads: type from file header (not name), 10 MB cap, random file names, `nosniff` | `pins.py`, `images.py` |
| Private boards look like missing ones (404) to others | `boards.py` |
| Only the pin's author resolves feedback; no voting for own comment; no rating own game | `comments.py`, `games.py` |
| The database rejects bad data too (CHECK/UNIQUE/foreign keys) | `migrations/` |
