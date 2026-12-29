"""Tests for Task V1: large catalog schema, importer, merge logic, search, facets, and reorder rules."""

import gzip
import sys
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select

BACKEND_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = BACKEND_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from app.models import Category, Part, StockMovement, Supplier, Vehicle  # noqa: E402
from import_catalog import import_catalog, normalize_category_path  # noqa: E402

HEADER = "Part Name,Part Number,Brand,Part Type,Category,Compatibility\n"


def _write_gz_csv(path: Path, body: str) -> Path:
    with gzip.open(path, "wt", encoding="utf-8", newline="") as fh:
        fh.write(HEADER + body)
    return path


def test_category_path_normalization():
    assert normalize_category_path("Brakes > Disc Pads > Front") == "Brakes > Disc Pads > Front"
    assert normalize_category_path("Engine > - > N/A > Piston") == "Engine > Piston"
    assert normalize_category_path("  >   >  ") == "Uncategorized"
    assert normalize_category_path(None) == "Uncategorized"


def test_model_fields_and_dry_run_writes_nothing(db_session, tmp_path):
    csv_gz = _write_gz_csv(
        tmp_path / "cat.csv.gz",
        "Brake Shoe,BRK-100,Hero,Brake,Brakes > Drum,Splendor Plus\n"
        "Air Filter,,Honda,Filter,Filters,Activa 6G\n",
    )
    res = import_catalog(db_session, csv_gz, apply=False)
    assert res["mode"] == "DRY-RUN"
    assert res["stats"]["total_rows"] == 2
    assert res["stats"]["blank_part_numbers"] == 1
    assert res["categories_to_create"] == 2
    assert res["new_catalog_parts"] == 2
    assert res["expected_final_total"] == 2
    assert db_session.execute(select(func.count(Part.id))).scalar_one() == 0
    assert db_session.execute(select(func.count(Category.id))).scalar_one() == 0


def test_import_handles_duplicates_blanks_and_is_idempotent(db_session, tmp_path):
    csv_gz = _write_gz_csv(
        tmp_path / "cat.csv.gz",
        "Clutch Plate,CLT-001,Bajaj,Clutch,Transmission,Pulsar 150\n"
        "Clutch Plate Heavy,CLT-001,TVS,Clutch,Transmission,Apache RTR\n"
        "Unknown Spacer,,Hero,Hardware,Body > Misc,Universal\n",
    )
    first = import_catalog(db_session, csv_gz, apply=True)
    assert first["new_catalog_parts"] == 3
    assert first["stats"]["duplicate_part_number_extra_rows"] == 1
    assert first["stats"]["blank_part_numbers"] == 1

    parts = db_session.execute(select(Part).order_by(Part.source_key)).scalars().all()
    assert len(parts) == 3
    assert parts[0].part_number == "CLT-001"
    assert parts[1].part_number == "CLT-001"
    assert parts[2].part_number is None
    assert all(p.source == "indianbikesspares" for p in parts)
    assert all(p.quantity == 0 and p.minimum_stock == 0 for p in parts)
    assert all(p.purchase_price == Decimal("0.00") and p.selling_price == Decimal("0.00") for p in parts)
    assert db_session.execute(select(func.count(Supplier.id))).scalar_one() == 0
    assert db_session.execute(select(func.count(Vehicle.id))).scalar_one() == 0

    # Owner stocks/prices first part, then reimport must preserve shop fields
    p0 = parts[0]
    p0.quantity = 9
    p0.minimum_stock = 3
    p0.purchase_price = Decimal("120.00")
    p0.selling_price = Decimal("195.00")
    p0.rack_location = "R2"
    db_session.commit()

    second = import_catalog(db_session, csv_gz, apply=True)
    assert second["new_catalog_parts"] == 0
    assert second["matched_replaced"] == 0
    assert second["matched_unchanged"] == 3

    db_session.refresh(p0)
    assert p0.quantity == 9
    assert p0.minimum_stock == 3
    assert p0.purchase_price == Decimal("120.00")
    assert p0.selling_price == Decimal("195.00")
    assert p0.rack_location == "R2"


