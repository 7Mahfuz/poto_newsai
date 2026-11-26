"""Prototype auth: one admin account from env, HS256 JWT bearer tokens."""

from __future__ import annotations

import hmac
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
