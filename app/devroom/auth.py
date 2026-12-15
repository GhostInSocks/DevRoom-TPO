"""Registration, login, logout, "who am I" and switching between accounts (JSON API).

One browser session can hold up to MAX_ACCOUNTS logged-in accounts (like Pinterest's
"switch account"). The session stores, for each account, the user id AND that user's
random session_key; a session entry only counts while both still match the database.
"""
import logging
import re

import psycopg
from flask import Blueprint, g, jsonify, request, session
from flask_wtf.csrf import generate_csrf

from . import db, media
from .http import ApiError, body, login_required
from .notifications import unread_count
from .security import hash_password, hit_rate_limit, needs_rehash, safe_next, verify_password

bp = Blueprint("auth", __name__, url_prefix="/api")
log = logging.getLogger("devroom.auth")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{4,16}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PASSWORD_MIN, PASSWORD_MAX = 10, 256
MAX_ACCOUNTS = 5
USER_COLS = "id, username, avatar_path, is_admin, session_key::text AS session_key"


def user_json(user: dict | None) -> dict | None:
    if not user:
        return None
    return {"id": user["id"], "username": user["username"], "avatar_url": media.media_url(user.get("avatar_path")),
            "is_admin": bool(user.get("is_admin"))}


def session_accounts() -> list[dict]:
    """The accounts stored in this session that are still valid, active one first."""
    pairs = [p for p in session.get("accounts", []) if isinstance(p, list) and len(p) == 2]
    if not pairs:
        return []
    rows = db.all(f"SELECT {USER_COLS} FROM users WHERE id = ANY(%s)", ([p[0] for p in pairs],))
    by_id = {r["id"]: r for r in rows}
    valid = [by_id[uid] for uid, key in pairs if uid in by_id and by_id[uid]["session_key"] == key]
    if len(valid) != len(pairs):  # drop accounts that were deleted or logged out everywhere
        session["accounts"] = [[u["id"], u["session_key"]] for u in valid]
    return valid


def load_user() -> None:
    """Runs before every request: g.user is the active account, or None."""
    g.user = None
    uid, key = session.get("uid"), session.get("key")
    if uid is None:
        return
    g.user = db.one(f"SELECT {USER_COLS} FROM users WHERE id = %s AND session_key::text = %s", (uid, key))
    if g.user is None:  # deleted, logged out everywhere, or a stale session from another database
        others = [a for a in session_accounts() if a["id"] != uid]
        if others:
            _activate(others[0])
            g.user = others[0]
        else:
            session.clear()


def _me() -> dict:
    """Active user, the other logged-in accounts, unread notifications and a CSRF token."""
    accounts = session_accounts() if g.user else []
    return {
        "user": user_json(g.user),
        "accounts": [user_json(a) for a in accounts if a["id"] != g.user["id"]] if g.user else [],
        "unread": unread_count(g.user["id"]) if g.user else 0,
        "max_accounts": MAX_ACCOUNTS,
        "csrf_token": generate_csrf(),
    }


@bp.get("/me")
def me():
    # The CSRF token lives in the session; the frontend sends it back in the
    # X-CSRFToken header on every POST/PUT/PATCH/DELETE.
    return jsonify(_me())


def validate_registration(username: str, email: str, password: str) -> dict:
    errors = {}
    if not USERNAME_RE.match(username):
        errors["username"] = "4-16 letters, numbers or underscores."
    if len(email) > 254 or not EMAIL_RE.match(email):
        errors["email"] = "Enter a valid email address."
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        errors["password"] = f"Password must be {PASSWORD_MIN}-{PASSWORD_MAX} characters."
    return errors


def _check_room(add: bool) -> None:
    if add and len(session_accounts()) >= MAX_ACCOUNTS:
        raise ApiError(409, f"You can be logged in to at most {MAX_ACCOUNTS} accounts at once. Log out of one first.")


