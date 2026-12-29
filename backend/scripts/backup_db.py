#!/usr/bin/env python3
"""Create a timestamped PostgreSQL custom-format backup for Galaxy AutoParts.

Usage (from project root or backend/):
  backend/.venv/bin/python backend/scripts/backup_db.py
  backend/.venv/bin/python backend/scripts/backup_db.py --verify
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
DEFAULT_BACKUP_DIR = PROJECT_ROOT / "backups"
ENV_FILE = BACKEND_DIR / ".env"


def _read_database_url_from_env_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        from dotenv import dotenv_values

        values = dotenv_values(path)
        raw = values.get("DATABASE_URL")
        return str(raw).strip() if raw else None
    except Exception:
        # Fallback minimal parser for DATABASE_URL only; never print file contents.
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


def load_pg_connection() -> tuple[str, dict[str, str]]:
    """Return (dbname, env_with_pg_vars) without exposing credentials."""
    raw_url = os.environ.get("DATABASE_URL") or _read_database_url_from_env_file(ENV_FILE)
    if not raw_url:
        raise RuntimeError(
            "DATABASE_URL is not configured. Set it in the environment or backend/.env."
        )

    parsed = urlparse(raw_url)
    scheme = parsed.scheme.split("+", 1)[0].lower()
    if scheme not in ("postgresql", "postgres"):
        raise RuntimeError(f"Unsupported database scheme '{scheme}'. Expected PostgreSQL.")

    dbname = unquote(parsed.path.lstrip("/"))
    if not dbname:
        raise RuntimeError("DATABASE_URL does not include a database name.")

    env = os.environ.copy()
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

    return dbname, env


def format_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{num_bytes} B"


def verify_dump(dump_path: Path) -> int:
    pg_restore = shutil.which("pg_restore")
    if not pg_restore:
        raise RuntimeError("pg_restore was not found in PATH. Install PostgreSQL client tools.")
    proc = subprocess.run(
        [pg_restore, "--list", str(dump_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError("pg_restore --list failed; backup archive may be invalid.")
    entries = [
        line
        for line in proc.stdout.splitlines()
        if line.strip() and not line.lstrip().startswith(";")
    ]
    return len(entries)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create a timestamped PostgreSQL custom-format backup."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_BACKUP_DIR,
        help="Directory to write backup file (default: <project_root>/backups).",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Run 'pg_restore --list' immediately after backup to verify the archive.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    pg_dump = shutil.which("pg_dump")
    if not pg_dump:
        print("Error: pg_dump was not found in PATH.", file=sys.stderr)
        return 1

    try:
        dbname, pg_env = load_pg_connection()
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    output_dir: Path = args.output_dir.expanduser().resolve()
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"Error: could not create backup directory: {exc}", file=sys.stderr)
        return 1

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    final_path = output_dir / f"galaxy-autoparts-{timestamp}.dump"
    tmp_path = final_path.with_name(f".{final_path.name}.part")

    cmd = [
        pg_dump,
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        f"--file={tmp_path}",
        dbname,
    ]

    try:
        proc = subprocess.run(
            cmd,
            env=pg_env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            print("Error: pg_dump failed (exit code %d)." % proc.returncode, file=sys.stderr)
            return 1

        if not tmp_path.is_file() or tmp_path.stat().st_size == 0:
            tmp_path.unlink(missing_ok=True)
            print("Error: pg_dump produced an empty backup file.", file=sys.stderr)
            return 1

        os.replace(tmp_path, final_path)
    except Exception as exc:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        print(f"Error: backup failed ({type(exc).__name__}).", file=sys.stderr)
        return 1

    size_bytes = final_path.stat().st_size
    print(f"Backup complete: {final_path}")
    print(f"Database: {dbname}")
    print(f"Size: {format_size(size_bytes)} ({size_bytes} bytes)")

    if args.verify:
        try:
            entry_count = verify_dump(final_path)
        except RuntimeError as exc:
            print(f"Error: backup verification failed: {exc}", file=sys.stderr)
            return 1
        print(f"Verified: archive readable ({entry_count} entries)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
