"""Small helpers shared by all API modules: errors, input parsing, login guard."""
import functools

from flask import g, jsonify, request


class ApiError(Exception):
    """Raise anywhere in a view; becomes {"error": message} with the given status."""

    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


def error_response(e: ApiError):
    resp = jsonify(error=e.message, **e.extra)
    resp.status_code = e.status
    return resp


def body() -> dict:
    """JSON request body as a dict (empty dict if missing)."""
    data = request.get_json(silent=True)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ApiError(400, "Expected a JSON object.")
    return data


def text(data: dict, key: str, *, min_len=0, max_len=2000, label=None) -> str:
    value = data.get(key, "")
    if not isinstance(value, str):
        raise ApiError(400, f"{label or key} must be text.")
    value = value.strip()
    if not min_len <= len(value) <= max_len:
        if min_len and not value:
            raise ApiError(400, f"{label or key.capitalize()} is required.")
        raise ApiError(400, f"{label or key.capitalize()} must be {min_len}-{max_len} characters.")
    return value


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            raise ApiError(401, "Log in to do that.")
        return view(*args, **kwargs)

    return wrapped


def like_pattern(q: str) -> str:
    """User text -> ILIKE pattern, with % and _ treated literally."""
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
