"""Sign-in: accounts with three roles, scrypt password hashes, HS256 JWT bearer tokens.

- master: sees and manages everyone. The ADMIN_EMAIL / ADMIN_PASSWORD account in the server settings is always a
  master admin (it is not in the database, so nobody can lock the owner out); more can be added in the app.
- admin: everything, but never sees that a master admin exists.
- user: the whole newsroom, without user management; never sees a master admin either.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db

bearer = HTTPBearer(auto_error=False)

MASTER, ADMIN, USER = "master", "admin", "user"
# Which roles each role may see, create and change.
MANAGES: dict[str, tuple[str, ...]] = {MASTER: (MASTER, ADMIN, USER), ADMIN: (ADMIN, USER), USER: ()}


@dataclass(frozen=True)
class CurrentUser:
    email: str
    role: str
    id: int = 0  # 0: the account in the server settings
    name: str = ""
    hidden_emails: frozenset[str] = frozenset()  # master admins this person must not learn about
    hidden_ids: frozenset[int] = frozenset()  # the same people by id

    @property
    def built_in(self) -> bool:
        return self.id == 0


# ---- Passwords --------------------------------------------------------------------------------------
_N, _R, _P = 2**14, 8, 1  # about 16 MB and 50 ms a try


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        want = base64.b64decode(digest)
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p))
    except ValueError:
        return False
    return hmac.compare_digest(got, want)


# Checked when there is no such account, so the answer takes as long as for a real one.
_NO_ACCOUNT = hash_password(secrets.token_urlsafe(16))


def normal_email(email: str) -> str:
    return email.strip().lower()


def is_built_in(email: str) -> bool:
    return normal_email(email) == normal_email(get_settings().admin_email)


def check_credentials(email: str, password: str) -> bool:
    """The master admin account in the server settings."""
    return is_built_in(email) and hmac.compare_digest(password.encode(), get_settings().admin_password.encode())


def sign_in(db: Session, email: str, password: str) -> CurrentUser | None:
    """The account these details belong to, or None. A switched-off account gets a 403 that says so."""
    from app.models import User

    if is_built_in(email):
        if check_credentials(email, password):
            return built_in_user()
        verify_password(password, _NO_ACCOUNT)
        return None
    user = db.scalar(select(User).where(User.email == normal_email(email)))
    if not verify_password(password, user.password_hash if user else _NO_ACCOUNT) or user is None:
        return None
    if not user.active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account is switched off. Ask an admin to switch it back on.")
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    return CurrentUser(email=user.email, role=user.role, id=user.id, name=user.name)


def built_in_user() -> CurrentUser:
    return CurrentUser(email=normal_email(get_settings().admin_email), role=MASTER, name="Main account")


# ---- Tokens -----------------------------------------------------------------------------------------
def create_token(email: str, user_id: int = 0, version: int = 0) -> str:
    """The role is not in the token: it is read on every request, so a change applies at once. `version` goes up
    when the password changes, which signs out every other device."""
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": email, "iat": now, "exp": now + timedelta(hours=s.jwt_expire_hours)}
    if user_id:
        payload |= {"uid": user_id, "ver": version}
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def create_link_token(user, hours: int) -> str:
    """For the link in an invite or password email. Setting a password raises the version, so it works once; changing
    the account's email ends it too."""
    payload = {"use": "set-password", "sub": user.email, "uid": user.id, "ver": user.token_version,
               "exp": datetime.now(timezone.utc) + timedelta(hours=hours)}
    return jwt.encode(payload, get_settings().jwt_secret, algorithm="HS256")


def user_for_link(db: Session, token: str):
    """The account a link from an email belongs to, or None when the link is old, used or not ours."""
    from app.models import User

    try:
        p = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    user = db.get(User, p["uid"]) if p.get("use") == "set-password" else None
    ok = user is not None and user.active and (user.email, user.token_version) == (p.get("sub"), p.get("ver"))
    return user if ok else None


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> CurrentUser:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = jwt.decode(creds.credentials, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from e
    if payload.get("use"):  # a link from an email is not a session
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    uid = payload.get("uid")
    if uid is None:  # the server settings account (also tokens made before there were user accounts)
        if not is_built_in(payload.get("sub") or ""):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
        return built_in_user()

    from app.models import User

    rows = db.scalars(select(User).where(or_(User.id == uid, User.role == MASTER))).all()
    me = next((u for u in rows if u.id == uid), None)
    ok = me is not None and me.active and me.token_version == payload.get("ver")
    found = CurrentUser(
        email=me.email, role=me.role, id=me.id, name=me.name,
        hidden_emails=frozenset() if me.role == MASTER else frozenset(
            {normal_email(get_settings().admin_email), *(u.email for u in rows if u.role == MASTER)}),
        hidden_ids=frozenset() if me.role == MASTER else frozenset({0, *(u.id for u in rows if u.role == MASTER)}),
    ) if me is not None else None
    db.rollback()  # give the connection back: some requests wait minutes for the AI
    if not ok or found is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your session has ended. Sign in again.")
    return found


_hidden: ContextVar[frozenset[str]] = ContextVar("hidden_emails", default=frozenset())


async def require_user(user: CurrentUser = Depends(current_user)) -> str:
    """Anyone signed in; gives their email. Async on purpose: what it sets here is still set when the answer is
    built (a plain function would run in its own thread and lose it)."""
    _hidden.set(user.hidden_emails)
    return user.email


def is_hidden(email: str | None) -> bool:
    """Whether this is a master admin the person asking must not learn about."""
    return bool(email) and normal_email(email) in _hidden.get()


def require_manager(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    if not MANAGES.get(user.role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can manage users.")
    return user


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