def test_merge_replaces_matched_preserves_shop_data_keeps_unmatched_and_flags_ambiguous(
    db_session, sample_category, sample_supplier, tmp_path
):
    # Existing matched part with stock, prices, rack, supplier, movement
    matched_old = Part(
        part_name="Old Brake Pad",
        part_number="MRG-001",
        brand="Hero",
        category_id=sample_category.id,
        supplier_id=sample_supplier.id,
        supplier_part_number="SUP-MRG-1",
        quantity=7,
        minimum_stock=2,
        purchase_price=Decimal("80.00"),
        selling_price=Decimal("130.00"),
        rack_location="A9",
        source="manual",
        is_active=True,
    )
    unmatched_old = Part(
        part_name="Custom Shop Wire",
        part_number="SHOP-ONLY-99",
        brand="Local",
        category_id=sample_category.id,
        quantity=4,
        minimum_stock=1,
        purchase_price=Decimal("10.00"),
        selling_price=Decimal("25.00"),
        source="manual",
        is_active=True,
    )
    # Two existing parts sharing same catalog part_number -> ambiguous match
    amb_1 = Part(
        part_name="Fork Seal A",
        part_number="AMB-777",
        brand="Generic",
        category_id=sample_category.id,
        source="indianbikesspares",
        source_key="legacy:1",
        is_active=True,
    )
    amb_2 = Part(
        part_name="Fork Seal B",
        part_number="AMB-777",
        brand="Generic",
        category_id=sample_category.id,
        source="indianbikesspares",
        source_key="legacy:2",
        is_active=True,
    )
    db_session.add_all([matched_old, unmatched_old, amb_1, amb_2])
    db_session.flush()
    db_session.add(
        StockMovement(
            part_id=matched_old.id,
            movement_type="stock_in",
            quantity_change=7,
            reason="Initial stock",
        )
    )
    db_session.commit()

    csv_gz = _write_gz_csv(
        tmp_path / "merge.csv.gz",
        "Front Brake Pad Pro,MRG-001,Hero,Brake Pad,Brakes > Front,Splendor Plus / Passion\n"
        "Fork Seal Kit,AMB-777,OtherBrand,Seal,Suspension,Pulsar\n"
        "Brand New Chain Kit,NEW-500,Bajaj,Chain,Drivetrain,Pulsar 220\n",
    )

    dry = import_catalog(db_session, csv_gz, apply=False)
    assert dry["matched_replaced"] == 1
    assert dry["unmatched_old_kept"] == 3
    assert dry["ambiguous_matches"] == 1
    assert dry["new_catalog_parts"] == 2
    assert dry["expected_final_total"] == 6

    applied = import_catalog(db_session, csv_gz, apply=True)
    assert applied["expected_final_total"] == 6
    assert db_session.execute(select(func.count(Part.id))).scalar_one() == 6

    db_session.refresh(matched_old)
    assert matched_old.part_name == "Front Brake Pad Pro"
    assert matched_old.part_type == "Brake Pad"
    assert matched_old.compatibility_text == "Splendor Plus / Passion"
    assert matched_old.source == "indianbikesspares"
    assert matched_old.source_key == "indianbikesspares:1"
    # Shop fields strictly preserved
    assert matched_old.quantity == 7
    assert matched_old.minimum_stock == 2
    assert matched_old.purchase_price == Decimal("80.00")
    assert matched_old.selling_price == Decimal("130.00")
    assert matched_old.rack_location == "A9"
    assert matched_old.supplier_id == sample_supplier.id
    assert matched_old.supplier_part_number == "SUP-MRG-1"
    assert db_session.execute(select(func.count(StockMovement.id))).scalar_one() == 1

    # Unmatched old part kept intact
    assert db_session.get(Part, unmatched_old.id) is not None


