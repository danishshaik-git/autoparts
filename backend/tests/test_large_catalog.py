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
from import_catalog import (  # noqa: E402
    clean_part_name_and_number,
    clean_part_number,
    import_catalog,
    infer_category_and_part_type,
    normalize_category_path,
)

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

    # Owner-only reorder endpoint returns only minimum_stock > 0 items
    owner_reorder = owner_client.get("/api/inventory/reorder")
    assert owner_reorder.status_code == 200
    rj = owner_reorder.json()
    assert rj["total"] == 1
    assert rj["low_stock"] == 1
    assert rj["out_of_stock"] == 0
    assert Decimal(str(rj["estimated_reorder_cost"])) == Decimal("210.00")
    assert rj["items"][0]["part_number"] == "MAN-SEAL-1"

    # Staff is denied reorder endpoint
    assert staff_client.get("/api/inventory/reorder").status_code == 403


def test_category_inference_brake_vs_contact_breaker_and_misspellings():
    # Brake shoes & misspellings -> Brake Shoes
    assert infer_category_and_part_type("Ambition Front Or Rear Break Shoe") == ("Brake Shoes", "Brake Shoes")
    assert infer_category_and_part_type("Bajaj M-80 Break Shoe") == ("Brake Shoes", "Brake Shoes")
    assert infer_category_and_part_type("Brack Shoe Assy Front – Bullet Royal Enfield") == ("Brake Shoes", "Brake Shoes")

    # Contact breaker MUST NOT classify as brake
    cb = infer_category_and_part_type("Contact Breaker Assembly Hero Splendor")
    assert cb == ("Electrical", "Contact Breaker")
    assert "brake" not in cb[0].lower()

    # Foot braket is a bracket, not brake
    assert infer_category_and_part_type("Foot Braket Pulsar Digital Rh") == ("Bracket", "Bracket")

    # Common misspellings and abbreviations
    assert infer_category_and_part_type("Crashguard(butterfly)-yamaha Rx100/rx135") == ("Crash/Saree Guard", "Crash/Saree Guard")
    assert infer_category_and_part_type("Sariguard Set-yamaha Rx100/rx135") == ("Crash/Saree Guard", "Crash/Saree Guard")
    assert infer_category_and_part_type("Carburattor Assy-yamaha Rx100") == ("Carburettor Assembly", "Carburettor Assembly")
    assert infer_category_and_part_type("Carburator Manifold For Bajaj Pulsar 135") == ("Carburettor Assembly", "Carburettor Assembly")
    assert infer_category_and_part_type("Carborator fluit for Honda Activa 3g") == ("Carburettor Float", "Carburettor Float")
    assert infer_category_and_part_type("Lockset (3 In 1) For Bajaj Pulsar 200ns") == ("Lock Set/Key Set", "Lock Set/Key Set")
    assert infer_category_and_part_type("Light Assy Head | Passion X Pro | Hero") == ("Head Light Assembly", "Head Light Assembly")
    assert infer_category_and_part_type("Light Assy. Rear Comb. | Destini 125 | Hero") == ("Tail Light Assembly", "Tail Light Assembly")
    assert infer_category_and_part_type("H.l.doom Metal Xl Super") == ("Head Light Assembly", "Head Light Assembly")
    assert infer_category_and_part_type("H.l.firing Glass Apache/rtr") == ("Head Light Visor/Mask", "Head Light Visor/Mask")
    assert infer_category_and_part_type("T.l Jalli For Xl Super") == ("Tail Light Assembly", "Tail Light Assembly")
    assert infer_category_and_part_type("Swingaram Assy-yamaha-fz16/fzs") == ("Swingarm Assembly", "Swingarm Assembly")
    assert infer_category_and_part_type("Spoke & Nipple Set-jawa Yazdi") == ("Spokes", "Spokes")
    assert infer_category_and_part_type("Pisston Assembly No 75 Standard") == ("Piston Kit", "Piston Kit")
    assert infer_category_and_part_type("Roker Set Standard") == ("Rocker Set", "Rocker Set")
    assert infer_category_and_part_type("Farak Balls For Activa") == ("Fork Balls", "Fork Balls")
    assert infer_category_and_part_type("Bendex For Tvs Jupiter All Models") == ("Starter Motor", "Starter Motor")
    assert infer_category_and_part_type("585467/a Front Right Traficator Assy For Gt – 535") == ("Indicator Assembly", "Indicator Assembly")

    # Task V2f round-2 rules & typos
    assert infer_category_and_part_type("Front Pad Set") == ("Disc Pad", "Disc Pad")
    assert infer_category_and_part_type("Pad Set Frontbrake Unicorn Bs-6") == ("Disc Pad", "Disc Pad")
    assert infer_category_and_part_type("Hero Genuine Ecable Set Throt-06179kzaw00s Passion_x_pro") == ("Throttle Cable", "Throttle Cable")
    assert infer_category_and_part_type("Hero Motor Unit, Starter – 31210ktp890s MAESTRO PLEASURE") == ("Starter Motor", "Starter Motor")
    assert infer_category_and_part_type("Kawasaki Ninja 250r 300 Z250 Ball Racer Set") == ("Fork Cone Set", "Fork Cone Set")
    assert infer_category_and_part_type("Ktm Bike Petro Stainer") == ("Fuel Filter", "Fuel Filter")
    assert infer_category_and_part_type("Maddog Dimmer Quad Level Brightness Control For Ultimate Visibility") == ("Head Light Assembly", "Head Light Assembly")
    assert infer_category_and_part_type("HJG 4 LED Pair Dimmerstat Auxilary Light") == ("Head Light Assembly", "Head Light Assembly")
    assert infer_category_and_part_type("Petrol Cork") == ("Fuel/Air Pipe", "Fuel Cock/Tap")
    assert infer_category_and_part_type("R15 Mmask Monstar Edition") == ("Head Light Visor/Mask", "Head Light Visor/Mask")
    assert infer_category_and_part_type("Footmatt Grazia Bs6 Black") == ("Center Mat", "Center Mat")
    assert infer_category_and_part_type("Choke Pisten Kit") == ("Carburettor Assembly", "Carburettor Assembly")
    assert infer_category_and_part_type("Access 125 CC New Model Liver Set Standard") == ("Lever Set", "Lever Set")
    assert infer_category_and_part_type("Access 125 CC New Model Farrak Gage Standard") == ("Fork Assembly/Pipe", "Fork Assembly/Pipe")
    assert infer_category_and_part_type("R15 HEAD BEEDING") == ("Rubber Parts", "Rubber Parts")

    # Task V2g round-3 rules & false-positive guards
    assert infer_category_and_part_type("Adaptor") == ("Adaptor", "Adaptor")
    assert infer_category_and_part_type("Adaptor With Pav") == ("Adaptor", "Adaptor")
    assert infer_category_and_part_type("Black Adventure Handguards") == ("Guard", "Handguard")
    assert infer_category_and_part_type("Chainpad Assy") == ("Chain", "Chain Pad")
    assert infer_category_and_part_type("Choke Plunger Assembly UCD33") == ("Carburettor Assembly", "Carburettor Assembly")
    assert infer_category_and_part_type("Rolon Special Edition Sliding Rollers") == ("Clutch Roller", "Clutch Roller")
    assert infer_category_and_part_type("Three Bond Gasket Maker") == ("Packing/Gasket", "Packing/Gasket")
    assert infer_category_and_part_type("Rod Connecting For Karizma") == ("Crankshaft/Connecting Rod", "Crankshaft/Connecting Rod")
    assert infer_category_and_part_type("Stem Comp Strg For Splendor Ismart") == ("Handle T Stem", "Handle T Stem")

    # Generic words alone MUST NOT classify
    for generic in ("Compatible", "Kit", "Set", "Assy", "Genuine", "Original", "Standard", "Unit", "Combo", "Adventure"):
        assert infer_category_and_part_type(generic) is None

    # Task V2h round-4 context & typo rules
    assert infer_category_and_part_type("Case Sub Assy Air/c Splendor Plus") == ("Air Filter", "Air Filter")
    assert infer_category_and_part_type("Lens Assy | Maestro Edge 125") == ("Head Light Assembly", "Head Light Lens/Glass")
    assert infer_category_and_part_type("Glass Assy | Destini 125") == ("Head Light Assembly", "Head Light Lens/Glass")
    assert infer_category_and_part_type("Bezel Assy For Xtreme Sports") == ("Head Light Assembly", "Head Light Assembly")
    assert infer_category_and_part_type("Front Body") == ("Body", "Body Parts")
    assert infer_category_and_part_type("Royal Enfield Leather Keychain") == ("Accessories", "Accessories")
    assert infer_category_and_part_type("Hjg Fast Charger For Motorbike") == ("Mobile Charger", "Mobile Charger")
    assert infer_category_and_part_type("Ktm Bike Plug Adopter") == ("Adaptor", "Adaptor")
    assert infer_category_and_part_type("R15 V3mask Red Colour") == ("Head Light Visor/Mask", "Head Light Visor/Mask")
    assert infer_category_and_part_type("R15 V4 And R15m Shock Upsorber") == ("Shock Absorber", "Shock Absorber")
    assert infer_category_and_part_type("Shocksorber Black Set Standard") == ("Shock Absorber", "Shock Absorber")
    assert infer_category_and_part_type("Showpiece Antenna Standard Bullet Old") == ("Accessories", "Accessories")
    assert infer_category_and_part_type("Tank Standard Heavy Duty Super Xl") == ("Fuel Tank", "Fuel Tank")
    assert infer_category_and_part_type("ASSEMBLY DRIVE SHAFT LEFT HAND 3W") == ("Axles", "Axles")


