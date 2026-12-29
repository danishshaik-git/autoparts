"""Automated backend tests for auth, roles, stock movements, summary maths, and conflicts."""

from decimal import Decimal

import pytest

from tests.conftest import DUMMY_OWNER_PASSWORD, DUMMY_STAFF_PASSWORD


# 1. Health endpoint is public
def test_health_succeeds_without_login(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


# 2. Inventory API requires authentication
@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/categories"),
        ("GET", "/api/suppliers"),
        ("GET", "/api/vehicles"),
        ("GET", "/api/parts"),
        ("GET", "/api/inventory/summary"),
        ("POST", "/api/parts"),
    ],
)
def test_inventory_api_returns_401_without_login(client, method, path):
    resp = client.request(method, path)
    assert resp.status_code == 401


# 3. Owner login + /me
def test_owner_login_and_me_returns_owner_role(client, owner_user):
    login_resp = client.post(
        "/api/auth/login",
        json={"username": owner_user.username, "password": DUMMY_OWNER_PASSWORD},
    )
    assert login_resp.status_code == 200
    assert login_resp.json() == {"username": owner_user.username, "role": "owner"}

    me_resp = client.get("/api/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json() == {"username": owner_user.username, "role": "owner"}


# 4. Staff login + /me
def test_staff_login_and_me_returns_staff_role(client, staff_user):
    login_resp = client.post(
        "/api/auth/login",
        json={"username": staff_user.username, "password": DUMMY_STAFF_PASSWORD},
    )
    assert login_resp.status_code == 200
    assert login_resp.json() == {"username": staff_user.username, "role": "staff"}

    me_resp = client.get("/api/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json() == {"username": staff_user.username, "role": "staff"}


# 5. Wrong password / unknown username rejected generically
def test_wrong_password_and_unknown_username_rejected_generically(client, owner_user):
    wrong_pw = client.post(
        "/api/auth/login",
        json={"username": owner_user.username, "password": "DefinitelyWrongPassword!"},
    )
    unknown_user = client.post(
        "/api/auth/login",
        json={"username": "no_such_user_xyz", "password": "DefinitelyWrongPassword!"},
    )
    assert wrong_pw.status_code == 401
    assert unknown_user.status_code == 401
    assert wrong_pw.json()["detail"] == unknown_user.json()["detail"]


# 6. Staff masks purchase_price; owner sees it
def test_staff_masks_purchase_price_owner_sees_it(owner_client, staff_client, sample_part):
    owner_list = owner_client.get("/api/parts")
    assert owner_list.status_code == 200
    assert owner_list.json()["items"][0]["purchase_price"] == 100.0

    owner_detail = owner_client.get(f"/api/parts/{sample_part.id}")
    assert owner_detail.status_code == 200
    assert owner_detail.json()["purchase_price"] == 100.0

    staff_list = staff_client.get("/api/parts")
    assert staff_list.status_code == 200
    assert staff_list.json()["items"][0]["purchase_price"] is None

    staff_detail = staff_client.get(f"/api/parts/{sample_part.id}")
    assert staff_detail.status_code == 200
    assert staff_detail.json()["purchase_price"] is None


# 7. Staff summary masks estimated_reorder_cost; owner sees value
def test_staff_summary_masks_reorder_cost_owner_sees_value(
    owner_client, staff_client, sample_category
):
    create_resp = owner_client.post(
        "/api/parts",
        json={
            "part_name": "TEST Low Stock Part",
            "part_number": "TST-LOW-001",
            "category_id": sample_category.id,
            "quantity": 1,
            "minimum_stock": 3,
            "purchase_price": "50.00",
            "selling_price": "90.00",
        },
    )
    assert create_resp.status_code == 201

    # suggested_qty = max(3*2 - 1, 3) = 5; line_cost = 5 * 50.00 = 250.00
    owner_summary = owner_client.get("/api/inventory/summary")
    assert owner_summary.status_code == 200
    assert owner_summary.json()["estimated_reorder_cost"] == 250.0

    staff_summary = staff_client.get("/api/inventory/summary")
    assert staff_summary.status_code == 200
    assert staff_summary.json()["estimated_reorder_cost"] is None


# 8. Staff cannot create/update/delete categories, suppliers, or vehicles
def test_staff_cannot_write_categories_suppliers_or_vehicles(
    staff_client, sample_category, sample_supplier, sample_vehicle
):
    assert staff_client.post("/api/categories", json={"name": "Nope"}).status_code == 403
    assert (
        staff_client.patch(
            f"/api/categories/{sample_category.id}", json={"name": "Nope"}
        ).status_code
        == 403
    )
    assert staff_client.delete(f"/api/categories/{sample_category.id}").status_code == 403

    assert staff_client.post("/api/suppliers", json={"name": "Nope"}).status_code == 403
    assert (
        staff_client.patch(
            f"/api/suppliers/{sample_supplier.id}", json={"name": "Nope"}
        ).status_code
        == 403
    )
    assert staff_client.delete(f"/api/suppliers/{sample_supplier.id}").status_code == 403

    assert (
        staff_client.post(
            "/api/vehicles",
            json={"make": "Hero", "model": "Splendor", "vehicle_type": "bike"},
        ).status_code
        == 403
    )
    assert (
        staff_client.patch(
            f"/api/vehicles/{sample_vehicle.id}", json={"model": "Updated"}
        ).status_code
        == 403
    )
    assert staff_client.delete(f"/api/vehicles/{sample_vehicle.id}").status_code == 403


# 9. Staff cannot delete a part
def test_staff_cannot_delete_part(staff_client, sample_part):
    resp = staff_client.delete(f"/api/parts/{sample_part.id}")
    assert resp.status_code == 403


# 10. Staff submitting purchase_price on create/update is rejected (403)
def test_staff_submitting_purchase_price_on_part_create_and_update_is_403(
    staff_client, sample_category, sample_part
):
    create_resp = staff_client.post(
        "/api/parts",
        json={
            "part_name": "TEST Forbidden Price",
            "part_number": "TST-PRC-001",
            "category_id": sample_category.id,
            "purchase_price": "10.00",
            "selling_price": "20.00",
        },
    )
    assert create_resp.status_code == 403

    update_resp = staff_client.patch(
        f"/api/parts/{sample_part.id}",
        json={"purchase_price": "123.00"},
    )
    assert update_resp.status_code == 403


# 11. Stock movement sign rules
@pytest.mark.parametrize(
    "movement_type,quantity_change,expected_status",
    [
        ("stock_in", 3, 201),
        ("stock_in", -1, 422),
        ("stock_in", 0, 422),
        ("return", 2, 201),
        ("return", -1, 422),
        ("sale", -2, 201),
        ("sale", 1, 422),
        ("damage", -1, 201),
        ("damage", 1, 422),
        ("adjustment", 1, 201),
        ("adjustment", -1, 201),
        ("adjustment", 0, 422),
    ],
)
def test_stock_movement_sign_rules(
    owner_client, sample_part, movement_type, quantity_change, expected_status
):
    resp = owner_client.post(
        f"/api/parts/{sample_part.id}/stock-movements",
        json={"movement_type": movement_type, "quantity_change": quantity_change},
    )
    assert resp.status_code == expected_status


# 12. Oversell returns 409, quantity unchanged, no movement recorded
def test_oversell_returns_409_without_negative_quantity_or_movement(owner_client, sample_part):
    # sample_part starts at quantity 10
    resp = owner_client.post(
        f"/api/parts/{sample_part.id}/stock-movements",
        json={"movement_type": "sale", "quantity_change": -11},
    )
    assert resp.status_code == 409

    detail = owner_client.get(f"/api/parts/{sample_part.id}").json()
    assert detail["stock"]["quantity"] == 10

    history = owner_client.get(f"/api/parts/{sample_part.id}/stock-movements").json()
    assert history["total"] == 0


# 13. Summary status counts and reorder formula include quantity 0
def test_summary_status_counts_and_reorder_formula_include_zero(owner_client, sample_category):
    parts = [
        # Available: qty 10 > min 3 (not reordered)
        ("TST-SUM-AVAIL", 10, 3, "100.00"),
        # Low stock: qty 2 <= min 4 -> suggested = max(8-2, 4) = 6 -> 6 * 50 = 300
        ("TST-SUM-LOW1", 2, 4, "50.00"),
        # Low stock boundary: qty 3 == min 3 -> suggested = max(6-3, 3) = 3 -> 3 * 20 = 60
        ("TST-SUM-LOW2", 3, 3, "20.00"),
        # Out of stock: qty 0 <= min 5 -> suggested = max(10-0, 5) = 10 -> 10 * 15 = 150
        ("TST-SUM-OUT1", 0, 5, "15.00"),
    ]
    for number, qty, minimum, buy_price in parts:
        resp = owner_client.post(
            "/api/parts",
            json={
                "part_name": f"Part {number}",
                "part_number": number,
                "category_id": sample_category.id,
                "quantity": qty,
                "minimum_stock": minimum,
                "purchase_price": buy_price,
                "selling_price": "200.00",
            },
        )
        assert resp.status_code == 201

    summary = owner_client.get("/api/inventory/summary").json()
    assert summary["total_parts"] == 4
    assert summary["available"] == 1
    assert summary["low_stock"] == 2
    assert summary["out_of_stock"] == 1
    assert Decimal(str(summary["estimated_reorder_cost"])) == Decimal("510.00")


# 14. Deleting referenced category/supplier/vehicle/part returns 409
def test_deleting_referenced_category_supplier_vehicle_part_returns_409(
    owner_client, sample_category, sample_supplier, sample_vehicle, sample_part
):
    assert owner_client.delete(f"/api/categories/{sample_category.id}").status_code == 409
    assert owner_client.delete(f"/api/suppliers/{sample_supplier.id}").status_code == 409
    assert owner_client.delete(f"/api/vehicles/{sample_vehicle.id}").status_code == 409

    # Record a stock movement so the part is referenced
    mv = owner_client.post(
        f"/api/parts/{sample_part.id}/stock-movements",
        json={"movement_type": "stock_in", "quantity_change": 2},
    )
    assert mv.status_code == 201
    assert owner_client.delete(f"/api/parts/{sample_part.id}").status_code == 409

    # Verify records still exist
    assert owner_client.get(f"/api/parts/{sample_part.id}").status_code == 200
    assert len(owner_client.get("/api/categories").json()) == 1
    assert len(owner_client.get("/api/suppliers").json()) == 1
    assert len(owner_client.get("/api/vehicles").json()) == 1


# 15. Duplicate part number returns 409 (case-insensitive)
def test_duplicate_part_number_returns_409(owner_client, sample_category, sample_part):
    resp = owner_client.post(
        "/api/parts",
        json={
            "part_name": "Duplicate Part",
            "part_number": f"  {sample_part.part_number.lower()}  ",
            "category_id": sample_category.id,
            "selling_price": "50.00",
        },
    )
    assert resp.status_code == 409


# 16. Duplicate category name and duplicate supplier GSTIN return 409
def test_duplicate_category_name_and_supplier_gstin_return_409(
    owner_client, sample_category, sample_supplier
):
    dup_cat = owner_client.post(
        "/api/categories",
        json={"name": sample_category.name.lower()},
    )
    assert dup_cat.status_code == 409

    dup_sup = owner_client.post(
        "/api/suppliers",
        json={"name": "Another Supplier", "gstin": sample_supplier.gstin.lower()},
    )
    assert dup_sup.status_code == 409


# 17. Inactive parts are excluded from summary counts and reorder cost (Task L3)
def test_inactive_parts_excluded_from_summary_and_reorder_cost(owner_client, sample_category):
    active_low = owner_client.post(
        "/api/parts",
        json={
            "part_name": "Active Low",
            "part_number": "TST-ACT-LOW",
            "category_id": sample_category.id,
            "quantity": 1,
            "minimum_stock": 3,
            "purchase_price": "40.00",
            "selling_price": "80.00",
            "is_active": True,
        },
    )
    assert active_low.status_code == 201

    inactive_low = owner_client.post(
        "/api/parts",
        json={
            "part_name": "Inactive Low",
            "part_number": "TST-INACT-LOW",
            "category_id": sample_category.id,
            "quantity": 1,
            "minimum_stock": 5,
            "purchase_price": "500.00",
            "selling_price": "700.00",
            "is_active": False,
        },
    )
    assert inactive_low.status_code == 201

    inactive_out = owner_client.post(
        "/api/parts",
        json={
            "part_name": "Inactive Out",
            "part_number": "TST-INACT-OUT",
            "category_id": sample_category.id,
            "quantity": 0,
            "minimum_stock": 4,
            "purchase_price": "250.00",
            "selling_price": "400.00",
            "is_active": False,
        },
    )
    assert inactive_out.status_code == 201

    # Only active_low counts: suggested = max(3*2 - 1, 3) = 5 -> 5 * 40.00 = 200.00
    summary = owner_client.get("/api/inventory/summary").json()
    assert summary["total_parts"] == 1
    assert summary["available"] == 0
    assert summary["low_stock"] == 1
    assert summary["out_of_stock"] == 0
    assert Decimal(str(summary["estimated_reorder_cost"])) == Decimal("200.00")


# 18. Category description PATCH: omit preserves, null/empty clears, non-empty trims (Task L3)
def test_category_description_patch_omit_null_empty_nonempty(owner_client):
    created = owner_client.post(
        "/api/categories",
        json={"name": "TEST Desc Cat", "description": "Initial description"},
    )
    assert created.status_code == 201
    cat_id = created.json()["id"]

    # Omit description -> preserved
    omitted = owner_client.patch(f"/api/categories/{cat_id}", json={"name": "TEST Desc Cat 2"})
    assert omitted.status_code == 200
    assert omitted.json()["description"] == "Initial description"

    # Non-empty description -> trimmed and updated
    updated = owner_client.patch(
        f"/api/categories/{cat_id}",
        json={"description": "  Updated desc  "},
    )
    assert updated.status_code == 200
    assert updated.json()["description"] == "Updated desc"

    # Explicit null -> cleared
    cleared_null = owner_client.patch(f"/api/categories/{cat_id}", json={"description": None})
    assert cleared_null.status_code == 200
    assert cleared_null.json()["description"] is None

    # Set again, then clear with whitespace-only string
    assert (
        owner_client.patch(f"/api/categories/{cat_id}", json={"description": "Temp"}).status_code
        == 200
    )
    cleared_empty = owner_client.patch(f"/api/categories/{cat_id}", json={"description": "   "})
    assert cleared_empty.status_code == 200
    assert cleared_empty.json()["description"] is None
