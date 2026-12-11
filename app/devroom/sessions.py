"""Server-side sessions stored in Redis.

The cookie holds only a random 256-bit session id. The data (user id,
CSRF token) lives in Redis under "session:<id>" with a TTL, so:
  - logout really invalidates the session (deleting the key),
  - any number of app instances can share sessions (needed for scaling later),
  - nothing sensitive is stored in the browser.
"""
import json
import secrets

from flask.sessions import SessionInterface, SessionMixin
from werkzeug.datastructures import CallbackDict

KEY_PREFIX = "session:"


class RedisSession(CallbackDict, SessionMixin):
    def __init__(self, initial=None, sid=None, new=False):
        def on_update(_):
            self.modified = True

        super().__init__(initial, on_update)
        self.sid = sid
        self.new = new
        self.modified = False
        self.old_sid = None

    def regenerate(self) -> None:
        """New id after login, so an id planted before login is useless (session fixation)."""
        self.old_sid = self.sid
        self.sid = _new_sid()
        self.modified = True


def _new_sid() -> str:
    return secrets.token_urlsafe(32)


class RedisSessionInterface(SessionInterface):
    def __init__(self, redis_client, ttl_seconds: int):
        self.redis = redis_client
        self.ttl = ttl_seconds

    def open_session(self, app, request):
        sid = request.cookies.get(self.get_cookie_name(app))
        if sid and len(sid) <= 64:
            raw = self.redis.get(KEY_PREFIX + sid)
            if raw is not None:
                return RedisSession(json.loads(raw), sid=sid)
        # Unknown/expired/missing cookie: start fresh with a new id (never reuse the client's).
        return RedisSession(sid=_new_sid(), new=True)

    def save_session(self, app, session, response):
        name = self.get_cookie_name(app)
        domain = self.get_cookie_domain(app)
        path = self.get_cookie_path(app)

        if session.old_sid:
            self.redis.delete(KEY_PREFIX + session.old_sid)

        if not session:
            # Empty session: drop server data and the cookie. Anonymous
            # visitors who never touch the session never get a cookie at all.
            if not session.new:
                self.redis.delete(KEY_PREFIX + session.sid)
                response.delete_cookie(name, domain=domain, path=path)
            return

        if session.modified or session.new:
            self.redis.setex(KEY_PREFIX + session.sid, self.ttl, json.dumps(dict(session)))
        else:
            self.redis.expire(KEY_PREFIX + session.sid, self.ttl)  # sliding expiry

        response.set_cookie(
            name,
            session.sid,
            max_age=self.ttl,
            httponly=self.get_cookie_httponly(app),
            secure=self.get_cookie_secure(app),
            samesite=self.get_cookie_samesite(app),
            domain=domain,
            path=path,
        )
        response.vary.add("Cookie")
