#!/usr/bin/env python3
"""Safe, batched, idempotent importer for the large Indian bike-parts catalog (.csv.gz).

Expected exact headers:
  Part Name, Part Number, Brand, Part Type, Category, Compatibility

Usage (from project root or backend/):
  backend/.venv/bin/python backend/scripts/import_catalog.py           # dry-run
  backend/.venv/bin/python backend/scripts/import_catalog.py --apply   # write changes
"""

from __future__ import annotations

import argparse
import csv
import gzip
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Category, Part

DEFAULT_CATALOG_PATH = BACKEND_DIR / "data" / "indian_bike_parts_catalog.csv.gz"
CATALOG_SOURCE = "indianbikesspares"
EXPECTED_HEADERS = [
    "Part Name",
    "Part Number",
    "Brand",
    "Part Type",
    "Category",
    "Compatibility",
]
_JUNK_CATEGORY_TOKENS = {"", "-", "--", "n/a", "na", "none", "null", "unknown"}


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


def normalize_category_path(raw: str | None) -> str:
    """Normalize category paths containing '>'.

    Splits on '>', trims each segment, removes empty or junk placeholder segments,
    and rejoins with ' > '. Falls back to 'Uncategorized' when nothing valid remains.
    """
    if not raw:
        return "Uncategorized"
    segments = [
        seg.strip()
        for seg in raw.split(">")
        if seg.strip() and seg.strip().lower() not in _JUNK_CATEGORY_TOKENS
    ]
    if not segments:
        return "Uncategorized"
    return " > ".join(segments)


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


