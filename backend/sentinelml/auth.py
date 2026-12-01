"""Authentication: dashboard login sessions (signed cookies), project API keys and login throttling."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional, Tuple

API_KEY_PREFIX = "sml_"
SESSION_COOKIE_NAME = "sentinel_session"
MAX_FAILED_LOGINS = 5
FAILED_LOGIN_WINDOW_SECONDS = 300


def generate_api_key() -> Tuple[str, str, str]:
    """Returns (plain key shown once, hash stored, short prefix shown in the dashboard)."""
    plain_key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    return plain_key, hash_api_key(plain_key), plain_key[:10]


def hash_api_key(plain_key: str) -> str:
    return hashlib.sha256(plain_key.encode("utf-8")).hexdigest()


def api_key_matches(plain_key: Optional[str], stored_hash: str) -> bool:
    if not plain_key:
        return False
    return hmac.compare_digest(hash_api_key(plain_key), stored_hash)


def credentials_match(username: str, password: str, expected_username: str, expected_password: str) -> bool:
    # Compare both fields even when the first differs, so timing does not reveal which one was wrong.
    username_ok = hmac.compare_digest(username.encode("utf-8"), expected_username.encode("utf-8"))
    password_ok = hmac.compare_digest(password.encode("utf-8"), expected_password.encode("utf-8"))
    return username_ok and password_ok


class SessionSigner:
    """Stateless session tokens: base64(JSON payload) + HMAC-SHA256 signature."""

    def __init__(self, secret_key: str, lifetime_hours: int):
        self._key = secret_key.encode("utf-8")
        self.lifetime_seconds = lifetime_hours * 3600

    def _signature(self, encoded_payload: str) -> str:
        return hmac.new(self._key, encoded_payload.encode("ascii"), hashlib.sha256).hexdigest()

    def create(self, username: str) -> str:
        payload = {"user": username, "expires": int(time.time()) + self.lifetime_seconds}
        encoded_payload = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
        return f"{encoded_payload}.{self._signature(encoded_payload)}"

    def verify(self, token: Optional[str]) -> Optional[str]:
        """The username for a valid, unexpired token; otherwise None."""
        if not token or token.count(".") != 1:
            return None
        encoded_payload, signature = token.split(".")
        if not hmac.compare_digest(signature, self._signature(encoded_payload)):
            return None
        try:
            payload = json.loads(base64.urlsafe_b64decode(encoded_payload.encode("ascii")))
        except (ValueError, UnicodeDecodeError):
            return None
        if not isinstance(payload, dict) or payload.get("expires", 0) < time.time():
            return None
        return payload.get("user")


class LoginThrottle:
    """Refuses further login attempts from a client after repeated failures within a time window."""

    def __init__(self, max_failures: int = MAX_FAILED_LOGINS, window_seconds: int = FAILED_LOGIN_WINDOW_SECONDS):
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _recent_failures(self, client: str) -> Deque[float]:
        failures = self._failures[client]
        while failures and failures[0] < time.monotonic() - self.window_seconds:
            failures.popleft()
        return failures

    def is_blocked(self, client: str) -> bool:
        with self._lock:
            return len(self._recent_failures(client)) >= self.max_failures

    def record_failure(self, client: str) -> None:
        with self._lock:
            self._recent_failures(client).append(time.monotonic())

    def reset(self, client: str) -> None:
        with self._lock:
            self._failures.pop(client, None)
