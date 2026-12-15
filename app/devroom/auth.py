"""Registration, login, logout and "who am I" (JSON API)."""
import logging
import re

import psycopg
from flask import Blueprint, g, jsonify, request, session
from flask_wtf.csrf import generate_csrf

from . import db, media
from .http import ApiError, body, login_required
from .security import hash_password, hit_rate_limit, needs_rehash, safe_next, verify_password

bp = Blueprint("auth", __name__, url_prefix="/api")
log = logging.getLogger("devroom.auth")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{4,16}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PASSWORD_MIN, PASSWORD_MAX = 10, 256


def user_json(user: dict | None) -> dict | None:
    if not user:
        return None
    return {"id": user["id"], "username": user["username"], "avatar_url": media.media_url(user.get("avatar_path"))}


@bp.get("/me")
def me():
    # The CSRF token lives in the session; the frontend sends it back in the
    # X-CSRFToken header on every POST/PUT/DELETE.
    return jsonify(user=user_json(g.user), csrf_token=generate_csrf())


def validate_registration(username: str, email: str, password: str) -> dict:
    errors = {}
    if not USERNAME_RE.match(username):
        errors["username"] = "4-16 letters, numbers or underscores."
    if len(email) > 254 or not EMAIL_RE.match(email):
        errors["email"] = "Enter a valid email address."
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        errors["password"] = f"Password must be {PASSWORD_MIN}-{PASSWORD_MAX} characters."
    return errors


@bp.post("/register")
def register():
    if g.user:
        raise ApiError(400, "You are already logged in.")
    data = body()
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
            "INSERT INTO users (username, email, password_hash) VALUES (%s, %s, %s) RETURNING id, username",
            (username, email, hash_password(password)),
        )
    except psycopg.errors.UniqueViolation as e:
        field = "username" if "username" in (e.diag.constraint_name or "") else "email"
        msg = "That username is taken." if field == "username" else "That email is already registered."
        raise ApiError(409, msg, fields={field: msg}) from None

    log.info("register user_id=%s username=%s ip=%s", user["id"], user["username"], request.remote_addr)
    _start_session(user["id"])
    return jsonify(user=user_json(user), csrf_token=generate_csrf()), 201


@bp.post("/login")
def login():
    data = body()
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
        "SELECT id, username, avatar_path, password_hash FROM users WHERE lower(username) = lower(%s) OR lower(email) = lower(%s)",
        (login_name, login_name),
    )
    if not verify_password(user["password_hash"] if user else None, password):
        log.info("login failed login=%s ip=%s", login_name, request.remote_addr)
        raise ApiError(401, "Wrong username/email or password.")  # same message either way

    if needs_rehash(user["password_hash"]):  # argon2 parameters were upgraded since this hash was made
        db.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(password), user["id"]))

    log.info("login ok user_id=%s ip=%s", user["id"], request.remote_addr)
    _start_session(user["id"])
    return jsonify(user=user_json(user), csrf_token=generate_csrf(), next=safe_next(data.get("next")))


@bp.post("/logout")
@login_required
def logout():
    session.clear()  # empty session -> Redis key and cookie are deleted
    return jsonify(ok=True)


def _start_session(user_id: int) -> None:
    session.clear()
    session.regenerate()  # new session id: blocks session fixation
    session["uid"] = user_id
    g.pop("csrf_token", None)  # the old token was in the cleared session; issue a new one
