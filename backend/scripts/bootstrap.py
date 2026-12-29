#!/usr/bin/env python3
"""Safe, idempotent startup bootstrap for hosts without Shell/SSH (e.g. Render Free).

Controlled exclusively by environment variables:
  BOOTSTRAP_OWNER_USERNAME   - initial owner username (requires password too)
  BOOTSTRAP_OWNER_PASSWORD   - initial owner password (only used if users table is empty)
  BOOTSTRAP_CATALOG_ONLY     - set 'true' to run idempotent catalog-only seed
  BOOTSTRAP_LARGE_CATALOG    - set exact 'true' (case-insensitive) to run idempotent large catalog import

Never prints or logs passwords, hashes, secrets, or database URLs.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.models import User
from import_catalog import DEFAULT_CATALOG_PATH, import_catalog
from seed_catalog import DEFAULT_CSV_PATH, apply_import, audit_csv

logger = logging.getLogger("galaxy_autoparts.bootstrap")
MIN_PASSWORD_LENGTH = 8


def _is_truthy(raw: str | None) -> bool:
    return (raw or "").strip().lower() in ("true", "1", "yes")


def _is_exact_true(raw: str | None) -> bool:
    return (raw or "").strip().lower() == "true"


def bootstrap_owner(
    db: Session,
    username: str | None,
    password: str | None,
) -> bool:
    """Create initial owner only when the users table is empty."""
    u = (username or "").strip()
    p = password or ""

    if not u and not p:
        return False

    if not u or not p:
        raise RuntimeError(
            "Both BOOTSTRAP_OWNER_USERNAME and BOOTSTRAP_OWNER_PASSWORD must be set together."
        )

    if len(p) < MIN_PASSWORD_LENGTH:
        raise RuntimeError(
            f"BOOTSTRAP_OWNER_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters."
        )

    user_count = db.execute(select(func.count(User.id))).scalar_one()
    if user_count > 0:
        logger.info("bootstrap_owner skipped: users already exist")
        return False

    owner = User(
        username=u,
        password_hash=hash_password(p),
        role="owner",
        is_active=True,
    )
    db.add(owner)
    db.commit()
    logger.info("bootstrap_owner created initial owner account")
    return True


def bootstrap_catalog(
    db: Session,
    enabled: bool,
    csv_path: Path = DEFAULT_CSV_PATH,
) -> tuple[int, int, int] | None:
    """Run idempotent catalog-only seed when enabled."""
    if not enabled:
        return None
    if not csv_path.is_file():
        raise RuntimeError(f"Catalog CSV not found for bootstrap: {csv_path}")

    report = audit_csv(csv_path)
    created_cats, created_parts, skipped = apply_import(
        report, catalog_only=True, db=db
    )
    logger.info(
        "bootstrap_catalog complete: categories_created=%d parts_created=%d existing_untouched=%d",
        created_cats,
        created_parts,
        skipped,
    )
    return created_cats, created_parts, skipped


def bootstrap_large_catalog(
    db: Session,
    enabled: bool,
    catalog_path: Path = DEFAULT_CATALOG_PATH,
) -> dict[str, object] | None:
    """Run idempotent large catalog import when BOOTSTRAP_LARGE_CATALOG is exact 'true'."""
    if not enabled:
        return None
    if not catalog_path.is_file():
        raise RuntimeError(f"Large catalog file not found for bootstrap: {catalog_path}")

    try:
        result = import_catalog(db, catalog_path, apply=True)
    except Exception as exc:
        db.rollback()
        logger.error("bootstrap_large_catalog failed: %s", type(exc).__name__)
        raise RuntimeError(
            f"Large catalog bootstrap failed ({type(exc).__name__})."
        ) from None

    stats = result["stats"]  # type: ignore[assignment]
    logger.info(
        "bootstrap_large_catalog complete: rows=%d added=%d matched_replaced=%d "
        "matched_unchanged=%d unmatched_kept=%d ambiguous=%d "
        "remaining_uncategorized=%d final_total=%d",
        int(stats["total_rows"]),
        int(result["new_catalog_parts"]),
        int(result["matched_replaced"]),
        int(result["matched_unchanged"]),
        int(result["unmatched_old_kept"]),
        int(result["ambiguous_matches"]),
        int(stats["remaining_uncategorized"]),
        int(result["expected_final_total"]),
    )
    return result


def run_bootstrap(
    db: Session | None = None,
    csv_path: Path = DEFAULT_CSV_PATH,
    large_catalog_path: Path = DEFAULT_CATALOG_PATH,
) -> dict[str, object]:
    from app.database import SessionLocal

    username = os.getenv("BOOTSTRAP_OWNER_USERNAME")
    password = os.getenv("BOOTSTRAP_OWNER_PASSWORD")
    catalog_enabled = _is_truthy(os.getenv("BOOTSTRAP_CATALOG_ONLY"))
    large_catalog_enabled = _is_exact_true(os.getenv("BOOTSTRAP_LARGE_CATALOG"))

    owns_session = db is None
    if owns_session:
        # Fast no-op without touching DB when no bootstrap env var is set
        if (
            not (username or "").strip()
            and not (password or "")
            and not catalog_enabled
            and not large_catalog_enabled
        ):
            return {
                "owner_created": False,
                "catalog_result": None,
                "large_catalog_result": None,
            }
        db = SessionLocal()

    try:
        owner_created = bootstrap_owner(db, username, password)
        catalog_result = bootstrap_catalog(db, catalog_enabled, csv_path=csv_path)
        large_catalog_result = bootstrap_large_catalog(
            db, large_catalog_enabled, catalog_path=large_catalog_path
        )
        return {
            "owner_created": owner_created,
            "catalog_result": catalog_result,
            "large_catalog_result": large_catalog_result,
        }
    finally:
        if owns_session:
            db.close()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        run_bootstrap()
    except RuntimeError as exc:
        logger.error("bootstrap failed: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
