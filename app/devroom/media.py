"""Uploaded image files (pins and profile pictures): checking, storing and deleting them.

Files get a random name (32 hex characters + extension), so a user can never choose a
path or guess another file. The database stores only that name.
"""
import logging
import secrets
from pathlib import Path

from flask import current_app

from .http import ApiError
from .images import sniff

log = logging.getLogger("devroom.media")


def media_url(name: str | None) -> str | None:
    return "/media/" + name if name else None


def read_image(upload, max_bytes: int, label: str = "Image") -> tuple[bytes, str, int, int]:
    """Read an uploaded file and check its real type from the file header.
    Returns (data, extension, width, height)."""
    if upload is None or not upload.filename:
        raise ApiError(400, "Choose an image to upload.")
    data = upload.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ApiError(413, f"{label} is too large (max {max_bytes // (1024 * 1024)} MB).")
    info = sniff(data)  # real type from the file header, not from the name
    if info is None:
        raise ApiError(415, "Only PNG, JPG, GIF or WebP images are supported.")
    ext, width, height = info
    return data, ext, width, height


def upload_dir() -> Path:
    d = Path(current_app.config["UPLOAD_DIR"])
    d.mkdir(parents=True, exist_ok=True)
    return d


def new_name(ext: str) -> str:
    return f"{secrets.token_hex(16)}.{ext}"


def remove(name: str | None) -> None:
    """Delete a stored file (after its database row is gone). Missing files are fine."""
    if not name:
        return
    try:
        (upload_dir() / name).unlink(missing_ok=True)
    except OSError:
        log.warning("could not delete media file %s", name)
