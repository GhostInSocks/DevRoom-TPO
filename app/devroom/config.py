"""All configuration comes from environment variables (12-factor).

The same code runs in Vagrant, cloud-init, and later Docker/Kubernetes;
only the environment changes.
"""
import os
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable {name}")
    return value


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def load() -> dict:
    return {
        # e.g. postgresql://devroom:secret@localhost:5432/devroom
        "DATABASE_URL": _required("DEVROOM_DATABASE_URL"),
        # e.g. redis://localhost:6379/0
        "REDIS_URL": os.environ.get("DEVROOM_REDIS_URL", "redis://localhost:6379/0"),
        # Signs CSRF tokens. Generate with: python3 -c "import secrets; print(secrets.token_hex(32))"
        "SECRET_KEY": _required("DEVROOM_SECRET_KEY"),
        # Must be true in production (HTTPS). Set false only for plain-HTTP local testing.
        "SESSION_COOKIE_SECURE": _bool("DEVROOM_COOKIE_SECURE", True),
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_NAME": "devroom_session",
        "SESSION_TTL_SECONDS": int(os.environ.get("DEVROOM_SESSION_TTL", 30 * 24 * 3600)),  # 30 days
        "DB_POOL_MAX": int(os.environ.get("DEVROOM_DB_POOL_MAX", 5)),
        # How many reverse proxies (nginx) sit in front of the app; used to trust X-Forwarded-For.
        "TRUSTED_PROXIES": int(os.environ.get("DEVROOM_TRUSTED_PROXIES", 1)),
        "WTF_CSRF_TIME_LIMIT": None,  # token lives as long as the session
        # Whole request limit: a 10 MB image plus the other form fields.
        "MAX_CONTENT_LENGTH": 11 * 1024 * 1024,
        "MAX_IMAGE_BYTES": 10 * 1024 * 1024,
        # Uploaded pin images. Default app/uploads (already in .gitignore); the app user must be able to write here.
        "UPLOAD_DIR": os.environ.get("DEVROOM_UPLOAD_DIR", str(APP_ROOT / "uploads")),
    }