def test_category_inference_preserves_source_and_owner_edits_and_is_idempotent(
    db_session, sample_supplier, tmp_path
):
    uncat = Category(name="Uncategorized")
    owner_custom = Category(name="Custom Owner Brakes")
    db_session.add_all([uncat, owner_custom])
    db_session.flush()

    # Existing row 1: previously imported with blank category -> Uncategorized, owner stocked it
    row_uncat = Part(
        part_name="Bajaj M-80 Break Shoe",
        part_number="INF-001",
        brand="Bajaj",
        part_type=None,
        category_id=uncat.id,
        supplier_id=sample_supplier.id,
        quantity=6,
        minimum_stock=2,
        purchase_price=Decimal("45.00"),
        selling_price=Decimal("90.00"),
        rack_location="B4",
        source="indianbikesspares",
        source_key="indianbikesspares:1",
        is_active=True,
    )
    # Existing row 2: blank source category, but owner manually changed category away from Uncategorized
    row_owner_edited = Part(
        part_name="Ambition Front Or Rear Break Shoe",
        part_number="INF-002",
        brand="Hero",
        part_type="Shop Verified Type",
        category_id=owner_custom.id,
        quantity=3,
        minimum_stock=1,
        purchase_price=Decimal("55.00"),
        selling_price=Decimal("110.00"),
        rack_location="C1",
        source="indianbikesspares",
        source_key="indianbikesspares:2",
        is_active=True,
    )
    db_session.add_all([row_uncat, row_owner_edited])
    db_session.commit()

    csv_gz = _write_gz_csv(
        tmp_path / "infer.csv.gz",
        "Bajaj M-80 Break Shoe,INF-001,Bajaj,,,M-80\n"
        "Ambition Front Or Rear Break Shoe,INF-002,Hero,,,Ambition\n"
        "Contact Breaker Assembly,INF-003,Hero,Ignition,Original Source Cat,Splendor\n"
        "Completely Mystery Item Xyz999,INF-004,Generic,,,Universal\n",
    )

    # Dry-run checks counts without modifying DB
    dry = import_catalog(db_session, csv_gz, apply=False)
    assert dry["stats"]["blank_categories"] == 3
    assert dry["stats"]["inferred_categories"] == 2
    assert dry["stats"]["remaining_uncategorized"] == 1
    assert dry["existing_category_changes"] == 1
    assert dry["existing_category_preserved_owner"] == 1
    db_session.refresh(row_uncat)
    assert row_uncat.category_id == uncat.id  # dry-run did not write

    # Apply
    applied = import_catalog(db_session, csv_gz, apply=True)
    assert applied["existing_category_changes"] == 1
    assert applied["existing_category_preserved_owner"] == 1

    db_session.refresh(row_uncat)
    db_session.refresh(row_owner_edited)

    # Uncategorized row upgraded to Brake Shoes, blank part_type filled, shop fields preserved
    cat_names = {c.id: c.name for c in db_session.execute(select(Category)).scalars().all()}
    assert cat_names[row_uncat.category_id] == "Brake Shoes"
    assert row_uncat.part_type == "Brake Shoes"
    assert row_uncat.quantity == 6
    assert row_uncat.minimum_stock == 2
    assert row_uncat.purchase_price == Decimal("45.00")
    assert row_uncat.selling_price == Decimal("90.00")
    assert row_uncat.rack_location == "B4"
    assert row_uncat.supplier_id == sample_supplier.id

    # Owner-edited row strictly preserved (both category and existing non-blank part_type)
    assert cat_names[row_owner_edited.category_id] == "Custom Owner Brakes"
    assert row_owner_edited.part_type == "Shop Verified Type"
    assert row_owner_edited.quantity == 3
    assert row_owner_edited.rack_location == "C1"

    # Non-blank source category preserved even though name matches Contact Breaker rule
    src_row = db_session.execute(select(Part).where(Part.part_number == "INF-003")).scalar_one()
    assert cat_names[src_row.category_id] == "Original Source Cat"
    assert src_row.part_type == "Ignition"

    # Unmatched mystery row stays Uncategorized with blank part_type
    mystery = db_session.execute(select(Part).where(Part.part_number == "INF-004")).scalar_one()
    assert cat_names[mystery.category_id] == "Uncategorized"
    assert mystery.part_type is None

    # Idempotent re-import: zero category changes, zero replaced, zero new
    second = import_catalog(db_session, csv_gz, apply=True)
    assert second["new_catalog_parts"] == 0
    assert second["existing_category_changes"] == 0
    assert second["matched_replaced"] == 0
    assert second["matched_unchanged"] == 4