@bp.post("/register")
def register():
    data = body()
    add = data.get("add") is True
    if g.user and not add:
        raise ApiError(400, "You are already logged in.")
    _check_room(add)
    username = str(data.get("username", "")).strip()
    email = str(data.get("email", "")).strip()
    password = str(data.get("password", ""))

    if wait := hit_rate_limit(f"register:{request.remote_addr}", limit=10, window_seconds=3600):
        raise ApiError(429, "Too many registrations from this address.", retry_after=wait)

    errors = validate_registration(username, email, password)
    if errors:
        raise ApiError(400, "Please fix the highlighted fields.", fields=errors)
    try:
        user = db.one(
            f"INSERT INTO users (username, email, password_hash) VALUES (%s, %s, %s) RETURNING {USER_COLS}",
            (username, email, hash_password(password)),
        )
    except psycopg.errors.UniqueViolation as e:
        field = "username" if "username" in (e.diag.constraint_name or "") else "email"
        msg = "That username is taken." if field == "username" else "That email is already registered."
        raise ApiError(409, msg, fields={field: msg}) from None

    log.info("register user_id=%s username=%s ip=%s", user["id"], user["username"], request.remote_addr)
    _start_session(user, keep_others=add)
    return jsonify(_me()), 201


@bp.post("/login")
def login():
    data = body()
    add = data.get("add") is True
    login_name = str(data.get("login", "")).strip()
    password = str(data.get("password", ""))

    # Two limits: per IP (one attacker, many accounts) and per account (many IPs, one account).
    wait = hit_rate_limit(f"login:ip:{request.remote_addr}", limit=20, window_seconds=600) or hit_rate_limit(
        f"login:user:{login_name.lower()}", limit=10, window_seconds=600
    )
    if wait:
        log.warning("login rate-limited login=%s ip=%s", login_name, request.remote_addr)
        raise ApiError(429, "Too many login attempts. Please wait before trying again.", retry_after=wait)

    user = db.one(
        f"SELECT {USER_COLS}, password_hash FROM users WHERE lower(username) = lower(%s) OR lower(email) = lower(%s)",
        (login_name, login_name),
    )
    if not verify_password(user["password_hash"] if user else None, password):
        log.info("login failed login=%s ip=%s", login_name, request.remote_addr)
        raise ApiError(401, "Wrong username/email or password.")  # same message either way

    if needs_rehash(user["password_hash"]):  # argon2 parameters were upgraded since this hash was made
        db.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(password), user["id"]))

    if add and not any(a["id"] == user["id"] for a in session_accounts()):
        _check_room(True)
    log.info("login ok user_id=%s ip=%s add=%s", user["id"], request.remote_addr, add)
    _start_session(user, keep_others=add)
    return jsonify(_me() | {"next": safe_next(data.get("next"))})


@bp.post("/accounts/switch")
@login_required
def switch_account():
    name = str(body().get("username", "")).lower()
    target = next((a for a in session_accounts() if a["username"].lower() == name), None)
    if target is None:
        raise ApiError(404, "That account is not logged in here. Use \"Add account\".")
    _activate(target)
    g.user = target
    log.info("switch account user_id=%s ip=%s", target["id"], request.remote_addr)
    return jsonify(_me())


@bp.post("/logout")
@login_required
def logout():
    """Logs out the active account (the next one becomes active), or all with {"all": true}."""
    others = [] if body().get("all") is True else [a for a in session_accounts() if a["id"] != g.user["id"]]
    if not others:
        session.clear()  # empty session -> Redis key and cookie are deleted
        g.user = None
        # No new token here: the session is gone (also in Redis); the page calls /api/me again.
        return jsonify(ok=True, user=None, accounts=[], unread=0)
    session["accounts"] = [[a["id"], a["session_key"]] for a in others]
    _activate(others[0])
    g.user = others[0]
    return jsonify(_me() | {"ok": True})


def _activate(user: dict) -> None:
    session["uid"], session["key"] = user["id"], user["session_key"]


def _start_session(user: dict, keep_others: bool) -> None:
    others = [[a["id"], a["session_key"]] for a in session_accounts() if a["id"] != user["id"]] if keep_others else []
    session.clear()
    session.regenerate()  # new session id: blocks session fixation
    session["accounts"] = [[user["id"], user["session_key"]]] + others[: MAX_ACCOUNTS - 1]
    _activate(user)
    g.user = user
    g.pop("csrf_token", None)  # the old token was in the cleared session; issue a new one
