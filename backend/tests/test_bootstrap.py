"""Tests for safe idempotent startup bootstrap (Task L6c)."""

import logging
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

BACKEND_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = BACKEND_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from app.models import Part, User  # noqa: E402
from bootstrap import run_bootstrap  # noqa: E402

TINY_CSV = """part_name,part_number,brand,type,compatible_vehicle,category,quantity,minimum_stock,rack_location,purchase_price,selling_price,unit,notes
Spark Plug,BOOT-SPK-01,NGK,Bike,Hero Splendor,Ignition,10,3,A1,90.00,140.00,piece,
"""


def test_bootstrap_noop_without_env_vars(db_session, monkeypatch, tmp_path):
    monkeypatch.delenv("BOOTSTRAP_OWNER_USERNAME", raising=False)
    monkeypatch.delenv("BOOTSTRAP_OWNER_PASSWORD", raising=False)
    monkeypatch.delenv("BOOTSTRAP_CATALOG_ONLY", raising=False)

    csv_file = tmp_path / "catalog.csv"
    csv_file.write_text(TINY_CSV, encoding="utf-8")

    result = run_bootstrap(db=db_session, csv_path=csv_file)
    assert result == {"owner_created": False, "catalog_result": None}
    assert db_session.execute(select(func.count(User.id))).scalar_one() == 0
    assert db_session.execute(select(func.count(Part.id))).scalar_one() == 0


@pytest.mark.parametrize(
    "username,password",
    [
        ("only_user", ""),
        ("", "OnlyPassword!123"),
        ("valid_owner", "short"),
    ],
)
def test_bootstrap_rejects_partial_or_short_credentials_without_leaking(
    db_session, monkeypatch, username, password
):
    monkeypatch.setenv("BOOTSTRAP_OWNER_USERNAME", username)
    monkeypatch.setenv("BOOTSTRAP_OWNER_PASSWORD", password)
    monkeypatch.setenv("BOOTSTRAP_CATALOG_ONLY", "false")

    with pytest.raises(RuntimeError) as exc_info:
        run_bootstrap(db=db_session)

    if password:
        assert password not in str(exc_info.value)
    assert db_session.execute(select(func.count(User.id))).scalar_one() == 0


def test_bootstrap_owner_created_once_and_never_resets_password(
    db_session, client, monkeypatch, caplog
):
    first_pw = "InitialOwnerPass!123"
    second_pw = "DifferentOwnerPass!456"

    monkeypatch.setenv("BOOTSTRAP_OWNER_USERNAME", "boot_owner")
    monkeypatch.setenv("BOOTSTRAP_OWNER_PASSWORD", first_pw)
    monkeypatch.setenv("BOOTSTRAP_CATALOG_ONLY", "false")

    with caplog.at_level(logging.INFO, logger="galaxy_autoparts.bootstrap"):
        r1 = run_bootstrap(db=db_session)
    assert r1["owner_created"] is True

    # Second run with different password must skip & never overwrite password
    monkeypatch.setenv("BOOTSTRAP_OWNER_PASSWORD", second_pw)
    with caplog.at_level(logging.INFO, logger="galaxy_autoparts.bootstrap"):
        r2 = run_bootstrap(db=db_session)
    assert r2["owner_created"] is False

    assert db_session.execute(select(func.count(User.id))).scalar_one() == 1
    assert (
        client.post(
            "/api/auth/login", json={"username": "boot_owner", "password": first_pw}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/auth/login", json={"username": "boot_owner", "password": second_pw}
        ).status_code
        == 401
    )

    log_text = " ".join(rec.getMessage() for rec in caplog.records)
    assert first_pw not in log_text
    assert second_pw not in log_text
    assert "argon2" not in log_text.lower()


def test_bootstrap_catalog_creates_zeroed_parts_and_preserves_edits_on_rerun(
    db_session, monkeypatch, tmp_path
):
    monkeypatch.delenv("BOOTSTRAP_OWNER_USERNAME", raising=False)
    monkeypatch.delenv("BOOTSTRAP_OWNER_PASSWORD", raising=False)
    monkeypatch.setenv("BOOTSTRAP_CATALOG_ONLY", "true")

    csv_file = tmp_path / "catalog.csv"
    csv_file.write_text(TINY_CSV, encoding="utf-8")

    r1 = run_bootstrap(db=db_session, csv_path=csv_file)
    assert r1["catalog_result"] == (1, 1, 0)

    part = db_session.execute(select(Part)).scalar_one()
    assert part.quantity == 0
    assert part.minimum_stock == 0
    assert part.purchase_price == Decimal("0.00")
    assert part.selling_price == Decimal("0.00")
    assert part.supplier_id is None
    assert part.rack_location is None

    # Owner stocks/prices the part
    part.quantity = 6
    part.minimum_stock = 2
    part.purchase_price = Decimal("95.00")
    part.selling_price = Decimal("150.00")
    part.rack_location = "B1"
    db_session.commit()

    # Rerun must not overwrite
    r2 = run_bootstrap(db=db_session, csv_path=csv_file)
    assert r2["catalog_result"] == (0, 0, 1)

    db_session.refresh(part)
    assert part.quantity == 6
    assert part.minimum_stock == 2
    assert part.purchase_price == Decimal("95.00")
    assert part.selling_price == Decimal("150.00")
    assert part.rack_location == "B1"


def test_dockerfile_includes_catalog_seed_csv_for_bootstrap():
    repo_root = BACKEND_DIR.parent
    dockerfile_text = (repo_root / "Dockerfile").read_text(encoding="utf-8")
    dockerignore_lines = [
        line.strip()
        for line in (repo_root / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]

    assert "COPY backend/data ./backend/data" in dockerfile_text
    assert "backend/data" not in dockerignore_lines
    assert (repo_root / "backend" / "data" / "catalog_seed.csv").is_file()
