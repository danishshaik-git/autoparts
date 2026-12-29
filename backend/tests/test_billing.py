"""Automated tests for Task V4 shop billing, stock deduction, permissions, and voiding.

NO GST / NO tax fields — simple shop bill only.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select

from app.models import Bill, Part, StockMovement


def _make_part(db_session, category, *, name="TEST Clutch Plate", number="TST-CLT-001", qty=6, min_stock=4, buy="100.00", sell="200.00"):
    part = Part(
        part_name=name,
        part_number=number,
        brand="TestBrand",
        category_id=category.id,
        quantity=qty,
        minimum_stock=min_stock,
        unit="set",
        purchase_price=Decimal(buy),
        selling_price=Decimal(sell),
        is_active=True,
    )
    db_session.add(part)
    db_session.commit()
    db_session.refresh(part)
    return part


def test_billing_variable_price_discounts_rounding_and_no_gst(owner_client, db_session, sample_category):
    p1 = _make_part(db_session, sample_category, name="Brake Pad Set", number="BP-01", qty=10, sell="180.00")
    p2 = _make_part(db_session, sample_category, name="Spark Plug", number="SP-02", qty=10, sell="100.00")

    payload = {
        "customer_name": "Ramesh",
        "customer_phone": "9876543210",
        "vehicle_number": "TS09AB1234",
        "overall_discount_type": "percent",
        "overall_discount_value": "5",
        "round_off_enabled": True,
        "payment_mode": "upi",
        "items": [
            {
                "part_id": p1.id,
                "quantity": 2,
                "unit_price": "155.50",  # variable price != MRP 180
                "discount_type": "percent",
                "discount_value": "10",  # 10% of 311.00 = 31.10 -> 279.90
            },
            {
                "part_id": p2.id,
                "quantity": 1,
                "unit_price": "95.00",
                "discount_type": "amount",
                "discount_value": "5.00",  # 95.00 - 5.00 = 90.00
            },
        ],
    }

    resp = owner_client.post("/api/bills", json=payload)
    assert resp.status_code == 201, resp.text
    bill = resp.json()

    # Check exact Decimal math
    assert Decimal(bill["subtotal"]) == Decimal("406.00")  # 311.00 + 95.00
    assert Decimal(bill["item_discount_total"]) == Decimal("36.10")  # 31.10 + 5.00
    # After item discount: 369.90; 5% overall = 18.495 -> ROUND_HALF_UP 18.50
    assert Decimal(bill["overall_discount_amount"]) == Decimal("18.50")
    assert Decimal(bill["total_discount"]) == Decimal("54.60")
    # Net before round: 369.90 - 18.50 = 351.40 -> rounded = 351.00, round_off = -0.40
    assert Decimal(bill["round_off_amount"]) == Decimal("-0.40")
    assert Decimal(bill["grand_total"]) == Decimal("351.00")
    assert Decimal(bill["amount_paid"]) == Decimal("351.00")
    assert Decimal(bill["balance_due"]) == Decimal("0.00")

    # No GST / tax fields anywhere
    text_lower = str(bill).lower()
    for forbidden in ("gstin", "cgst", "sgst", "igst", "hsn", "tax_amount", "purchase_price", "profit"):
        assert forbidden not in text_lower

    # Master selling price untouched
    db_session.refresh(p1)
    assert p1.selling_price == Decimal("180.00")


def test_billing_validation_rejects_bad_qty_price_and_discounts(owner_client, db_session, sample_category):
    p = _make_part(db_session, sample_category, qty=5, sell="100.00")

    # qty <= 0
    r = owner_client.post("/api/bills", json={"items": [{"part_id": p.id, "quantity": 0, "unit_price": "100"}]})
    assert r.status_code == 422

    # negative price
    r = owner_client.post("/api/bills", json={"items": [{"part_id": p.id, "quantity": 1, "unit_price": "-1"}]})
    assert r.status_code == 422

    # line discount amount > gross
    r = owner_client.post(
        "/api/bills",
        json={"items": [{"part_id": p.id, "quantity": 1, "unit_price": "100", "discount_type": "amount", "discount_value": "150"}]},
    )
    assert r.status_code == 422

    # line discount percent > 100
    r = owner_client.post(
        "/api/bills",
        json={"items": [{"part_id": p.id, "quantity": 1, "unit_price": "100", "discount_type": "percent", "discount_value": "101"}]},
    )
    assert r.status_code == 422

    # overall discount amount > subtotal after item discounts
    r = owner_client.post(
        "/api/bills",
        json={
            "overall_discount_type": "amount",
            "overall_discount_value": "200",
            "items": [{"part_id": p.id, "quantity": 1, "unit_price": "100"}],
        },
    )
    assert r.status_code == 422


def test_finalize_deducts_stock_links_movement_is_idempotent_and_sequential(
    owner_client, db_session, sample_category
):
    # Matches Danish's example: stock 6, sell 2 -> stock 4 (reaches minimum_stock 4)
    p = _make_part(db_session, sample_category, name="Chain Kit", number="CK-01", qty=6, min_stock=4, sell="500.00")

    b1 = owner_client.post(
        "/api/bills",
        json={
            "customer_name": "Suresh",
            "items": [{"part_id": p.id, "quantity": 2, "unit_price": "480.00"}],
        },
    ).json()
    assert b1["status"] == "draft"
    assert b1["bill_number"] is None

    # Draft does not deduct stock
    db_session.refresh(p)
    assert p.quantity == 6

    fin1 = owner_client.post(f"/api/bills/{b1['id']}/finalize")
    assert fin1.status_code == 200, fin1.text
    f1 = fin1.json()
    year = datetime.now(timezone.utc).year
    assert f1["status"] == "finalized"
    assert f1["bill_number"] == f"GA-{year}-0001"

    db_session.refresh(p)
    assert p.quantity == 4

    # Movement linked to bill
    movs = db_session.execute(select(StockMovement).where(StockMovement.bill_id == b1["id"])).scalars().all()
    assert len(movs) == 1
    assert movs[0].movement_type == "sale"
    assert movs[0].quantity_change == -2

    # Duplicate finalize is idempotent
    fin1_again = owner_client.post(f"/api/bills/{b1['id']}/finalize")
    assert fin1_again.status_code == 200
    assert fin1_again.json()["bill_number"] == f1["bill_number"]
    db_session.refresh(p)
    assert p.quantity == 4

    # Second bill gets next sequential number
    b2 = owner_client.post(
        "/api/bills",
        json={"items": [{"part_id": p.id, "quantity": 1, "unit_price": "500.00"}]},
    ).json()
    f2 = owner_client.post(f"/api/bills/{b2['id']}/finalize").json()
    assert f2["bill_number"] == f"GA-{year}-0002"
    db_session.refresh(p)
    assert p.quantity == 3


def test_oversell_blocked_including_duplicate_lines(owner_client, db_session, sample_category):
    p = _make_part(db_session, sample_category, name="Oil Filter", number="OF-01", qty=3, sell="120.00")

    b = owner_client.post(
        "/api/bills",
        json={
            "items": [
                {"part_id": p.id, "quantity": 2, "unit_price": "120.00"},
                {"part_id": p.id, "quantity": 2, "unit_price": "120.00"},
            ]
        },
    ).json()

    resp = owner_client.post(f"/api/bills/{b['id']}/finalize")
    assert resp.status_code == 409
    assert "Insufficient stock" in resp.json()["detail"]

    db_session.refresh(p)
    assert p.quantity == 3


def test_owner_can_update_master_selling_price_and_snapshots_stay_immutable(
    owner_client, db_session, sample_category
):
    p = _make_part(db_session, sample_category, name="Original Name", number="ORIG-01", qty=10, sell="200.00")

    b = owner_client.post(
        "/api/bills",
        json={
            "items": [
                {
                    "part_id": p.id,
                    "quantity": 1,
                    "unit_price": "240.00",
                    "update_part_selling_price": True,
                }
            ]
        },
    ).json()
    f = owner_client.post(f"/api/bills/{b['id']}/finalize").json()
    assert f["status"] == "finalized"

    db_session.refresh(p)
    assert p.selling_price == Decimal("240.00")

    # Later mutate part master name/number/price
    p.part_name = "Renamed Part"
    p.part_number = "NEW-99"
    p.selling_price = Decimal("999.00")
    db_session.commit()

    # Old bill snapshot remains immutable
    reprint = owner_client.get(f"/api/bills/{b['id']}").json()
    item = reprint["items"][0]
    assert item["part_name_snapshot"] == "Original Name"
    assert item["part_number_snapshot"] == "ORIG-01"
    assert Decimal(item["mrp_price"]) == Decimal("200.00")
    assert Decimal(item["unit_price"]) == Decimal("240.00")


def test_void_bill_restores_stock_and_excludes_from_sales_summary(
    owner_client, db_session, sample_category
):
    p = _make_part(db_session, sample_category, name="Air Filter", number="AF-01", qty=5, sell="150.00")

    b = owner_client.post(
        "/api/bills",
        json={"items": [{"part_id": p.id, "quantity": 2, "unit_price": "150.00"}]},
    ).json()
    owner_client.post(f"/api/bills/{b['id']}/finalize")
    db_session.refresh(p)
    assert p.quantity == 3

    # Void requires non-empty reason
    assert owner_client.post(f"/api/bills/{b['id']}/void", json={"reason": "   "}).status_code == 422

    v = owner_client.post(f"/api/bills/{b['id']}/void", json={"reason": "Customer cancelled"})
    assert v.status_code == 200
    assert v.json()["status"] == "void"
    assert v.json()["void_reason"] == "Customer cancelled"

    db_session.refresh(p)
    assert p.quantity == 5

    # Return movement created
    movs = db_session.execute(
        select(StockMovement).where(StockMovement.bill_id == b["id"], StockMovement.movement_type == "return")
    ).scalars().all()
    assert len(movs) == 1
    assert movs[0].quantity_change == 2

    # Voided bill excluded from sales summary
    summary = owner_client.get("/api/sales/summary?period=today").json()
    assert summary["bill_count"] == 0
    assert Decimal(summary["total_sales"]) == Decimal("0.00")


def test_staff_permissions_scoping_and_owner_sales_summary(
    owner_client, staff_client, db_session, sample_category
):
    p = _make_part(db_session, sample_category, name="Mirror Left", number="MIR-L", qty=10, buy="90.00", sell="160.00")

    # Staff cannot update shop settings
    assert staff_client.put("/api/shop-settings", json={"shop_name": "Hacked"}).status_code == 403

    # Staff cannot overwrite master selling price
    r_overwrite = staff_client.post(
        "/api/bills",
        json={"items": [{"part_id": p.id, "quantity": 1, "unit_price": "150.00", "update_part_selling_price": True}]},
    )
    assert r_overwrite.status_code == 403

    # Owner updates shop settings
    s_resp = owner_client.put(
        "/api/shop-settings",
        json={
            "shop_name": "Galaxy AutoParts Test Shop",
            "address": "Hyderabad",
            "phone": "9999999999",
            "footer_note": "Visit again!",
        },
    )
    assert s_resp.status_code == 200

    # Staff creates and finalizes credit bill
    sb = staff_client.post(
        "/api/bills",
        json={
            "customer_name": "Kiran",
            "customer_phone": "9111122222",
            "payment_mode": "credit",
            "amount_paid": "50.00",
            "items": [{"part_id": p.id, "quantity": 2, "unit_price": "150.00"}],
        },
    ).json()
    sf = staff_client.post(f"/api/bills/{sb['id']}/finalize").json()
    assert Decimal(sf["grand_total"]) == Decimal("300.00")
    assert Decimal(sf["balance_due"]) == Decimal("250.00")
    assert "purchase_price" not in str(sf).lower()

    # Owner creates separate bill
    ob = owner_client.post(
        "/api/bills",
        json={"items": [{"part_id": p.id, "quantity": 1, "unit_price": "160.00"}]},
    ).json()
    owner_client.post(f"/api/bills/{ob['id']}/finalize")

    # Staff cannot see owner's bill, cannot void, cannot access sales summary
    staff_list = staff_client.get("/api/bills").json()
    assert staff_list["total"] == 1
    assert staff_list["items"][0]["id"] == sb["id"]
    assert staff_client.get(f"/api/bills/{ob['id']}").status_code == 403
    assert staff_client.post(f"/api/bills/{sb['id']}/void", json={"reason": "no"}).status_code == 403
    assert staff_client.get("/api/sales/summary").status_code == 403

    # Owner searches by part number snapshot and sees all
    search_resp = owner_client.get("/api/bills?search=MIR-L").json()
    assert search_resp["total"] == 2

    # Owner sales summary shows both bills + credit pending + top parts + staff breakdown
    summary = owner_client.get("/api/sales/summary?period=today").json()
    assert summary["bill_count"] == 2
    assert Decimal(summary["total_sales"]) == Decimal("460.00")
    assert Decimal(summary["total_collected"]) == Decimal("210.00")
    assert Decimal(summary["total_balance_due"]) == Decimal("250.00")
    assert len(summary["credit_pending_bills"]) == 1
    assert summary["top_parts"][0]["part_number"] == "MIR-L"
    assert summary["top_parts"][0]["quantity_sold"] == 3
    assert len(summary["staff_breakdown"]) == 2


def test_owner_sales_summary_includes_staff_bill_in_asia_kolkata_business_date(
    owner_client, staff_client, db_session, sample_category
):
    """Regression: staff bill finalized at 22:32 IST / 01:00 IST counts in owner Today/Week/Month/All."""
    from zoneinfo import ZoneInfo

    ist = ZoneInfo("Asia/Kolkata")
    p = _make_part(db_session, sample_category, name="Headlight Bulb", number="HLB-01", qty=10, sell="180.00")

    sb = staff_client.post(
        "/api/bills",
        json={
            "payment_mode": "cash",
            "items": [
                {
                    "part_id": p.id,
                    "quantity": 1,
                    "unit_price": "180.00",
                    "discount_type": "percent",
                    "discount_value": "17",
                }
            ],
        },
    ).json()
    sf = staff_client.post(f"/api/bills/{sb['id']}/finalize").json()
    assert sf["status"] == "finalized"
    assert Decimal(sf["grand_total"]) == Decimal("149.40")

    # Simulate bill finalized at 01:00 AM IST today (previous calendar date in UTC!)
    today_ist = datetime.now(ist).date()
    early_morning_ist_as_utc = datetime(
        today_ist.year, today_ist.month, today_ist.day, 1, 0, 0, tzinfo=ist
    ).astimezone(timezone.utc)
    bill_row = db_session.execute(select(Bill).where(Bill.id == sb["id"])).scalar_one()
    bill_row.finalized_at = early_morning_ist_as_utc
    db_session.commit()

    for period in ("today", "week", "month", "all"):
        res = owner_client.get(f"/api/sales/summary?period={period}")
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["bill_count"] == 1, f"expected 1 bill in period={period}, got {data}"
        assert Decimal(data["total_sales"]) == Decimal("149.40")
        assert data["staff_breakdown"][0]["username"] == "test_staff"

