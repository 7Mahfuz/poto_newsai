"""Sign-in, your own account, and user management (admins)."""

import logging
import secrets

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import (
    MANAGES,
    MASTER,
    CurrentUser,
    built_in_user,
    client_key,
    create_link_token,
    create_token,
    current_user,
    hash_password,
    is_built_in,
    login_throttle,
    normal_email,
    require_manager,
    sign_in,
    user_for_link,
    verify_password,
)
from app.db import SessionLocal, get_db
from app.models import User, utcnow
from app.schemas import ForgotIn, LoginIn, MeOut, PasswordChange, SetPasswordIn, TokenOut, UserIn, UserOut, UserPatch
from app.services import mail

log = logging.getLogger("newsai.accounts")
router = APIRouter(prefix="/api", tags=["accounts"])


def _throttle(key: str, what: str, failed: bool = True) -> None:
    if wait := login_throttle.retry_after(key):
        minutes = max(1, round(wait / 60))
        raise HTTPException(
            429,
            f"Too many {'failed ' if failed else ''}{what}. Try again in about {minutes} minute{'s' if minutes != 1 else ''}.",
            headers={"Retry-After": str(wait)},
        )


# ---- Your own account -------------------------------------------------------------------------------
@router.post("/auth/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    key = client_key(request)
    _throttle(key, "sign-in attempts")
    user = sign_in(db, body.email, body.password)
    if user is None:
        login_throttle.failed(key)
        raise HTTPException(401, "Wrong email or password")
    login_throttle.succeeded(key)
    version = 0 if user.built_in else db.get(User, user.id).token_version
    return TokenOut(token=create_token(user.email, user.id, version), email=user.email)


@router.get("/auth/options")
def options():
    """What the sign-in page can offer."""
    return {"email": mail.configured()}


def _email_link(user: User) -> None:
    """Invite someone who never signed in; anyone else gets a link for a new password."""
    invite = user.last_login_at is None
    token = create_link_token(user, hours=7 * 24 if invite else 1)
    # After the "#": browsers don't send that part to servers, so the token stays out of logs.
    mail.send_link(user.email, user.name, f"{mail.app_url()}/set-password#{token}", invite)


def _forgot(email: str) -> None:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == normal_email(email), User.active))
        if user is None or is_built_in(email):
            return
        try:
            _email_link(user)
        except mail.MailError as e:
            log.warning("A password email was not sent: %s", e)


@router.post("/auth/forgot", status_code=202)
def forgot_password(body: ForgotIn, request: Request, background: BackgroundTasks):
    """Email a link for a new password. The answer is the same whether or not there is such an account, and the
    work happens after it, so neither the words nor the time tell who has one."""
    if not mail.configured():
        raise HTTPException(409, "Emails aren't set up. Ask an admin to set a new password for you.")
    keys = f"forgot:{client_key(request)}", f"forgot:{normal_email(body.email)}"
    for key in keys:
        _throttle(key, "requests", failed=False)
    for key in keys:
        login_throttle.failed(key)  # every request counts: nobody's mailbox gets flooded
    background.add_task(_forgot, body.email)
    return {"ok": True}


@router.post("/auth/set-password", response_model=TokenOut)
def set_password(body: SetPasswordIn, db: Session = Depends(get_db)):
    """Choose a password with the link from an email, and sign in."""
    row = user_for_link(db, body.token)
    if row is None:
        raise HTTPException(400, "This link has expired or was already used. Ask for a new one.")
    _set_password(row, body.new_password)
    row.last_login_at = utcnow()
    db.commit()
    return TokenOut(token=create_token(row.email, row.id, row.token_version), email=row.email)


@router.get("/auth/me", response_model=MeOut)
def me(user: CurrentUser = Depends(current_user)):
    return MeOut(id=user.id, email=user.email, name=user.name, role=user.role, built_in=user.built_in)


@router.post("/auth/password", response_model=TokenOut)
def change_password(body: PasswordChange, user: CurrentUser = Depends(current_user), db: Session = Depends(get_db)):
    """Change your own password. Other devices are signed out; this one gets a new token."""
    if user.built_in:
        raise HTTPException(409, "This account's password is set on the server (ADMIN_PASSWORD), not here.")
    key = f"password:{user.id}"
    _throttle(key, "tries")
    row = db.get(User, user.id)
    if not verify_password(body.current_password, row.password_hash):
        login_throttle.failed(key)
        raise HTTPException(400, "Your current password is not right")
    login_throttle.succeeded(key)
    _set_password(row, body.new_password)
    db.commit()
    return TokenOut(token=create_token(row.email, row.id, row.token_version), email=row.email)


