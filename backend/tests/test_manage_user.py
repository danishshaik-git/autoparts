"""Tests for backend/scripts/manage_user.py using the disposable test database."""

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = BACKEND_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from manage_user import list_users, reset_user_password, set_user_active  # noqa: E402
from tests.conftest import DUMMY_OWNER_PASSWORD, DUMMY_STAFF_PASSWORD  # noqa: E402


def test_list_users_excludes_password_and_hash(db_session, owner_user, staff_user):
    rows = list_users(db_session)
    assert len(rows) == 2
    for row in rows:
        assert set(row.keys()) == {"username", "role", "is_active", "created_at"}
        serialized = str(row).lower()
        assert "password" not in serialized
        assert "argon2" not in serialized


def test_reset_password_updates_login_and_preserves_inactive_status(
    db_session, client, staff_user
):
    # Deactivate first so we also prove reset does not reactivate.
    set_user_active(db_session, staff_user.username, False)
    new_pw = "BrandNewPass!67890"
    updated = reset_user_password(db_session, staff_user.username, new_pw)
    assert updated.is_active is False

    # Still blocked while inactive
    assert (
        client.post(
            "/api/auth/login",
            json={"username": staff_user.username, "password": new_pw},
        ).status_code
        == 401
    )

    # Activate -> old password fails, new password succeeds
    set_user_active(db_session, staff_user.username, True)
    assert (
        client.post(
            "/api/auth/login",
            json={"username": staff_user.username, "password": DUMMY_STAFF_PASSWORD},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login",
            json={"username": staff_user.username, "password": new_pw},
        ).status_code
        == 200
    )


def test_reset_password_rejects_short_password(db_session, staff_user):
    with pytest.raises(ValueError, match="at least"):
        reset_user_password(db_session, staff_user.username, "short")


def test_unknown_user_raises_lookup_error(db_session):
    with pytest.raises(LookupError):
        reset_user_password(db_session, "no_such_user", "ValidLongPass!123")
    with pytest.raises(LookupError):
        set_user_active(db_session, "no_such_user", False)


def test_cannot_deactivate_last_active_owner(db_session, owner_user):
    with pytest.raises(ValueError, match="last active owner"):
        set_user_active(db_session, owner_user.username, False)
    db_session.refresh(owner_user)
    assert owner_user.is_active is True


def test_deactivate_and_activate_staff_user(db_session, client, staff_user):
    set_user_active(db_session, staff_user.username, False)
    assert (
        client.post(
            "/api/auth/login",
            json={"username": staff_user.username, "password": DUMMY_STAFF_PASSWORD},
        ).status_code
        == 401
    )

    set_user_active(db_session, staff_user.username, True)
    assert (
        client.post(
            "/api/auth/login",
            json={"username": staff_user.username, "password": DUMMY_STAFF_PASSWORD},
        ).status_code
        == 200
    )
