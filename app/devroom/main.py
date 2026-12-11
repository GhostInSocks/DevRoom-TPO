from flask import Blueprint, current_app, jsonify, send_from_directory

from . import db

bp = Blueprint("main", __name__)


@bp.get("/")
def index():
    """The single-page frontend; it talks to the JSON API under /api."""
    resp = send_from_directory(current_app.static_folder, "index.html", max_age=0)
    resp.headers["Cache-Control"] = "no-cache"  # always pick up a new frontend after deploy
    return resp


@bp.get("/healthz")
def healthz():
    """Used by monitoring and load balancers: 200 only if DB and Redis both answer."""
    status = {}
    try:
        db.one("SELECT 1")
        status["database"] = "ok"
    except Exception as e:  # report, don't crash
        status["database"] = f"error: {type(e).__name__}"
    try:
        current_app.extensions["redis"].ping()
        status["redis"] = "ok"
    except Exception as e:
        status["redis"] = f"error: {type(e).__name__}"

    healthy = all(v == "ok" for v in status.values())
    return jsonify(status=("ok" if healthy else "degraded"), checks=status), (200 if healthy else 503)