def test_name_and_part_number_cleanup_rules():
    # Leading ? stripped + P.NO and trailing ,?CODE removed
    r1 = clean_part_name_and_number(
        "ASSEMBLY CLUTCH B104D P.NO PF551412 PLATINA-100 ES/KS/110/COMFORTECH BS-4/BS-6 2017-2025,?PF551412",
        "?PF551412",
        "Bajaj Platina",
    )
    assert r1["part_number"] == "PF551412"
    assert r1["number_cleaned"] is True
    assert r1["name_cleaned"] is True
    assert "P.NO" not in r1["part_name"]
    assert ",?PF551412" not in r1["part_name"]
    assert "PF551412" not in r1["part_name"]
    assert r1["part_name"] == "ASSEMBLY CLUTCH B104D"

    # Leading . stripped + embedded code + trailing vehicle fitment removed
    r2 = clean_part_name_and_number(
        "594691/a Push Rod Kit Rear M/c – Nt Royal Enfield Classic Double Disc",
        ".594691/A",
        "Royal Enfield Bullet",
    )
    assert r2["part_number"] == "594691/A"
    assert r2["number_cleaned"] is True
    assert r2["part_name"] == "Push Rod Kit Rear M/c – Nt"

    # Leading comma+space cleaned + vehicle/oem tail removed
    r2b = clean_part_name_and_number(
        "Cam Brake N2110130 Tvs Victor Gx 100 (oem),",
        ", N2110130",
        "TVS Victor",
    )
    assert r2b["part_number"] == "N2110130"
    assert r2b["number_cleaned"] is True
    assert r2b["part_name"] == "Cam Brake"

    # CDI DC UNIT D102A P.NO JZ351208 fitment tail stripped
    r2c = clean_part_name_and_number(
        "CDI DC UNIT D102A P.NO JZ351208 DISCOVER-125/150/150-S/150-F BS-3 2008-2016,?JZ351208",
        "?JZ351208",
        "Bajaj Discover",
    )
    assert r2c["part_number"] == "JZ351208"
    assert r2c["part_name"] == "CDI DC UNIT D102A"

    # Internal IBS serial replaced by embedded real Part No
    r3 = clean_part_name_and_number(
        "Cdi For Hero Glamour Pgm Fi | Part No: 38770-ktr-942",
        "IBS10440",
        "Hero Honda Glamour",
    )
    assert r3["part_number"] == "38770-KTR-942"
    assert r3["embedded_extracted"] is True
    assert r3["internal_replaced"] is True
    assert "Part No" not in r3["part_name"]
    assert r3["part_name"] == "Cdi For Hero Glamour Pgm Fi"

    # 8-char hex hash-like SKU replaced by embedded P.NO
    r4 = clean_part_name_and_number(
        "Fork Seal Kit P.NO 51490-KFN-851 Honda Activa",
        "a1b2c3d4",
        "Honda Activa",
    )
    assert r4["part_number"] == "51490-KFN-851"
    assert r4["internal_replaced"] is True
    assert "P.NO" not in r4["part_name"]

    # Ambiguous conflict: embedded code disagrees with non-internal existing number -> do NOT guess
    r5 = clean_part_name_and_number(
        "Brake Cable P.NO ZZ999999 Splendor",
        "AA111111",
        "Hero Splendor",
    )
    assert r5["ambiguous_conflict"] is True
    assert r5["part_number"] == "AA111111"
    assert "P.NO ZZ999999" in r5["part_name"]

    # Compatibility suffix removed only when safe; generic remainder is kept intact
    r6 = clean_part_name_and_number(
        "Assembly Clutch For Bajaj CT100",
        "PF551412",
        "Bajaj CT100",
    )
    assert r6["part_name"] == "Assembly Clutch"

    r7 = clean_part_name_and_number(
        "Cover For Bajaj CT100",
        "DU100001",
        "Bajaj CT100",
    )
    assert r7["part_name"] == "Cover For Bajaj CT100"

    # Never strip part nouns after a vehicle make (e.g. "888299 Royal Enfield Bullet Push Rod Kit Uce")
    r8 = clean_part_name_and_number(
        "888299 Royal Enfield Bullet Push Rod Kit Uce",
        "888299",
        "Royal Enfield Bullet",
    )
    assert "Push Rod Kit" in r8["part_name"]
    assert r8["part_name"] != "888299"

    r9 = clean_part_name_and_number(
        "Bajaj M-80 Break Shoe",
        "IBS99999",
        "Bajaj M-80",
    )
    assert "Break Shoe" in r9["part_name"]

    r10 = clean_part_name_and_number(
        "Front Nose Fit For Honda Dio N/m Type-2 Black",
        "RAM-580G",
        "Honda Dio",
    )
    assert r10["part_name"] == "Front Nose"

    r11 = clean_part_name_and_number(
        "Bando Fan Belt-mahindra Kinetic Honda Dx100 Green",
        "BANDO-1",
        "Mahindra; Kinetic Honda",
    )
    assert r11["part_name"] == "Bando Fan Belt"

    # Leading Royal Enfield codes extracted when current part_number is hex hash
    r12 = clean_part_name_and_number(
        "146450 Royal Enfield Original Kicker Spring-2nos For All Models",
        "02DC9303",
        "Royal Enfield Bullet",
    )
    assert r12["part_number"] == "146450"
    assert r12["leading_extracted"] is True
    assert r12["internal_replaced"] is True
    assert r12["part_name"] == "Original Kicker Spring-2nos"

    r13 = clean_part_name_and_number(
        "580387/d Accelerator Cable For Thunder Bird 350 Cc",
        "0ACA36B7",
        "Royal Enfield Thunderbird",
    )
    assert r13["part_number"] == "580387/D"
    assert r13["leading_extracted"] is True
    assert r13["part_name"] == "Accelerator Cable"

    r14 = clean_part_name_and_number(
        "594715/a Royal Enfield Front Brake Pad Set (bibry)",
        "009B6465",
        "Royal Enfield Bullet",
    )
    assert r14["part_number"] == "594715/A"
    assert r14["leading_extracted"] is True
    assert r14["part_name"] == "Front Brake Pad Set (bibry)"

    # Non-part-number leading sizes/years must NOT be extracted
    r15 = clean_part_name_and_number(
        "350 Cc Cylinder Kit Standard",
        "009B6465",
        "Royal Enfield Classic 350",
    )
    assert r15["leading_extracted"] is False
    assert r15["part_number"] == "009B6465"

    assert clean_part_number("?PF161248") == ("PF161248", True)
    assert clean_part_number(None) == (None, False)


