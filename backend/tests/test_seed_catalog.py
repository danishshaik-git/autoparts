"""Tests for catalog-only seed mode in backend/scripts/seed_catalog.py."""

import sys
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select

BACKEND_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = BACKEND_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from app.models import Category, Part, PartCompatibility, StockMovement, Supplier, Vehicle  # noqa: E402
from seed_catalog import apply_import, audit_csv  # noqa: E402

SAMPLE_CSV = """part_name,part_number,brand,type,compatible_vehicle,category,quantity,minimum_stock,rack_location,purchase_price,selling_price,unit,notes
Front Brake Pad Set,CAT-BRK-01,Hero,Bike,Hero Splendor Plus,Brakes,12,4,A1,110.00,180.00,set,
Chain Sprocket Kit,CAT-DRV-01,Bajaj,Bike,Bajaj Pulsar 150,Transmission,5,2,B2,450.00,690.00,kit,
"""


def test_catalog_only_dry_run_audit_writes_nothing(db_session, tmp_path):
    csv_file = tmp_path / "catalog.csv"
    csv_file.write_text(SAMPLE_CSV, encoding="utf-8")

    report = audit_csv(csv_file)
    assert len(report.valid_rows) == 2
    assert db_session.execute(select(func.count(Part.id))).scalar_one() == 0
    assert db_session.execute(select(func.count(Category.id))).scalar_one() == 0


def test_catalog_only_apply_zeroes_fields_and_is_idempotent(
    db_session, owner_client, tmp_path
):
    csv_file = tmp_path / "catalog.csv"
    csv_file.write_text(SAMPLE_CSV, encoding="utf-8")

    report = audit_csv(csv_file)
    created_cats, created_parts, skipped = apply_import(
        report, catalog_only=True, db=db_session
    )
    assert (created_cats, created_parts, skipped) == (2, 2, 0)

    parts = db_session.execute(select(Part).order_by(Part.part_number)).scalars().all()
    assert len(parts) == 2
    for part in parts:
        assert part.quantity == 0
        assert part.minimum_stock == 0
        assert part.purchase_price == Decimal("0.00")
        assert part.selling_price == Decimal("0.00")
        assert part.supplier_id is None
        assert part.supplier_part_number is None
        assert part.rack_location is None
        assert part.is_active is True
        assert "catalog entry — verify before use" in part.notes.lower()
        assert "compatible vehicle" in part.notes.lower()

    # No suppliers, vehicles, compatibility links, or stock movements invented
    assert db_session.execute(select(func.count(Supplier.id))).scalar_one() == 0
    assert db_session.execute(select(func.count(Vehicle.id))).scalar_one() == 0
    assert db_session.execute(select(func.count(PartCompatibility.part_id))).scalar_one() == 0
    assert db_session.execute(select(func.count(StockMovement.id))).scalar_one() == 0

    # Summary: all out of stock, 0 available, 0 low, ₹0 reorder cost
    summary = owner_client.get("/api/inventory/summary").json()
    assert summary["total_parts"] == 2
    assert summary["available"] == 0
    assert summary["low_stock"] == 0
    assert summary["out_of_stock"] == 2
    assert Decimal(str(summary["estimated_reorder_cost"])) == Decimal("0.00")

    # Simulate owner editing/stocking one part, then rerun -> untouched
    brake_pad = parts[0]
    brake_pad.quantity = 8
    brake_pad.minimum_stock = 3
    brake_pad.purchase_price = Decimal("115.00")
    brake_pad.selling_price = Decimal("195.00")
    brake_pad.rack_location = "R4"
    db_session.commit()

    rerun = apply_import(report, catalog_only=True, db=db_session)
    assert rerun == (0, 0, 2)

    db_session.refresh(brake_pad)
    assert brake_pad.quantity == 8
    assert brake_pad.minimum_stock == 3
    assert brake_pad.purchase_price == Decimal("115.00")
    assert brake_pad.selling_price == Decimal("195.00")
    assert brake_pad.rack_location == "R4"
