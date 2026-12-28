from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import (
    clear_session_cookie,
    create_access_token,
    get_current_user,
    set_session_cookie,
    verify_password,
)
from app.database import get_db
from app.models import User
from app.schemas import LoginRequest, UserRead

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=UserRead)
def login(
    data: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    """Authenticate a user and set an HttpOnly signed JWT session cookie."""
    generic_error = HTTPException(status_code=401, detail="Invalid username or password")

    user = db.execute(
        select(User).where(func.lower(func.btrim(User.username)) == data.username.lower())
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        raise generic_error

    if not verify_password(data.password, user.password_hash):
        raise generic_error

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)

    token = create_access_token(user)
    set_session_cookie(response, token)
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
