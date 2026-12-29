#!/usr/bin/env python3
"""Verify or guardedly restore a Galaxy AutoParts PostgreSQL custom-format backup.

Verify only (no database is modified):
  backend/.venv/bin/python backend/scripts/restore_db.py --verify backups/FILE.dump

Restore into a separate existing database:
  backend/.venv/bin/python backend/scripts/restore_db.py \
    --backup backups/FILE.dump \
    --target-db galaxy_autoparts_restore_test \
    --confirm-restore
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
ENV_FILE = BACKEND_DIR / ".env"
DEV_DB_NAME = "galaxy_autoparts_dev"


def _read_database_url_from_env_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        from dotenv import dotenv_values

        values = dotenv_values(path)
        raw = values.get("DATABASE_URL")
        return str(raw).strip() if raw else None
    except Exception:
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if stripped.startswith("DATABASE_URL="):
                    val = stripped.split("=", 1)[1].strip()
                    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                        val = val[1:-1]
                    return val or None
        except Exception:
            return None
    return None


def load_pg_env() -> dict[str, str]:
    """Return environment dict with PG* vars from DATABASE_URL (never printed)."""
    raw_url = os.environ.get("DATABASE_URL") or _read_database_url_from_env_file(ENV_FILE)
    env = os.environ.copy()
    if not raw_url:
        return env

    parsed = urlparse(raw_url)
    scheme = parsed.scheme.split("+", 1)[0].lower()
    if scheme not in ("postgresql", "postgres"):
        return env

    qs = parse_qs(parsed.query)
    if "host" in qs and qs["host"]:
        env["PGHOST"] = qs["host"][0]
    elif parsed.hostname:
        env["PGHOST"] = parsed.hostname

    if parsed.port:
        env["PGPORT"] = str(parsed.port)
    elif "port" in qs and qs["port"]:
        env["PGPORT"] = qs["port"][0]

    if parsed.username:
        env["PGUSER"] = unquote(parsed.username)
    elif "user" in qs and qs["user"]:
        env["PGUSER"] = qs["user"][0]

    if parsed.password is not None:
        env["PGPASSWORD"] = unquote(parsed.password)

    if "sslmode" in qs and qs["sslmode"]:
        env["PGSSLMODE"] = qs["sslmode"][0]

    return env


def verify_archive(pg_restore: str, dump_path: Path) -> int:
    proc = subprocess.run(
        [pg_restore, "--list", str(dump_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError("pg_restore --list failed; archive may be invalid or corrupted.")
    entries = [
        line
        for line in proc.stdout.splitlines()
        if line.strip() and not line.lstrip().startswith(";")
    ]
    return len(entries)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verify or guardedly restore a PostgreSQL custom-format backup."
    )
    parser.add_argument(
        "--verify",
        type=Path,
        metavar="PATH",
        help="Verify/list archive entries with 'pg_restore --list' without modifying any database.",
    )
    parser.add_argument(
        "--backup",
        type=Path,
        metavar="PATH",
        help="Path to the .dump backup file to restore.",
    )
    parser.add_argument(
        "--target-db",
        type=str,
        metavar="NAME",
        help="Explicit existing target PostgreSQL database name to restore into.",
    )
    parser.add_argument(
        "--confirm-restore",
        action="store_true",
        help="Required confirmation flag to execute a restore.",
    )
    parser.add_argument(
        "--allow-dev-overwrite",
        action="store_true",
        help=f"Explicit override required if --target-db is '{DEV_DB_NAME}'.",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help=(
            "Pass '--clean --if-exists' to pg_restore so existing objects inside the "
            "target database are dropped before recreating them. Destructive to target contents."
        ),
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    pg_restore = shutil.which("pg_restore")
    if not pg_restore:
        print("Error: pg_restore was not found in PATH.", file=sys.stderr)
        return 1

    if args.verify is not None:
        dump_path = args.verify.expanduser().resolve()
        if not dump_path.is_file():
            print(f"Error: backup file not found: {dump_path}", file=sys.stderr)
            return 1
        try:
            count = verify_archive(pg_restore, dump_path)
        except RuntimeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(f"Verified: {dump_path}")
        print(f"Archive entries: {count}")
        return 0

    if args.backup is None or not args.target_db:
        print(
            "Refused: restore requires both --backup PATH and --target-db NAME "
            "(or use --verify PATH to inspect an archive safely).",
            file=sys.stderr,
        )
        return 2

    dump_path = args.backup.expanduser().resolve()
    target_db = args.target_db.strip()

    if not dump_path.is_file():
        print(f"Error: backup file not found: {dump_path}", file=sys.stderr)
        return 1

    if not target_db:
        print("Refused: --target-db must not be blank.", file=sys.stderr)
        return 2

    if not args.confirm_restore:
        print(
            "Refused: restore requires explicit --confirm-restore flag. "
            "No database was modified.",
            file=sys.stderr,
        )
        return 2

    if target_db.lower() == DEV_DB_NAME and not args.allow_dev_overwrite:
        print(
            f"Refused: target database '{DEV_DB_NAME}' is protected. "
            "Restore to a separate test database first, or pass --allow-dev-overwrite "
            "if you intentionally want to overwrite it. No database was modified.",
            file=sys.stderr,
        )
        return 2

    try:
        entry_count = verify_archive(pg_restore, dump_path)
    except RuntimeError as exc:
        print(f"Error: pre-restore check failed: {exc}", file=sys.stderr)
        return 1

    cmd = [
        pg_restore,
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--exit-on-error",
        "--single-transaction",
    ]
    if args.clean:
        cmd.extend(["--clean", "--if-exists"])
    cmd.extend([f"--dbname={target_db}", str(dump_path)])

    print(f"Restoring archive ({entry_count} entries)")
    print(f"Backup: {dump_path}")
    print(f"Target database: {target_db}")
    print(f"Clean existing objects: {'yes' if args.clean else 'no'}")

    pg_env = load_pg_env()
    proc = subprocess.run(
        cmd,
        env=pg_env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        print(
            f"Error: pg_restore failed (exit code {proc.returncode}). "
            "Transaction was rolled back.",
            file=sys.stderr,
        )
        return 1

    print(f"Restore complete into '{target_db}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
