"""Password hashing, rate limiting and redirect safety."""
from argon2 import PasswordHasher
# argon2-cffi 21.1 (Ubuntu 24.04 apt) names: InvalidHash; VerifyMismatchError subclasses VerificationError
from argon2.exceptions import InvalidHash, VerificationError
from flask import current_app

_hasher = PasswordHasher()  # argon2id with library defaults

# Verifying against this when the user does not exist makes "no such user"
# take as long as "wrong password", so response time doesn't reveal which usernames exist.
_DUMMY_HASH = _hasher.hash("devroom-dummy-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerificationError, InvalidHash):
        return False


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)


def hit_rate_limit(bucket: str, limit: int, window_seconds: int) -> int:
    """Fixed-window counter in Redis.

    Returns 0 if this call is within the limit, otherwise the number of seconds
    until the window resets (so the client can show "try again in N s").
    """
    redis = current_app.extensions["redis"]
    key = f"ratelimit:{bucket}"
    pipe = redis.pipeline()
    pipe.incr(key)
    pipe.expire(key, window_seconds, nx=True)  # set TTL only on the first hit of the window
    pipe.ttl(key)
    count, _, ttl = pipe.execute()
    return 0 if count <= limit else max(int(ttl), 1)


def safe_next(target: str | None, default: str = "/") -> str:
    """Only allow redirects to local paths (blocks open redirects like //evil.com)."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return default
