"""Tests for safe idempotent startup bootstrap (Task L6c)."""

import gzip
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
import bootstrap as bootstrap_mod  # noqa: E402
from bootstrap import run_bootstrap  # noqa: E402

TINY_LARGE_CSV_HEADER = "Part Name,Part Number,Brand,Part Type,Category,Compatibility\n"

TINY_CSV = """part_name,part_number,brand,type,compatible_vehicle,category,quantity,minimum_stock,rack_location,purchase_price,selling_price,unit,notes
Spark Plug,BOOT-SPK-01,NGK,Bike,Hero Splendor,Ignition,10,3,A1,90.00,140.00,piece,
"""


def test_bootstrap_noop_without_env_vars(db_session, monkeypatch, tmp_path):
    monkeypatch.delenv("BOOTSTRAP_OWNER_USERNAME", raising=False)
    monkeypatch.delenv("BOOTSTRAP_OWNER_PASSWORD", raising=False)
    monkeypatch.delenv("BOOTSTRAP_CATALOG_ONLY", raising=False)
    monkeypatch.delenv("BOOTSTRAP_LARGE_CATALOG", raising=False)

    csv_file = tmp_path / "catalog.csv"
    csv_file.write_text(TINY_CSV, encoding="utf-8")

    result = run_bootstrap(db=db_session, csv_path=csv_file)
    assert result == {
        "owner_created": False,
        "catalog_result": None,
        "large_catalog_result": None,
    }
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
    assert (repo_root / "backend" / "data" / "indian_bike_parts_catalog.csv.gz").is_file()


def test_render_yaml_defaults_large_catalog_bootstrap_false():
    repo_root = BACKEND_DIR.parent
    render_text = (repo_root / "render.yaml").read_text(encoding="utf-8")
    assert "BOOTSTRAP_LARGE_CATALOG" in render_text
    assert 'key: BOOTSTRAP_LARGE_CATALOG\n        value: "false"' in render_text


@pytest.mark.parametrize("raw_val", [None, "", "false", "FALSE", "0", "1", "yes"])
def test_bootstrap_large_catalog_skips_unless_exact_true(
    db_session, monkeypatch, tmp_path, raw_val
):
    monkeypatch.delenv("BOOTSTRAP_OWNER_USERNAME", raising=False)
    monkeypatch.delenv("BOOTSTRAP_OWNER_PASSWORD", raising=False)
    monkeypatch.delenv("BOOTSTRAP_CATALOG_ONLY", raising=False)
    if raw_val is None:
        monkeypatch.delenv("BOOTSTRAP_LARGE_CATALOG", raising=False)
    else:
        monkeypatch.setenv("BOOTSTRAP_LARGE_CATALOG", raw_val)

    called = False

    def _spy(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError("importer should not be called")

    monkeypatch.setattr(bootstrap_mod, "import_catalog", _spy)
    result = run_bootstrap(db=db_session, large_catalog_path=tmp_path / "missing.csv.gz")
    assert result["large_catalog_result"] is None
    assert called is False


def test_bootstrap_large_catalog_true_applies_idempotently_without_leaking_secrets(
    db_session, monkeypatch, tmp_path, caplog
):
    secret_db_url = "postgresql://secretuser:SuperSecretDbPass!@db.internal:5432/prod"
    monkeypatch.setenv("DATABASE_URL", secret_db_url)
    monkeypatch.delenv("BOOTSTRAP_OWNER_USERNAME", raising=False)
    monkeypatch.delenv("BOOTSTRAP_OWNER_PASSWORD", raising=False)
    monkeypatch.delenv("BOOTSTRAP_CATALOG_ONLY", raising=False)
    monkeypatch.setenv("BOOTSTRAP_LARGE_CATALOG", "TRUE")

    gz_path = tmp_path / "large.csv.gz"
    with gzip.open(gz_path, "wt", encoding="utf-8", newline="") as fh:
        fh.write(
            TINY_LARGE_CSV_HEADER
            + "Front Brake Pad Set,BRK-LG-01,Hero,Disc Pad,Disc Pad,Hero Splendor\n"
            + "Completely Mystery Zzz999,MYS-LG-02,Generic,,,Universal\n"
        )

    with caplog.at_level(logging.INFO, logger="galaxy_autoparts.bootstrap"):
        r1 = run_bootstrap(db=db_session, large_catalog_path=gz_path)
    res1 = r1["large_catalog_result"]
    assert res1 is not None
    assert res1["new_catalog_parts"] == 2
    assert res1["stats"]["remaining_uncategorized"] == 1

    # Owner stocks part; rerun must be idempotent and preserve shop fields
    part = db_session.execute(select(Part).where(Part.part_number == "BRK-LG-01")).scalar_one()
    part.quantity = 4
    part.minimum_stock = 1
    part.purchase_price = Decimal("80.00")
    part.selling_price = Decimal("130.00")
    part.rack_location = "R1"
    db_session.commit()

    caplog.clear()
    with caplog.at_level(logging.INFO, logger="galaxy_autoparts.bootstrap"):
        r2 = run_bootstrap(db=db_session, large_catalog_path=gz_path)
    res2 = r2["large_catalog_result"]
    assert res2 is not None
    assert res2["new_catalog_parts"] == 0
    assert res2["matched_replaced"] == 0
    assert res2["matched_unchanged"] == 2

    db_session.refresh(part)
    assert part.quantity == 4
    assert part.minimum_stock == 1
    assert part.purchase_price == Decimal("80.00")
    assert part.selling_price == Decimal("130.00")
    assert part.rack_location == "R1"

    log_text = " ".join(rec.getMessage() for rec in caplog.records)
    assert "bootstrap_large_catalog complete:" in log_text
    assert "added=0" in log_text
    assert "final_total=2" in log_text
    assert "SuperSecretDbPass!" not in log_text
    assert secret_db_url not in log_text


def test_bootstrap_large_catalog_failure_fails_clearly_without_leaking(
    db_session, monkeypatch, tmp_path
):
    secret = "TopSecretToken!999"
    monkeypatch.setenv("BOOTSTRAP_LARGE_CATALOG", "true")
    gz_path = tmp_path / "large.csv.gz"
    gz_path.write_bytes(b"placeholder")

    def _boom(*_args, **_kwargs):
        raise ValueError(f"boom {secret}")

    monkeypatch.setattr(bootstrap_mod, "import_catalog", _boom)

    with pytest.raises(RuntimeError) as exc_info:
        run_bootstrap(db=db_session, large_catalog_path=gz_path)
    assert secret not in str(exc_info.value)
    assert "ValueError" in str(exc_info.value)
