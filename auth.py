import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict, deque

import db

COOKIE_NAME = "serdunkin_session"
SESSION_TOKENS: set[str] = set()
FAILED_LOGINS: dict[str, deque[float]] = defaultdict(deque)
RATE_WINDOW_SECONDS = 60
MAX_FAILED_LOGINS = 5


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, salt_hex, digest_hex = encoded.split("$", 2)
        if algorithm != "scrypt":
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def initialize_password() -> None:
    saved_hash = db.get_setting("password_hash")
    if saved_hash:
        return
    password = os.getenv("APP_PASSWORD", "")
    if not password:
        raise RuntimeError(
            "APP_PASSWORD is required on first run. Set it in the process "
            "environment or .env, then restart."
        )
    db.set_setting("password_hash", hash_password(password))


def authenticated(token: str | None) -> bool:
    return bool(token and token in SESSION_TOKENS)


def login_delay(client_id: str) -> int:
    now = time.monotonic()
    attempts = FAILED_LOGINS[client_id]
    while attempts and now - attempts[0] >= RATE_WINDOW_SECONDS:
        attempts.popleft()
    if len(attempts) >= MAX_FAILED_LOGINS:
        return max(1, int(RATE_WINDOW_SECONDS - (now - attempts[0])))
    return 0


def record_failed_login(client_id: str) -> None:
    FAILED_LOGINS[client_id].append(time.monotonic())


def successful_login(client_id: str) -> str:
    FAILED_LOGINS.pop(client_id, None)
    token = secrets.token_urlsafe(32)
    SESSION_TOKENS.add(token)
    return token


def logout(token: str | None) -> None:
    if token:
        SESSION_TOKENS.discard(token)


def clear_sessions() -> None:
    SESSION_TOKENS.clear()