# ---- Managing users ---------------------------------------------------------------------------------
def _set_password(row: User, password: str) -> None:
    row.password_hash = hash_password(password)
    row.token_version += 1


def _find(db: Session, user_id: int, manager: CurrentUser) -> User:
    """A user this admin may see. A master admin is "not found" for an admin, the same as nobody at all."""
    row = db.get(User, user_id)
    if row is None or row.role not in MANAGES[manager.role]:
        raise HTTPException(404, "User not found")
    return row


def _check_role(role: str, manager: CurrentUser) -> None:
    if role not in MANAGES[manager.role]:
        raise HTTPException(422, "Choose Admin or User")


def _check_email(db: Session, email: str, manager: CurrentUser, own_id: int | None = None) -> None:
    other = db.scalar(select(User).where(User.email == email))
    if other is not None and other.id == own_id:
        return
    if manager.role == MASTER and (other is not None or is_built_in(email)):
        raise HTTPException(409, "There is already an account with this email")
    if is_built_in(email) or (other is not None and other.role not in MANAGES[manager.role]):
        raise HTTPException(409, "This email can't be used. Try another one.")  # doesn't say whose it is
    if other is not None:
        raise HTTPException(409, "There is already an account with this email")


def _save(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as e:  # the same email added twice at the same moment
        db.rollback()
        raise HTTPException(409, "There is already an account with this email") from e


@router.get("/users", response_model=list[UserOut])
def list_users(manager: CurrentUser = Depends(require_manager), db: Session = Depends(get_db)):
    order = {role: i for i, role in enumerate(MANAGES[MASTER])}
    rows = db.scalars(select(User).where(User.role.in_(MANAGES[manager.role]))).all()
    out = [UserOut.model_validate(u) for u in sorted(rows, key=lambda u: (order[u.role], u.name.lower()))]
    if manager.role == MASTER:
        b = built_in_user()
        out.insert(0, UserOut(id=0, email=b.email, name=b.name, role=MASTER, active=True, built_in=True))
    return out


@router.post("/users", response_model=UserOut, status_code=201)
def add_user(body: UserIn, manager: CurrentUser = Depends(require_manager), db: Session = Depends(get_db)):
    _check_role(body.role, manager)
    _check_email(db, body.email, manager)
    if body.password is None and not mail.configured():
        raise HTTPException(409, "Emails aren't set up on the server, so set a password for them here.")
    # Invited: a password nobody knows until they choose their own.
    password = body.password or secrets.token_urlsafe(32)
    row = User(email=body.email, name=body.name, role=body.role, password_hash=hash_password(password))
    db.add(row)
    _save(db)
    out = UserOut.model_validate(row)
    if body.password is None:
        try:
            _email_link(row)
        except mail.MailError as e:
            out.email_error = str(e)  # the account is there: the admin can send the email again
    return out


@router.post("/users/{user_id}/email-link", status_code=204)
def email_link(user_id: int, manager: CurrentUser = Depends(require_manager), db: Session = Depends(get_db)):
    """Send the invite again, or a link for a new password."""
    row = _find(db, user_id, manager)
    if not row.active:
        raise HTTPException(409, "This account is switched off. Switch it on first.")
    try:
        _email_link(row)
    except mail.MailError as e:
        raise HTTPException(502 if mail.configured() else 409, str(e)) from e


@router.patch("/users/{user_id}", response_model=UserOut)
def change_user(
    user_id: int, body: UserPatch, manager: CurrentUser = Depends(require_manager), db: Session = Depends(get_db)
):
    row = _find(db, user_id, manager)
    if row.id == manager.id:
        if (body.role is not None and body.role != row.role) or body.active is False:
            raise HTTPException(409, "You can't change your own role or switch yourself off. Ask another admin.")
        if body.password is not None:
            raise HTTPException(409, "Change your own password under My account.")
    if body.role is not None:
        _check_role(body.role, manager)
        row.role = body.role
    if body.email is not None:
        _check_email(db, body.email, manager, own_id=row.id)
        row.email = body.email
    if body.name is not None:
        row.name = body.name
    if body.active is not None:
        if row.active and not body.active:
            row.token_version += 1  # switching back on later doesn't revive old sessions
        row.active = body.active
    if body.password is not None:
        _set_password(row, body.password)
    _save(db)
    return row


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, manager: CurrentUser = Depends(require_manager), db: Session = Depends(get_db)):
    row = _find(db, user_id, manager)
    if row.id == manager.id:
        raise HTTPException(409, "You can't delete your own account. Ask another admin.")
    db.delete(row)
    db.commit()
