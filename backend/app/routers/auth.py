import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import (
    clear_session_cookie,
    create_access_token,
    get_client_ip,
    get_current_user,
    login_rate_limiter,
    set_session_cookie,
    verify_password,
)
from app.database import get_db
from app.models import User
from app.schemas import LoginRequest, UserRead

logger = logging.getLogger("galaxy_autoparts.auth")
router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=UserRead)
def login(
    data: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Authenticate a user and set an HttpOnly signed JWT session cookie."""
    generic_error = HTTPException(status_code=401, detail="Invalid username or password")
    username_norm = data.username.lower()
    client_ip = get_client_ip(request)

    retry_after = login_rate_limiter.check_blocked(username_norm, client_ip)
    if retry_after is not None:
        logger.warning(
            "login_rate_limited username=%s ip=%s status=429 retry_after=%s",
            username_norm,
            client_ip,
            retry_after,
        )
        raise HTTPException(
            status_code=429,
            detail="Too many failed login attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    user = db.execute(
        select(User).where(func.lower(func.btrim(User.username)) == username_norm)
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        login_rate_limiter.record_failure(username_norm, client_ip)
        logger.warning(
            "login_failed username=%s ip=%s status=401",
            username_norm,
            client_ip,
        )
        raise generic_error

    if not verify_password(data.password, user.password_hash):
        login_rate_limiter.record_failure(username_norm, client_ip)
        logger.warning(
            "login_failed username=%s ip=%s status=401",
            username_norm,
            client_ip,
        )
        raise generic_error

    login_rate_limiter.record_success(username_norm, client_ip)
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)

    token = create_access_token(user)
    set_session_cookie(response, token)
    logger.info(
        "login_succeeded username=%s ip=%s status=200",
        username_norm,
        client_ip,
    )
    return UserRead(username=user.username, role=user.role)


@router.post("/logout")
def logout(response: Response):
    """Clear the session cookie."""
    clear_session_cookie(response)
    return {"status": "ok"}


@router.get("/me", response_model=UserRead)
def get_me(current_user: User = Depends(get_current_user)):
    """Return the authenticated user's username and role."""
    return UserRead(username=current_user.username, role=current_user.role)
