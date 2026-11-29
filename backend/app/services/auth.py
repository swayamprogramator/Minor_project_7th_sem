"""Password hashing, opaque session tokens, and double-submit CSRF helpers."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, Header, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models import User, UserSession

PASSWORD_HASHER = PasswordHasher()
DUMMY_PASSWORD_HASH = PASSWORD_HASHER.hash("dummy-hash-never-used-for-authentication")
SESSION_COOKIE = "resume_session"
CSRF_COOKIE = "resume_csrf"
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def hash_password(password: str) -> str:
    return PASSWORD_HASHER.hash(password)


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        return PASSWORD_HASHER.verify(stored_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def valid_email(value: str) -> str:
    normalized = value.strip().casefold()
    if len(normalized) > 320 or not EMAIL_RE.fullmatch(normalized):
        raise ValueError("Enter a valid email address.")
    return normalized


def validate_csrf(request: Request, x_csrf_token: str | None = Header(default=None)) -> None:
    cookie = request.cookies.get(CSRF_COOKIE)
    origin = request.headers.get("origin")
    if origin:
        allowed = {settings.app_origin.rstrip("/")}
        if origin.rstrip("/") not in allowed:
            raise HTTPException(status_code=403, detail="Request origin is not allowed.")
    if not cookie or not x_csrf_token or not hmac.compare_digest(cookie, x_csrf_token):
        raise HTTPException(status_code=403, detail="CSRF token is missing or invalid. Refresh and try again.")


def issue_csrf(response: Response, existing_token: str | None = None) -> str:
    token = existing_token or secrets.token_urlsafe(32)
    response.set_cookie(
        CSRF_COOKIE,
        token,
        max_age=settings.auth_session_ttl_seconds,
        httponly=False,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )
    return token


def create_login_session(db: Session, response: Response, user: User) -> None:
    raw_token = secrets.token_urlsafe(48)
    digest = hashlib.sha256(raw_token.encode()).hexdigest()
    now = datetime.now(timezone.utc)
    db.execute(delete(UserSession).where(UserSession.expires_at < now))
    db.add(UserSession(
        token_hash=digest,
        user_id=user.id,
        expires_at=now + timedelta(seconds=settings.auth_session_ttl_seconds),
    ))
    response.set_cookie(
        SESSION_COOKIE,
        raw_token,
        max_age=settings.auth_session_ttl_seconds,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token:
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    digest = hashlib.sha256(raw_token.encode()).hexdigest()
    login = db.scalar(select(UserSession).where(UserSession.token_hash == digest))
    if not login:
        raise HTTPException(status_code=401, detail="Your session has expired. Sign in again.")
    expiry = login.expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    if expiry <= datetime.now(timezone.utc):
        db.delete(login)
        db.commit()
        raise HTTPException(status_code=401, detail="Your session has expired. Sign in again.")
    user = db.get(User, login.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Your session has expired. Sign in again.")
    return user


def revoke_login_session(db: Session, request: Request) -> None:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if raw_token:
        digest = hashlib.sha256(raw_token.encode()).hexdigest()
        login = db.get(UserSession, digest)
        if login:
            db.delete(login)


def clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", secure=settings.auth_cookie_secure, httponly=True, samesite="lax")
    response.delete_cookie(CSRF_COOKIE, path="/", secure=settings.auth_cookie_secure, httponly=False, samesite="lax")
