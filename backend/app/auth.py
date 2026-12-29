"""Authentication and authorization utilities for Galaxy AutoParts."""

import os
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User

COOKIE_NAME = "gap_session"
JWT_ALGORITHM = "HS256"
MIN_SECRET_LENGTH = 32
_PLACEHOLDER_MARKERS = ("replace-with", "changeme", "change-me", "example-secret")

_password_hasher = PasswordHasher()


def get_auth_secret_key() -> str:
    secret = os.getenv("AUTH_SECRET_KEY", "").strip()
    if not secret or len(secret) < MIN_SECRET_LENGTH:
        raise RuntimeError(
            f"AUTH_SECRET_KEY environment variable is missing or shorter than "
            f"{MIN_SECRET_LENGTH} characters. Set it in backend/.env or the environment."
        )
    lowered = secret.lower()
    if any(marker in lowered for marker in _PLACEHOLDER_MARKERS):
        raise RuntimeError(
            "AUTH_SECRET_KEY is still set to a placeholder value. "
            "Replace it with a strong random secret."
        )
    return secret


def get_token_expire_minutes() -> int:
    raw = os.getenv("AUTH_TOKEN_EXPIRE_MINUTES", "480")
    try:
        value = int(raw)
        return value if value > 0 else 480
    except ValueError:
        return 480


def validate_cookie_settings() -> None:
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    explicit = os.getenv("AUTH_COOKIE_SECURE", "").strip().lower()
    if app_env == "production" and explicit in ("false", "0", "no"):
        raise RuntimeError(
            "AUTH_COOKIE_SECURE must not be false when APP_ENV=production."
        )


def validate_auth_config() -> None:
    get_auth_secret_key()
    validate_cookie_settings()


def is_cookie_secure() -> bool:
    validate_cookie_settings()
    explicit = os.getenv("AUTH_COOKIE_SECURE", "").strip().lower()
    if explicit in ("true", "1", "yes"):
        return True
    if explicit in ("false", "0", "no"):
        return False
    return os.getenv("APP_ENV", "development").strip().lower() == "production"


def hash_password(plain_password: str) -> str:
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=get_token_expire_minutes())
    payload = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
    }
    return jwt.encode(payload, get_auth_secret_key(), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, get_auth_secret_key(), algorithms=[JWT_ALGORITHM])


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=is_cookie_secure(),
        max_age=get_token_expire_minutes() * 60,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_cookie_secure(),
    )


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    token: Optional[str] = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required")

    try:
        payload = decode_access_token(token)
        user_id_raw = payload.get("sub")
        user_id = int(user_id_raw)
    except RuntimeError:
        raise
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired session")

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid or inactive session")
    return user


def require_owner(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != "owner":
        raise HTTPException(status_code=403, detail="Owner permission required")
    return current_user
