"""Prototype auth: one admin account from env, HS256 JWT bearer tokens."""

from __future__ import annotations

import hmac
import threading
import time
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings

bearer = HTTPBearer(auto_error=False)


def check_credentials(email: str, password: str) -> bool:
    s = get_settings()
    return hmac.compare_digest(email.lower().strip(), s.admin_email.lower()) and hmac.compare_digest(
        password, s.admin_password
    )


def create_token(email: str) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": email, "role": "admin", "iat": now, "exp": now + timedelta(hours=s.jwt_expire_hours)}
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def require_admin(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = jwt.decode(creds.credentials, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from e
    if payload.get("role") != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin only")
    return payload["sub"]


# ---- Startup safety ---------------------------------------------------------------------------------
PLACEHOLDER_SECRETS = {"", "change-me", "dev-secret-change-me", "change-me-to-a-long-random-string"}


def insecure_settings(s=None) -> list[str]:
    """Problems that make a deployment trivially accessible. Empty list = fine."""
    s = s or get_settings()
    problems = []
    if s.admin_password in PLACEHOLDER_SECRETS or len(s.admin_password) < 12:
        problems.append("ADMIN_PASSWORD is a placeholder or shorter than 12 characters")
    if s.jwt_secret in PLACEHOLDER_SECRETS or len(s.jwt_secret) < 32:
        problems.append("JWT_SECRET is a placeholder or shorter than 32 characters")
    return problems


# ---- Login throttling -------------------------------------------------------------------------------
class LoginThrottle:
    """At most `limit` failed logins per client within `window` seconds, then a cooldown.

    In-memory and per process: enough to stop password guessing against a single small API."""

    def __init__(self, limit: int = 5, window: float = 900.0):
        self.limit, self.window = limit, window
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        fails = [t for t in self._fails.get(key, []) if now - t < self.window]
        if fails:
            self._fails[key] = fails
        else:
            self._fails.pop(key, None)
        return fails

    def retry_after(self, key: str) -> int:
        """Seconds until this client may try again (0 = allowed now)."""
        now = time.monotonic()
        with self._lock:
            fails = self._recent(key, now)
            return int(self.window - (now - fails[0])) + 1 if len(fails) >= self.limit else 0

    def failed(self, key: str) -> None:
        with self._lock:
            self._fails.setdefault(key, []).append(time.monotonic())

    def succeeded(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)


login_throttle = LoginThrottle()


def client_key(request) -> str:
    """Behind Render's proxy the client is the last X-Forwarded-For hop (the one the proxy appended;
    earlier entries can be forged by the client)."""
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"