def load_catalog_rows(csv_gz_path: Path) -> tuple[list[dict[str, str | None]], dict[str, int], list[tuple[int, str]]]:
    """Read and validate .csv.gz catalog rows without writing to the database."""
    if not csv_gz_path.is_file():
        raise FileNotFoundError(f"Catalog file not found: {csv_gz_path}")

    rows: list[dict[str, str | None]] = []
    skipped: list[tuple[int, str]] = []
    part_num_counts: Counter[str] = Counter()
    stats = {
        "total_rows": 0,
        "blank_part_numbers": 0,
        "blank_brands": 0,
        "blank_part_types": 0,
        "blank_categories": 0,
        "blank_compatibilities": 0,
    }

    with gzip.open(csv_gz_path, "rt", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        headers = [h.strip() for h in (reader.fieldnames or [])]
        if headers != EXPECTED_HEADERS:
            raise ValueError(
                f"Invalid headers: expected {EXPECTED_HEADERS}, got {headers}"
            )

        for idx, raw in enumerate(reader, start=1):
            stats["total_rows"] += 1
            part_name = _clean_text(raw.get("Part Name"))
            if not part_name:
                skipped.append((idx, "blank Part Name"))
                continue

            part_number = _clean_text(raw.get("Part Number"))
            brand = _clean_text(raw.get("Brand"))
            part_type = _clean_text(raw.get("Part Type"))
            raw_category = _clean_text(raw.get("Category"))
            compatibility = _clean_text(raw.get("Compatibility"))

            if part_number is None:
                stats["blank_part_numbers"] += 1
            else:
                part_num_counts[_norm(part_number)] += 1
            if brand is None:
                stats["blank_brands"] += 1
            if part_type is None:
                stats["blank_part_types"] += 1
            if raw_category is None:
                stats["blank_categories"] += 1
            if compatibility is None:
                stats["blank_compatibilities"] += 1

            rows.append(
                {
                    "row_number": str(idx),
                    "source_key": f"{CATALOG_SOURCE}:{idx}",
                    "part_name": part_name,
                    "part_number": part_number,
                    "brand": brand,
                    "part_type": part_type,
                    "category": normalize_category_path(raw_category),
                    "compatibility_text": compatibility,
                }
            )

    stats["duplicate_part_number_extra_rows"] = sum(
        cnt - 1 for cnt in part_num_counts.values() if cnt > 1
    )
    stats["distinct_non_blank_part_numbers"] = len(part_num_counts)
    stats["skipped_rows"] = len(skipped)
    return rows, stats, skipped


def import_catalog(
    db: Session,
    csv_gz_path: Path,
    *,
    apply: bool = False,
    batch_size: int = 2000,
) -> dict[str, object]:
    """Run dry-run or batched idempotent catalog import/merge against db."""
    rows, stats, skipped = load_catalog_rows(csv_gz_path)

    existing_cats: dict[str, Category] = {
        _norm(c.name): c for c in db.execute(select(Category)).scalars().all()
    }
    needed_cat_keys: dict[str, str] = {}
    for row in rows:
        cat_name = str(row["category"])
        needed_cat_keys.setdefault(_norm(cat_name), cat_name)

    cats_to_create = [
        name for key, name in sorted(needed_cat_keys.items()) if key not in existing_cats
    ]

    # Preload existing parts for fast, deterministic in-memory matching
    existing_parts = db.execute(select(Part)).scalars().all()
    by_source_key: dict[str, Part] = {}
    by_part_number: dict[str, list[Part]] = defaultdict(list)
    by_strong_combo: dict[tuple[str, str, str], list[Part]] = defaultdict(list)

    for part in existing_parts:
        if part.source_key:
            by_source_key[part.source_key] = part
        if part.part_number:
            by_part_number[_norm(part.part_number)].append(part)
        if part.part_name and part.brand and part.compatibility_text:
            by_strong_combo[
                (_norm(part.part_name), _norm(part.brand), _norm(part.compatibility_text))
            ].append(part)

    matched_existing_ids: set[int] = set()
    matched_replaced = 0
    matched_unchanged = 0
    new_to_add = 0
    ambiguous_matches = 0
    pending_writes = 0

    if apply and cats_to_create:
        for cat_name in cats_to_create:
            cat = Category(name=cat_name)
            db.add(cat)
            existing_cats[_norm(cat_name)] = cat
        db.flush()

    for row in rows:
        source_key = str(row["source_key"])
        part_name = str(row["part_name"])
        part_number = row["part_number"]
        brand = row["brand"]
        part_type = row["part_type"]
        cat_name = str(row["category"])
        compatibility_text = row["compatibility_text"]

        matched: Part | None = None
        is_ambiguous = False

        # 1. Exact source_key from previous import
        if source_key in by_source_key:
            matched = by_source_key[source_key]

        # 2. Normalized non-blank part_number + compatible brand or part_name
        if matched is None and part_number:
            candidates = [
                p
                for p in by_part_number.get(_norm(part_number), [])
                if p.id not in matched_existing_ids
            ]
            if candidates:
                narrowed = [
                    p
                    for p in candidates
                    if (brand and p.brand and _norm(p.brand) == _norm(brand))
                    or _norm(p.part_name) == _norm(part_name)
                ]
                if len(narrowed) == 1:
                    matched = narrowed[0]
                elif len(narrowed) > 1 or len(candidates) > 1:
                    is_ambiguous = True

        # 3. Strong combo fallback: normalized (part_name, brand, compatibility_text)
        if matched is None and not is_ambiguous and part_name and brand and compatibility_text:
            combo_key = (_norm(part_name), _norm(brand), _norm(compatibility_text))
            combo_candidates = [
                p for p in by_strong_combo.get(combo_key, []) if p.id not in matched_existing_ids
            ]
            if len(combo_candidates) == 1:
                matched = combo_candidates[0]
            elif len(combo_candidates) > 1:
                is_ambiguous = True

        if matched is not None:
            matched_existing_ids.add(matched.id)
            target_cat = existing_cats.get(_norm(cat_name))
            changed = (
                matched.part_name != part_name
                or matched.part_number != part_number
                or matched.brand != brand
                or matched.part_type != part_type
                or matched.compatibility_text != compatibility_text
                or matched.source != CATALOG_SOURCE
                or matched.source_key != source_key
                or (target_cat is not None and matched.category_id != target_cat.id)
            )
            if changed:
                matched_replaced += 1
                if apply and target_cat is not None:
                    # Update catalog fields ONLY; preserve shop/inventory fields.
                    matched.part_name = part_name
                    matched.part_number = part_number
                    matched.brand = brand
                    matched.part_type = part_type
                    matched.category_id = target_cat.id
                    matched.compatibility_text = compatibility_text
                    matched.source = CATALOG_SOURCE
                    matched.source_key = source_key
                    pending_writes += 1
            else:
                matched_unchanged += 1
        else:
            if is_ambiguous:
                ambiguous_matches += 1
            new_to_add += 1
            if apply:
                db.add(
                    Part(
                        part_name=part_name,
                        part_number=part_number,
                        brand=brand,
                        part_type=part_type,
                        category_id=existing_cats[_norm(cat_name)].id,
                        compatibility_text=compatibility_text,
                        source=CATALOG_SOURCE,
                        source_key=source_key,
                        supplier_id=None,
                        supplier_part_number=None,
                        quantity=0,
                        minimum_stock=0,
                        unit="piece",
                        rack_location=None,
                        purchase_price=Decimal("0.00"),
                        selling_price=Decimal("0.00"),
                        is_active=True,
                    )
                )
                pending_writes += 1

        if apply and pending_writes >= batch_size:
            db.flush()
            pending_writes = 0

    if apply:
        db.commit()

    unmatched_old_kept = len(existing_parts) - len(matched_existing_ids)
    expected_final_total = unmatched_old_kept + len(matched_existing_ids) + new_to_add

    return {
        "mode": "APPLY" if apply else "DRY-RUN",
        "stats": stats,
        "skipped": skipped,
        "categories_to_create": len(cats_to_create),
        "categories_to_reuse": len(needed_cat_keys) - len(cats_to_create),
        "existing_parts_before": len(existing_parts),
        "matched_replaced": matched_replaced,
        "matched_unchanged": matched_unchanged,
        "new_catalog_parts": new_to_add,
        "unmatched_old_kept": unmatched_old_kept,
        "ambiguous_matches": ambiguous_matches,
        "expected_final_total": expected_final_total,
    }


def print_summary(result: dict[str, object], csv_path: Path) -> None:
    stats = result["stats"]  # type: ignore[assignment]
    print(f"=== Indian Bike Parts Catalog Import ({result['mode']}) ===")
    print(f"File: {csv_path}")
    print(f"Total rows: {stats['total_rows']}")
    print(f"Skipped rows: {stats['skipped_rows']}")
    print(f"Distinct non-blank part numbers: {stats['distinct_non_blank_part_numbers']}")
    print(f"Blank part numbers: {stats['blank_part_numbers']}")
    print(f"Duplicate part number extra rows: {stats['duplicate_part_number_extra_rows']}")
    print(f"Blank brands: {stats['blank_brands']}")
    print(f"Blank part types: {stats['blank_part_types']}")
    print(f"Blank categories: {stats['blank_categories']}")
    print(f"Blank compatibilities: {stats['blank_compatibilities']}")
    print(f"Categories to create: {result['categories_to_create']}")
    print(f"Categories to reuse: {result['categories_to_reuse']}")
    print(f"Existing parts before: {result['existing_parts_before']}")
    print(f"Matched / replaced existing parts: {result['matched_replaced']}")
    print(f"Matched / already up to date: {result['matched_unchanged']}")
    print(f"New catalog parts to add: {result['new_catalog_parts']}")
    print(f"Unmatched old parts kept: {result['unmatched_old_kept']}")
    print(f"Ambiguous matches (not merged): {result['ambiguous_matches']}")
    print(f"Expected final Total Parts: {result['expected_final_total']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Dry-run or apply import of indian_bike_parts_catalog.csv.gz."
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=DEFAULT_CATALOG_PATH,
        help="Path to .csv.gz catalog file.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write changes to PostgreSQL (default: dry-run only).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=2000,
        help="Flush batch size when applying (default: 2000).",
    )
    args = parser.parse_args(argv)

    csv_path = args.csv.resolve()
    if not csv_path.is_file():
        print(f"Error: catalog file not found: {csv_path}", file=sys.stderr)
        return 1

    from app.database import SessionLocal

    db = SessionLocal()
    try:
        result = import_catalog(
            db, csv_path, apply=args.apply, batch_size=max(100, args.batch_size)
        )
        print_summary(result, csv_path)
        if not args.apply:
            print("DRY-RUN complete. No database rows were modified.")
        return 0
    except Exception as exc:
        db.rollback()
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
