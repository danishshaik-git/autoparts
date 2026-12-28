"""Interactive CLI script to create a Galaxy AutoParts user account.

Usage (from backend/):
    .venv/bin/python scripts/create_user.py

Passwords are read securely via getpass (never passed via CLI arguments or logged).
"""

import getpass
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, select

from app.auth import hash_password
from app.database import SessionLocal
from app.models import User

VALID_ROLES = ("owner", "staff")
MIN_PASSWORD_LENGTH = 8


def main() -> None:
    username = input("Username: ").strip()
    if not username:
        print("Error: username must not be empty.", file=sys.stderr)
        sys.exit(1)

    role = input("Role (owner/staff): ").strip().lower()
    if role not in VALID_ROLES:
        print(f"Error: role must be one of: {', '.join(VALID_ROLES)}.", file=sys.stderr)
        sys.exit(1)

    password = getpass.getpass("Password (min 8 chars): ")
    if len(password) < MIN_PASSWORD_LENGTH:
        print(
            f"Error: password must be at least {MIN_PASSWORD_LENGTH} characters.",
            file=sys.stderr,
        )
        sys.exit(1)

    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        print("Error: passwords do not match.", file=sys.stderr)
        sys.exit(1)

    db = SessionLocal()
    try:
        existing = db.execute(
            select(User.id).where(func.lower(func.btrim(User.username)) == username.lower())
        ).scalar_one_or_none()
        if existing is not None:
            print(f"Error: username '{username}' already exists.", file=sys.stderr)
            sys.exit(1)

        user = User(
            username=username,
            password_hash=hash_password(password),
            role=role,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        print(f"Created user '{user.username}' with role '{user.role}' (id={user.id}).")
    except Exception as exc:
        db.rollback()
        print(f"Error creating user: {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
