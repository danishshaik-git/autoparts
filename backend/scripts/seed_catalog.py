"""Catalog seed/import audit and dry-run script for Galaxy AutoParts.

Default mode is DRY-RUN (read-only audit, no database writes).
The `--apply` flag exists for a future approved import and is NOT run by default.

Usage (from backend/):
    .venv/bin/python scripts/seed_catalog.py
    .venv/bin/python scripts/seed_catalog.py --csv data/catalog_seed.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
DEFAULT_CSV_PATH = BACKEND_DIR / "data" / "catalog_seed.csv"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

VALID_UNITS = {"piece", "pair", "set", "kit", "bottle", "pack", "roll"}
REQUIRED_COLUMNS = (
    "part_name",
    "part_number",
    "category",
    "quantity",
    "minimum_stock",
    "purchase_price",
    "selling_price",
    "unit",
)
FIELD_MAPPING = {
    "part_name": "parts.part_name (trimmed, required, non-empty)",
    "part_number": "parts.part_number (trimmed, required, case-insensitive unique)",
    "brand": "parts.brand (optional text, blank -> NULL; inferred by data.js for expanded 66)",
    "category": "categories.name -> parts.category_id (trimmed, required)",
    "quantity": "parts.quantity (integer >= 0)",
    "minimum_stock": "parts.minimum_stock (integer >= 0)",
    "rack_location": "parts.rack_location (optional text, blank -> NULL)",
    "purchase_price": "parts.purchase_price (NUMERIC(12,2) >= 0.00)",
    "selling_price": "parts.selling_price (NUMERIC(12,2) >= 0.00)",
    "unit": "parts.unit (must be in canonical DB unit list)",
    "notes": "parts.notes (optional text, blank -> NULL)",
    "type": "UNMAPPED / AMBIGUOUS -> free-form vehicle type (includes 'Universal', 'Scooter (EV)', not in DB enum)",
    "compatible_vehicle": "UNMAPPED / AMBIGUOUS -> free-text / multi-vehicle string; manual mapping required",
}
MISSING_DB_FIELDS = {
    "parts.supplier_id": "No supplier column in CSV (left NULL; fake 'Sample supplier' not imported)",
    "parts.supplier_part_number": "Not present in CSV (left NULL)",
    "parts.is_active": "Defaults to TRUE in DB",
}


@dataclass
class ValidPartRow:
    row_number: int
    part_name: str
    part_number: str
    brand: Optional[str]
    category: str
    quantity: int
    minimum_stock: int
    rack_location: Optional[str]
    purchase_price: Decimal
    selling_price: Decimal
    unit: str
    notes: Optional[str]
    raw_type: str
    raw_compatible_vehicle: str


@dataclass
class AuditReport:
    headers: List[str] = field(default_factory=list)
    row_count: int = 0
    unique_part_numbers: Set[str] = field(default_factory=set)
    duplicate_part_numbers: List[Tuple[int, str]] = field(default_factory=list)
    missing_required: List[Tuple[int, str]] = field(default_factory=list)
    invalid_numeric: List[Tuple[int, str]] = field(default_factory=list)
    invalid_units: List[Tuple[int, str]] = field(default_factory=list)
    excluded_test_rows: List[Tuple[int, str]] = field(default_factory=list)
    skipped_rows: List[Tuple[int, str]] = field(default_factory=list)
    valid_rows: List[ValidPartRow] = field(default_factory=list)
    categories_found: Counter = field(default_factory=Counter)
    brands_found: Counter = field(default_factory=Counter)
    suppliers_found: Counter = field(default_factory=Counter)
    vehicle_types_found: Counter = field(default_factory=Counter)
    compat_values_found: List[str] = field(default_factory=list)
    ambiguous_compat_rows: int = 0


def _clean_opt(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed if trimmed else None


def _parse_non_negative_int(raw: str) -> Optional[int]:
    try:
        val = int(raw.strip())
    except (ValueError, AttributeError):
        return None
    return val if val >= 0 else None


def _parse_non_negative_decimal(raw: str) -> Optional[Decimal]:
    try:
        val = Decimal(raw.strip()).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, AttributeError):
        return None
    return val if val >= Decimal("0.00") else None


def _is_test_row(part_name: str, part_number: str) -> bool:
    return "TEST" in part_name.upper() or "TEST" in part_number.upper()


def audit_csv(csv_path: Path) -> AuditReport:
    report = AuditReport()
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        report.headers = list(reader.fieldnames or [])
        seen_numbers: Set[str] = set()

        for row_num, row in enumerate(reader, start=2):
            report.row_count += 1
            reasons: List[str] = []

            part_name = (row.get("part_name") or "").strip()
            part_number = (row.get("part_number") or "").strip()
            brand = _clean_opt(row.get("brand"))
            category = (row.get("category") or "").strip()
            raw_qty = (row.get("quantity") or "").strip()
            raw_min = (row.get("minimum_stock") or "").strip()
            raw_pp = (row.get("purchase_price") or "").strip()
            raw_sp = (row.get("selling_price") or "").strip()
            unit = (row.get("unit") or "").strip().lower()
            rack_location = _clean_opt(row.get("rack_location"))
            notes = _clean_opt(row.get("notes"))
            raw_type = (row.get("type") or "").strip()
            raw_compat = (row.get("compatible_vehicle") or "").strip()

            if _is_test_row(part_name, part_number):
                msg = f"TEST row excluded ({part_number or '<no number>'} / {part_name or '<no name>'})"
                report.excluded_test_rows.append((row_num, msg))
                report.skipped_rows.append((row_num, msg))
                continue

            missing_cols = [col for col in REQUIRED_COLUMNS if not (row.get(col) or "").strip()]
            if missing_cols:
                msg = f"missing required field(s): {', '.join(missing_cols)}"
                report.missing_required.append((row_num, msg))
                reasons.append(msg)

            norm_number = part_number.lower()
            if norm_number:
                report.unique_part_numbers.add(norm_number)
                if norm_number in seen_numbers:
                    msg = f"duplicate part_number '{part_number}'"
                    report.duplicate_part_numbers.append((row_num, msg))
                    reasons.append(msg)
                else:
                    seen_numbers.add(norm_number)

            qty = _parse_non_negative_int(raw_qty)
            if qty is None:
                msg = f"invalid quantity '{raw_qty}'"
                report.invalid_numeric.append((row_num, msg))
                reasons.append(msg)

            min_stock = _parse_non_negative_int(raw_min)
            if min_stock is None:
                msg = f"invalid minimum_stock '{raw_min}'"
                report.invalid_numeric.append((row_num, msg))
                reasons.append(msg)

            purchase_price = _parse_non_negative_decimal(raw_pp)
            if purchase_price is None:
                msg = f"invalid purchase_price '{raw_pp}'"
                report.invalid_numeric.append((row_num, msg))
                reasons.append(msg)

            selling_price = _parse_non_negative_decimal(raw_sp)
            if selling_price is None:
                msg = f"invalid selling_price '{raw_sp}'"
                report.invalid_numeric.append((row_num, msg))
                reasons.append(msg)

            if unit and unit not in VALID_UNITS:
                msg = f"invalid unit '{unit}' (allowed: {', '.join(sorted(VALID_UNITS))})"
                report.invalid_units.append((row_num, msg))
                reasons.append(msg)

            if category:
                report.categories_found[category] += 1
            if brand:
                report.brands_found[brand] += 1
            supplier_val = _clean_opt(row.get("supplier") or row.get("supplier_name"))
            if supplier_val:
                report.suppliers_found[supplier_val] += 1
            if raw_type:
                report.vehicle_types_found[raw_type] += 1
            if raw_compat:
                report.compat_values_found.append(raw_compat)
                report.ambiguous_compat_rows += 1

            if reasons:
                report.skipped_rows.append((row_num, "; ".join(reasons)))
                continue

            report.valid_rows.append(
                ValidPartRow(
                    row_number=row_num,
                    part_name=part_name,
                    part_number=part_number,
                    brand=brand,
                    category=category,
                    quantity=qty,  # type: ignore[arg-type]
                    minimum_stock=min_stock,  # type: ignore[arg-type]
                    rack_location=rack_location,
                    purchase_price=purchase_price,  # type: ignore[arg-type]
                    selling_price=selling_price,  # type: ignore[arg-type]
                    unit=unit,
                    notes=notes,
                    raw_type=raw_type,
                    raw_compatible_vehicle=raw_compat,
                )
            )

    return report


def check_db_state(report: AuditReport) -> Optional[Dict[str, object]]:
    """Read-only database existence check using existing app configuration."""
    try:
        from sqlalchemy import func, select
        from app.database import SessionLocal
        from app.models import Category, Part, PartCompatibility, Supplier, Vehicle
    except Exception as exc:
        print(f"DB check: NOT RUN (import failed: {type(exc).__name__})")
        return None

    try:
        db = SessionLocal()
        try:
            existing_cats = {
                name.strip().lower()
                for name in db.execute(select(Category.name)).scalars().all()
            }
            existing_part_nums = {
                num.strip().lower()
                for num in db.execute(select(Part.part_number)).scalars().all()
            }
            counts = {
                "categories": db.execute(select(func.count(Category.id))).scalar_one(),
                "suppliers": db.execute(select(func.count(Supplier.id))).scalar_one(),
                "vehicles": db.execute(select(func.count(Vehicle.id))).scalar_one(),
                "parts": db.execute(select(func.count(Part.id))).scalar_one(),
                "part_compatibility": db.execute(
                    select(func.count()).select_from(PartCompatibility)
                ).scalar_one(),
            }
        finally:
            db.close()
    except Exception as exc:
        print(f"DB check: NOT RUN (connection/query failed: {type(exc).__name__})")
        return None

    csv_cats = {r.category.strip().lower() for r in report.valid_rows}
    cats_to_create = sorted(csv_cats - existing_cats)
    cats_to_reuse = sorted(csv_cats & existing_cats)

    parts_to_create = [
        r for r in report.valid_rows if r.part_number.strip().lower() not in existing_part_nums
    ]
    parts_existing = [
        r for r in report.valid_rows if r.part_number.strip().lower() in existing_part_nums
    ]

    return {
        "counts": counts,
        "categories_to_create": len(cats_to_create),
        "categories_to_reuse": len(cats_to_reuse),
        "suppliers_to_create": 0,
        "suppliers_to_reuse": 0,
        "vehicles_to_create": 0,
        "vehicles_to_reuse": 0,
        "parts_to_create": len(parts_to_create),
        "parts_already_existing": len(parts_existing),
        "compatibility_links_planned": 0,
        "compatibility_rows_needing_manual_mapping": report.ambiguous_compat_rows,
    }



def _seed_notes(row, catalog_only: bool = False) -> str:
    prefix = (
        "Catalog entry — verify before use."
        if catalog_only
        else "Sample seed data - verify fitment and price."
    )
    parts = [prefix]
    if row.raw_type:
        parts.append(f"Vehicle type: {row.raw_type}.")
    if row.raw_compatible_vehicle:
        parts.append(
            "Compatible vehicle (unverified, manual mapping pending): "
            f"{row.raw_compatible_vehicle}."
        )
    if row.notes and row.notes not in parts[0]:
        parts.append(row.notes)
    return " ".join(parts)


def apply_import(
    report: AuditReport,
    *,
    catalog_only: bool = False,
    db=None,
) -> tuple[int, int, int]:
    """Idempotent import (--apply only). Never overwrites existing parts or deletes rows."""
    from decimal import Decimal
    from sqlalchemy import select
    from app.database import SessionLocal
    from app.models import Category, Part

    owns_session = db is None
    if owns_session:
        db = SessionLocal()
    created_cats = 0
    created_parts = 0
    skipped_existing = 0
    try:
        cat_cache: Dict[str, Category] = {
            c.name.strip().lower(): c
            for c in db.execute(select(Category)).scalars().all()
        }
        existing_part_nums = {
            num.strip().lower()
            for num in db.execute(select(Part.part_number)).scalars().all()
        }

        for row in report.valid_rows:
            cat_key = row.category.strip().lower()
            category = cat_cache.get(cat_key)
            if category is None:
                category = Category(name=row.category)
                db.add(category)
                db.flush()
                cat_cache[cat_key] = category
                created_cats += 1

            part_key = row.part_number.strip().lower()
            if part_key in existing_part_nums:
                skipped_existing += 1
                continue

            db.add(
                Part(
                    part_name=row.part_name,
                    part_number=row.part_number,
                    brand=row.brand,
                    category_id=category.id,
                    supplier_id=None,
                    supplier_part_number=None,
                    quantity=0 if catalog_only else row.quantity,
                    minimum_stock=0 if catalog_only else row.minimum_stock,
                    unit=row.unit,
                    rack_location=None if catalog_only else row.rack_location,
                    purchase_price=Decimal("0.00") if catalog_only else row.purchase_price,
                    selling_price=Decimal("0.00") if catalog_only else row.selling_price,
                    notes=_seed_notes(row, catalog_only=catalog_only),
                    is_active=True,
                )
            )
            existing_part_nums.add(part_key)
            created_parts += 1

        db.commit()
        print(
            f"APPLY complete ({'catalog-only' if catalog_only else 'sample'}): "
            f"categories_created={created_cats}, "
            f"parts_created={created_parts}, existing_parts_untouched={skipped_existing}"
        )
        return created_cats, created_parts, skipped_existing
    except Exception as exc:
        db.rollback()
        print(f"APPLY failed and rolled back: {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)
    finally:
        if owns_session:
            db.close()


def print_report(csv_path: Path, report: AuditReport, db_plan: Optional[Dict[str, object]], mode: str) -> None:
    print(f"=== Galaxy AutoParts Catalog Seed Audit ({mode}) ===")
    print(f"CSV file: {csv_path}")
    print(f"CSV headers ({len(report.headers)}): {report.headers}")
    print(f"Total CSV data rows: {report.row_count}")
    print(f"Unique part numbers: {len(report.unique_part_numbers)}")
    print(f"Duplicate part numbers: {len(report.duplicate_part_numbers)}")
    print(f"Missing required values: {len(report.missing_required)}")
    print(f"Invalid numeric values: {len(report.invalid_numeric)}")
    print(f"Invalid units: {len(report.invalid_units)}")
    print(f"Excluded TEST rows: {len(report.excluded_test_rows)}")
    print(f"Valid rows eligible for import: {len(report.valid_rows)}")
    print(f"Rows skipped: {len(report.skipped_rows)}")
    for row_num, reason in report.skipped_rows:
        print(f"  - row {row_num}: {reason}")

    print("\n--- Categories found ---")
    for name, count in sorted(report.categories_found.items()):
        print(f"  - {name}: {count}")

    print("\n--- Brands found ---")
    for name, count in sorted(report.brands_found.items()):
        print(f"  - {name}: {count}")

    print("\n--- Suppliers found ---")
    if report.suppliers_found:
        for name, count in sorted(report.suppliers_found.items()):
            print(f"  - {name}: {count}")
    else:
        print("  (none - CSV has no supplier column)")

    print("\n--- Vehicle 'type' values found (unmapped) ---")
    for name, count in sorted(report.vehicle_types_found.items()):
        print(f"  - {name}: {count}")

    print(f"\n--- Compatibility values found ({len(report.compat_values_found)} rows, all ambiguous/free-text) ---")
    unique_compat = sorted(set(report.compat_values_found))
    print(f"Unique free-text compatibility strings: {len(unique_compat)}")
    print("Sample examples (marked for manual mapping):")
    for sample in unique_compat[:8]:
        print(f"  - {sample}")

    print("\n--- Explicit field mapping ---")
    for csv_col, dest in FIELD_MAPPING.items():
        print(f"  {csv_col:20s} -> {dest}")
    print("\n--- DB fields absent from CSV ---")
    for db_col, note in MISSING_DB_FIELDS.items():
        print(f"  {db_col:28s} -> {note}")

    if db_plan is not None:
        print("\n--- Current DB counts (read-only) ---")
        for table, cnt in db_plan["counts"].items():  # type: ignore[union-attr]
            print(f"  {table}: {cnt}")
        print("\n--- Dry-run planned counts ---")
        print(f"  categories_to_create: {db_plan['categories_to_create']}")
        print(f"  categories_to_reuse: {db_plan['categories_to_reuse']}")
        print(f"  suppliers_to_create: {db_plan['suppliers_to_create']}")
        print(f"  suppliers_to_reuse: {db_plan['suppliers_to_reuse']}")
        print(f"  vehicles_to_create: {db_plan['vehicles_to_create']} (no guessed vehicles)")
        print(f"  vehicles_to_reuse: {db_plan['vehicles_to_reuse']}")
        print(f"  parts_to_create: {db_plan['parts_to_create']}")
        print(f"  parts_already_existing: {db_plan['parts_already_existing']}")
        print(f"  compatibility_links_planned: {db_plan['compatibility_links_planned']}")
        print(
            "  compatibility_rows_needing_manual_mapping: "
            f"{db_plan['compatibility_rows_needing_manual_mapping']}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Audit and dry-run import of the sample catalog CSV."
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=DEFAULT_CSV_PATH,
        help="Path to catalog CSV (default: backend/data/catalog_seed.csv)",
    )
    parser.add_argument(
        "--catalog-only",
        action="store_true",
        help=(
            "Zero out quantity, minimum_stock, purchase_price, selling_price and "
            "clear rack_location/supplier for newly created parts (for production catalog setup)."
        ),
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute idempotent import into PostgreSQL (default: dry-run only).",
    )
    args = parser.parse_args()

    csv_path = args.csv.resolve()
    if not csv_path.exists():
        print(f"CSV file not found: {csv_path}", file=sys.stderr)
        sys.exit(1)

    report = audit_csv(csv_path)
    db_plan = check_db_state(report)
    if args.catalog_only:
        mode = "CATALOG-ONLY APPLY" if args.apply else "CATALOG-ONLY DRY-RUN"
    else:
        mode = "APPLY" if args.apply else "DRY-RUN"
    print_report(csv_path, report, db_plan, mode)
    if args.catalog_only:
        print(
            "\nCatalog-only policy: new parts get quantity=0, minimum_stock=0, "
            "purchase_price=0.00, selling_price=0.00, supplier_id=NULL, "
            "supplier_part_number=NULL, rack_location=NULL, is_active=true."
        )

    if args.apply:
        apply_import(report, catalog_only=args.catalog_only)
    else:
        print("\nDRY-RUN complete. No database rows were inserted, updated, or deleted.")


if __name__ == "__main__":
    main()
