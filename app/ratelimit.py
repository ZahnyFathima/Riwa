"""In-memory sliding-window rate limiting (fine for a single API instance).

For several instances, swap the store for Redis; the call sites stay the same."""

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.config import get_settings
from app.errors import ApiError


class SlidingWindow:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_seconds: float) -> tuple[bool, int]:
        """Record a hit. Returns (allowed, retry_after_seconds)."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window_seconds:
                q.popleft()
            if len(q) >= limit:
                return False, max(1, int(q[0] + window_seconds - now) + 1)
            q.append(now)
            if len(self._hits) > 50_000:  # crude memory cap
                self._hits = defaultdict(deque, {k: v for k, v in self._hits.items() if v})
            return True, 0

    def count(self, key: str, window_seconds: float) -> int:
        now = time.monotonic()
        with self._lock:
            q = self._hits.get(key)
            if not q:
                return 0
            while q and q[0] <= now - window_seconds:
                q.popleft()
            return len(q)

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._hits.clear()
            else:
                self._hits.pop(key, None)


store = SlidingWindow()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def enforce(key: str, limit: int, window_seconds: float) -> None:
    if not get_settings().rate_limit_enabled:
        return
    allowed, retry_after = store.hit(key, limit, window_seconds)
    if not allowed:
        raise ApiError(429, "RATE_LIMITED", retry_after=retry_after)


def limit(bucket: str, max_hits: int, window_seconds: float):
    """FastAPI dependency: per-IP limit for a named bucket."""

    def _dep(request: Request) -> None:
        enforce(f"{bucket}:{client_ip(request)}", max_hits, window_seconds)

    return _dep


# --- login lockout: 5 failures for one email in 15 minutes locks that email for 15 minutes.
LOGIN_FAIL_LIMIT = 5
LOGIN_FAIL_WINDOW = 15 * 60


def login_locked(email: str) -> bool:
    if not get_settings().rate_limit_enabled:
        return False
    return store.count(f"loginfail:{email}", LOGIN_FAIL_WINDOW) >= LOGIN_FAIL_LIMIT


def record_login_failure(email: str) -> None:
    store.hit(f"loginfail:{email}", 10_000, LOGIN_FAIL_WINDOW)


def clear_login_failures(email: str) -> None:
    store.reset(f"loginfail:{email}")