def test_search_filters_pagination_facets_summary_and_staff_masking(
    db_session, owner_client, staff_client, tmp_path
):
    csv_gz = _write_gz_csv(
        tmp_path / "search.csv.gz",
        "Spark Plug Standard,NGK-CR7,NGK,Ignition,Ignition > Plugs,Hero Splendor Plus\n"
        "Spark Plug Iridium,NGK-CR7IX,NGK,Ignition,Ignition > Plugs,Bajaj Pulsar 150\n"
        "Drive Belt,BLT-900,Bando,Belt,Transmission,Honda Activa 6G\n",
    )
    import_catalog(db_session, csv_gz, apply=True)

    # Add 1 stocked manual part with minimum_stock > 0 in Transmission category
    cat = db_session.execute(
        select(Category).where(Category.name == "Transmission")
    ).scalar_one()
    manual = owner_client.post(
        "/api/parts",
        json={
            "part_name": "Manual Oil Seal",
            "part_number": "MAN-SEAL-1",
            "brand": "SKF",
            "part_type": "Seal",
            "compatibility_text": "TVS Apache",
            "category_id": cat.id,
            "quantity": 1,
            "minimum_stock": 4,
            "purchase_price": "30.00",
            "selling_price": "60.00",
        },
    )
    assert manual.status_code == 201

    # Search across name, part_number, brand, part_type, category, compatibility
    assert owner_client.get("/api/parts?search=Iridium").json()["total"] == 1
    assert owner_client.get("/api/parts?search=BLT-900").json()["total"] == 1
    assert owner_client.get("/api/parts?search=Bando").json()["total"] == 1
    assert owner_client.get("/api/parts?search=Ignition").json()["total"] == 2
    assert owner_client.get("/api/parts?search=Transmission").json()["total"] == 2
    assert owner_client.get("/api/parts?search=Activa").json()["total"] == 1

    # Exact filters
    assert owner_client.get("/api/parts?brand=NGK").json()["total"] == 2
    assert owner_client.get("/api/parts?part_type=Belt").json()["total"] == 1
    assert owner_client.get("/api/parts?compatibility=Pulsar").json()["total"] == 1

    # Pagination
    page1 = owner_client.get("/api/parts?limit=2&offset=0").json()
    assert page1["total"] == 4
    assert len(page1["items"]) == 2
    assert page1["has_next"] is True
    assert page1["items"][0]["part_type"] is not None

    # Facet/autocomplete endpoints
    brands = owner_client.get("/api/catalog/brands").json()
    assert [b["value"] for b in brands] == ["Bando", "NGK", "SKF"]
    compats = owner_client.get("/api/catalog/compatibilities?q=Hero&limit=5").json()
    assert len(compats) == 1
    assert compats[0]["value"] == "Hero Splendor Plus"
    names = owner_client.get("/api/catalog/part-names?q=Spark&limit=1").json()
    assert len(names) == 1

    # Summary: includes 3 zero-qty catalog rows in total & out_of_stock,
    # but reorder cost ONLY counts manual part with minimum_stock > 0:
    # suggested = max(4*2 - 1, 4) = 7 -> 7 * 30 = 210.00
    owner_sum = owner_client.get("/api/inventory/summary").json()
    assert owner_sum["total_parts"] == 4
    assert owner_sum["out_of_stock"] == 3
    assert owner_sum["low_stock"] == 1
    assert owner_sum["available"] == 0
    assert Decimal(str(owner_sum["estimated_reorder_cost"])) == Decimal("210.00")

    # Staff masking preserved
    staff_sum = staff_client.get("/api/inventory/summary").json()
    assert staff_sum["estimated_reorder_cost"] is None
    staff_list = staff_client.get("/api/parts").json()
    assert all(item["purchase_price"] is None for item in staff_list["items"])
