#!/usr/bin/env python3
"""Safe CLI for managing Galaxy AutoParts user accounts.

Usage (from project root or backend/):
  backend/.venv/bin/python backend/scripts/manage_user.py list
  backend/.venv/bin/python backend/scripts/manage_user.py reset-password <username> [--visible]
  backend/.venv/bin/python backend/scripts/manage_user.py deactivate <username> [--yes]
  backend/.venv/bin/python backend/scripts/manage_user.py activate <username> [--yes]

Passwords are never accepted as command-line arguments or printed.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.database import SessionLocal
from app.models import User

# Reuse password rule from create_user.py
MIN_PASSWORD_LENGTH = 8


def _find_user(db: Session, username: str) -> User | None:
    return db.execute(
        select(User).where(func.lower(func.btrim(User.username)) == username.strip().lower())
    ).scalar_one_or_none()


def list_users(db: Session) -> list[dict[str, object]]:
    users = db.execute(select(User).order_by(User.id)).scalars().all()
    return [
        {
            "username": u.username,
            "role": u.role,
            "is_active": bool(u.is_active),
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]


def reset_user_password(db: Session, username: str, new_password: str) -> User:
    if not new_password or len(new_password) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
        )
    user = _find_user(db, username)
    if user is None:
        raise LookupError(f"User '{username}' not found.")
    user.password_hash = hash_password(new_password)
    # Intentionally leaves user.is_active unchanged.
    db.commit()
    db.refresh(user)
    return user


def set_user_active(db: Session, username: str, active: bool) -> User:
    user = _find_user(db, username)
    if user is None:
        raise LookupError(f"User '{username}' not found.")

    if not active and user.role == "owner" and user.is_active:
        active_owners = db.execute(
            select(func.count(User.id)).where(User.role == "owner", User.is_active.is_(True))
        ).scalar_one()
        if active_owners <= 1:
            raise ValueError(
                "Refused: cannot deactivate the last active owner account."
            )

    user.is_active = active
    db.commit()
    db.refresh(user)
    return user


def _prompt_password(visible: bool) -> str:
    if visible:
        print(
            "Warning: password typing is visible. Do not screenshot or paste this terminal.",
            file=sys.stderr,
        )
        p1 = input(f"New password (min {MIN_PASSWORD_LENGTH} chars): ")
        p2 = input("Confirm new password: ")
    else:
        p1 = getpass.getpass(f"New password (min {MIN_PASSWORD_LENGTH} chars): ")
        p2 = getpass.getpass("Confirm new password: ")

    if len(p1) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if p1 != p2:
        raise ValueError("Passwords do not match.")
    return p1


def _confirm_action(action: str, user: User) -> bool:
    reply = input(
        f"Confirm {action} user '{user.username}' (role={user.role})? [y/N]: "
    ).strip().lower()
    return reply in ("y", "yes")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Manage Galaxy AutoParts user accounts.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="List users (never prints passwords or hashes).")

    p_reset = sub.add_parser(
        "reset-password",
        help="Interactively reset a user's password (leaves active status unchanged).",
    )
    p_reset.add_argument("username", help="Target username.")
    p_reset.add_argument(
        "--visible",
        action="store_true",
        help="Allow visible typing while entering the new password.",
    )

    p_deact = sub.add_parser("deactivate", help="Deactivate a user account.")
    p_deact.add_argument("username", help="Target username.")
    p_deact.add_argument("--yes", action="store_true", help="Skip interactive confirmation.")

    p_act = sub.add_parser("activate", help="Activate a user account.")
    p_act.add_argument("username", help="Target username.")
    p_act.add_argument("--yes", action="store_true", help="Skip interactive confirmation.")

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    db = SessionLocal()
    try:
        if args.command == "list":
            rows = list_users(db)
            if not rows:
                print("No users found.")
                return 0
            for row in rows:
                status = "active" if row["is_active"] else "inactive"
                created = row["created_at"] or "—"
                print(f"{row['username']}\trole={row['role']}\t{status}\tcreated={created}")
            return 0

        if args.command == "reset-password":
            user = _find_user(db, args.username)
            if user is None:
                print(f"Error: user '{args.username}' not found.", file=sys.stderr)
                return 1
            try:
                new_password = _prompt_password(visible=args.visible)
                updated = reset_user_password(db, user.username, new_password)
            except (ValueError, LookupError) as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1
            status = "active" if updated.is_active else "inactive"
            print(f"Password reset for '{updated.username}' (status remains {status}).")
            return 0

        if args.command in ("deactivate", "activate"):
            target_active = args.command == "activate"
            user = _find_user(db, args.username)
            if user is None:
                print(f"Error: user '{args.username}' not found.", file=sys.stderr)
                return 1
            if not args.yes and not _confirm_action(args.command, user):
                print("Cancelled. No changes made.")
                return 0
            try:
                updated = set_user_active(db, user.username, target_active)
            except (ValueError, LookupError) as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1
            state = "active" if updated.is_active else "inactive"
            print(f"Updated '{updated.username}' (role={updated.role}) -> {state}.")
            return 0

        return 1
    except Exception as exc:
        db.rollback()
        print(f"Error: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
