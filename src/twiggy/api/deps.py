"""FastAPI dependencies: bearer auth and a small per-IP rate limiter for unauthenticated endpoints."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..config import get_settings
from ..db import session_scope
from ..errors import RateLimited, Unauthorized
from ..services import users

_bearer = HTTPBearer(auto_error=False, description="Token from /api/auth/login, /api/auth/signup or /api/eval/token")


def current_user_id(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> str:
    with session_scope() as session:
        return users.authenticate_token(session, creds.credentials if creds else None).id


class _SlidingWindow:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str, limit: int, window: float = 60.0) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                raise RateLimited("Too many requests. Please slow down.")
            q.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = _SlidingWindow()


def rate_limit_public(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    limiter.check(f"{request.url.path}:{ip}", get_settings().auth_rate_limit_per_minute)


__all__ = ["current_user_id", "rate_limit_public", "limiter", "Unauthorized"]
