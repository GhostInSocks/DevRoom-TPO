import logging

import redis
from flask import Flask, g, jsonify, session
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import config, db
from .http import ApiError, error_response
from .sessions import RedisSessionInterface

csrf = CSRFProtect()
log = logging.getLogger("devroom")


def create_app() -> Flask:
    # Logs go to stdout/stderr; systemd/journald (later Docker) collects them.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    app = Flask(__name__)
    app.config.update(config.load())

    # Behind nginx: trust X-Forwarded-For/Proto from that many proxies, so
    # request.remote_addr is the real client IP (rate limiting depends on it).
    if app.config["TRUSTED_PROXIES"] > 0:
        n = app.config["TRUSTED_PROXIES"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=n)

    db.init(app.config["DATABASE_URL"], app.config["DB_POOL_MAX"])
    redis_client = redis.Redis.from_url(app.config["REDIS_URL"], socket_timeout=2, decode_responses=True)
    app.extensions["redis"] = redis_client
    app.session_interface = RedisSessionInterface(redis_client, app.config["SESSION_TTL_SECONDS"])
    # Every POST/PUT/DELETE must carry the session's CSRF token in the X-CSRFToken header.
    csrf.init_app(app)

    @app.before_request
    def load_user():
        g.user = None
        uid = session.get("uid")
        if uid is not None:
            g.user = db.one("SELECT id, username, avatar_path FROM users WHERE id = %s", (uid,))
            if g.user is None:  # account deleted while logged in
                session.clear()

    # Every error is JSON: {"error": "..."} (the frontend shows the message).
    app.register_error_handler(ApiError, error_response)

    @app.errorhandler(CSRFError)
    def csrf_error(e):
        return jsonify(error="Your session expired. Reload the page and try again."), 400

    @app.errorhandler(HTTPException)
    def http_error(e):
        messages = {413: "Image is too large (max 10 MB).", 404: "Not found.", 405: "Method not allowed."}
        return jsonify(error=messages.get(e.code, e.name)), e.code

    @app.errorhandler(Exception)
    def server_error(e):
        log.exception("unhandled error")
        return jsonify(error="Something went wrong on our side."), 500

    from . import auth, boards, comments, games, main, pins, users

    for module in (main, auth, pins, boards, comments, games, users):
        app.register_blueprint(module.bp)
    return app