def test_cleanup_reimport_preserves_shop_fields_and_is_idempotent(
    db_session, sample_supplier, tmp_path
):
    uncat = Category(name="Uncategorized")
    db_session.add(uncat)
    db_session.flush()

    existing = Part(
        part_name="CABLE BRAKE FRONT P.NO PF161248 PLATINA-100 BS-4/BS-6 2017-2025,?PF161248",
        part_number="?PF161248",
        brand="Bajaj",
        part_type=None,
        category_id=uncat.id,
        compatibility_text="Bajaj Platina",
        supplier_id=sample_supplier.id,
        supplier_part_number="SUP-PF-1",
        quantity=5,
        minimum_stock=2,
        purchase_price=Decimal("70.00"),
        selling_price=Decimal("125.00"),
        rack_location="D3",
        source="indianbikesspares",
        source_key="indianbikesspares:1",
        is_active=True,
    )
    db_session.add(existing)
    db_session.commit()

    csv_gz = _write_gz_csv(
        tmp_path / "cleanup.csv.gz",
        "CABLE BRAKE FRONT P.NO PF161248 PLATINA-100 BS-4/BS-6 2017-2025,?PF161248,?PF161248,Bajaj,,,Bajaj Platina\n",
    )

    dry = import_catalog(db_session, csv_gz, apply=False)
    assert dry["existing_name_changes"] == 1
    assert dry["existing_number_changes"] == 1
    assert dry["existing_category_changes"] == 1

    applied = import_catalog(db_session, csv_gz, apply=True)
    assert applied["existing_name_changes"] == 1
    assert applied["existing_number_changes"] == 1

    db_session.refresh(existing)
    assert existing.part_number == "PF161248"
    assert "P.NO" not in existing.part_name
    assert ",?PF161248" not in existing.part_name
    # Shop fields untouched
    assert existing.quantity == 5
    assert existing.minimum_stock == 2
    assert existing.purchase_price == Decimal("70.00")
    assert existing.selling_price == Decimal("125.00")
    assert existing.rack_location == "D3"
    assert existing.supplier_id == sample_supplier.id
    assert existing.supplier_part_number == "SUP-PF-1"

    # Re-import is strictly idempotent
    second = import_catalog(db_session, csv_gz, apply=True)
    assert second["existing_name_changes"] == 0
    assert second["existing_number_changes"] == 0
    assert second["existing_category_changes"] == 0
    assert second["matched_replaced"] == 0
    assert second["matched_unchanged"] == 1
