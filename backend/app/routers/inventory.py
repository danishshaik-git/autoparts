from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import select, func, and_, or_, exists
from typing import List, Optional
from decimal import Decimal

from app.database import get_db, engine
from app.models import Category, Supplier, Vehicle, Part, PartCompatibility
from app.schemas import (
    CategoryRead,
    SupplierRead,
    VehicleRead,
    PartRead,
    PartPrice,
    PartStock,
    PartCompatibilitySummary,
    InventorySummary,
    PaginationParams,
    PaginatedParts,
    ApiResponse,
    ErrorResponse,
    CategoryCreate,
    CategoryUpdate,
    SupplierCreate,
    SupplierUpdate,
    VehicleCreate,
    VehicleUpdate,
)


router = APIRouter(prefix="/api", tags=["inventory"])


# -- Task C: GET /api/categories --
@router.get("/categories", response_model=List[CategoryRead])
def list_categories(db: Session = Depends(get_db)):
    """List all categories."""
    result = db.execute(select(Category))
    return result.scalars().all()


# -- Task C: GET /api/suppliers --
@router.get("/suppliers", response_model=List[SupplierRead])
def list_suppliers(db: Session = Depends(get_db)):
    """List all suppliers."""
    result = db.execute(select(Supplier))
    return result.scalars().all()


# -- Task C: GET /api/vehicles --
@router.get("/vehicles", response_model=List[VehicleRead])
def list_vehicles(db: Session = Depends(get_db)):
    """List all vehicles."""
    result = db.execute(select(Vehicle))
    return result.scalars().all()


# -- Task C: GET /api/parts --
@router.get("/parts", response_model=PaginatedParts)
def list_parts(
    db: Session = Depends(get_db),
    search: Optional[str] = Query(None, description="Search part number or part name"),
    category_id: Optional[int] = Query(None, description="Filter by category ID"),
    supplier_id: Optional[int] = Query(None, description="Filter by supplier ID"),
    vehicle_id: Optional[int] = Query(None, description="Filter by compatible vehicle ID"),
    status: Optional[Literal["available", "low_stock", "out_of_stock"]] = Query(
        None, description="Filter by stock status"
    ),
    pagination: PaginationParams = Depends(),
):
    """List parts with search, filters, and pagination."""
    from app.schemas import PartRead

    # Build the base query
    query = select(Part)
    count_query = select(func.count()).select_from(Part)

    # Apply filters
    conditions = []

    if search:
        search_term = f"%{search}%"
        conditions.append(
            or_(
                func.lower(Part.part_number).like(func.lower(search_term)),
                func.lower(Part.part_name).like(func.lower(search_term)),
                func.lower(Part.brand).like(func.lower(search_term)),
            )
        )

    if category_id is not None:
        conditions.append(Part.category_id == category_id)

    if supplier_id is not None:
        conditions.append(Part.supplier_id == supplier_id)

    if vehicle_id is not None:
        conditions.append(
            exists().where(
                and_(
                    PartCompatibility.part_id == Part.id,
                    PartCompatibility.vehicle_id == vehicle_id,
                )
            )
        )

    if status is not None:
        # Apply stock status filter
        if status == "out_of_stock":
            conditions.append(Part.quantity == 0)
        elif status == "low_stock":
            conditions.append(and_(Part.quantity > 0, Part.quantity <= Part.minimum_stock))
        elif status == "available":
            conditions.append(Part.quantity > Part.minimum_stock)

    # Apply conditions
    if conditions:
        query = query.where(and_(*conditions))
        count_query = count_query.where(and_(*conditions))

    # Apply pagination
    query = query.offset(pagination.offset).limit(pagination.limit)

    # Deterministic ordering
    query = query.order_by(Part.part_number, Part.id)

    # Execute
    parts = db.execute(query).scalars().all()
    total = db.execute(count_query).scalar_one()

    # Build compatibility summaries for each part
    part_ids = [p.id for p in parts]
    compatible_vehicles = {}
    if part_ids:
        vehicle_query = (
            select(PartCompatibility.part_id, func.group_concat(PartCompatibility.vehicle_id.distinct()))
            .where(PartCompatibility.part_id.in_(part_ids))
            .group_by(PartCompatibility.part_id)
        )
        vehicle_results = db.execute(vehicle_query).all()
        compatible_vehicles = {str(r.part_id): [int(x) for x in r[0].split(",") if x] for r in vehicle_results}

    # Build category and supplier names
    category_map = {
        c.id: c.name for c in db.execute(select(Category)).scalars().all()
    }
    supplier_map = {
        s.id: s.name for s in db.execute(select(Supplier)).scalars().all()
    }

    # Build response items
    items = []
    for part in parts:
        comp_vehicle_ids = compatible_vehicles.get(str(part.id), [])
        comp_summaries = [
            f"{db.get(Vehicle, vid).make} {db.get(Vehicle, vid).model}"
            for vid in comp_vehicle_ids
            if db.get(Vehicle, vid) is not None
        ]

        item = PartRead(
            id=part.id,
            part_name=part.part_name,
            part_number=part.part_number,
            brand=part.brand,
            category_id=part.category_id,
            supplier_id=part.supplier_id,
            supplier_part_number=part.supplier_part_number,
            stock=PartStock(
                quantity=part.quantity,
                minimum_stock=part.minimum_stock,
                unit=part.unit,
                rack_location=part.rack_location,
            ),
            purchase_price=float(part.purchase_price),
            selling_price=float(part.selling_price),
            notes=part.notes,
            is_active=part.is_active,
            created_at=str(part.created_at) if part.created_at else None,
            updated_at=str(part.updated_at) if part.updated_at else None,
            category_name=category_map.get(part.category_id),
            supplier_name=supplier_map.get(part.supplier_id),
            compatible_vehicle_ids=comp_vehicle_ids,
            compatible_vehicle_summaries=comp_summaries,
            stock_status=get_stock_status(part.quantity, part.minimum_stock),
        )
        items.append(item)

    return PaginatedParts(
        items=items,
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
        has_next=(pagination.offset + pagination.limit) < total,
    )


# -- Task C: GET /api/parts/{part_id} --
@router.get("/parts/{part_id}", response_model=PartRead)
def get_part(part_id: int, db: Session = Depends(get_db)):
    """Get a single part by ID."""
    part = db.get(Part, part_id)
    if part is None:
        raise HTTPException(status_code=404, detail="Part not found")

    # Get category and supplier names
    category_map = {
        c.id: c.name for c in db.execute(select(Category)).scalars().all()
    }
    supplier_map = {
        s.id: s.name for s in db.execute(select(Supplier)).scalars().all()
    }

    # Get compatible vehicle IDs
    comp_result = (
        db.execute(
            select(PartCompatibility.vehicle_id)
            .where(PartCompatibility.part_id == part_id)
        )
        .scalars()
        .all()
    )

    # Build category/supplier name responses
    item = PartRead(
        id=part.id,
        part_name=part.part_name,
        part_number=part.part_number,
        brand=part.brand,
        category_id=part.category_id,
        supplier_id=part.supplier_id,
        supplier_part_number=part.supplier_part_number,
        stock=PartStock(
            quantity=part.quantity,
            minimum_stock=part.minimum_stock,
            unit=part.unit,
            rack_location=part.rack_location,
        ),
        purchase_price=float(part.purchase_price),
        selling_price=float(part.selling_price),
        notes=part.notes,
        is_active=part.is_active,
        created_at=str(part.created_at) if part.created_at else None,
        updated_at=str(part.updated_at) if part.updated_at else None,
        category_name=category_map.get(part.category_id),
        supplier_name=supplier_map.get(part.supplier_id),
        compatible_vehicle_ids=list(comp_result),
        compatible_vehicle_summaries=[
            f"{db.get(Vehicle, vid).make} {db.get(Vehicle, vid).model}"
            for vid in comp_result
            if db.get(Vehicle, vid) is not None
        ],
        stock_status=get_stock_status(part.quantity, part.minimum_stock),
    )

    return item


# -- Task C: GET /api/inventory/summary --
@router.get("/inventory/summary", response_model=InventorySummary)
def inventory_summary(db: Session = Depends(get_db)):
    """Get inventory summary statistics."""
    # Total parts
    total_parts = db.execute(select(func.count(Part.id))).scalar_one()

    # Stock status counts
    available = (
        db.execute(
            select(func.count(Part.id)).where(Part.quantity > Part.minimum_stock)
        )
        .scalar_one()
    )
    low_stock = (
        db.execute(
            select(func.count(Part.id))
            .where(and_(Part.quantity > 0, Part.quantity <= Part.minimum_stock))
        )
        .scalar_one()
    )
    out_of_stock = db.execute(select(func.count(Part.id)).where(Part.quantity == 0)).scalar_one()

    # Estimated reorder cost using the documented formula:
    # For every part where quantity <= minimum_stock:
    #   suggested_order_quantity = max(minimum_stock * 2 - quantity, minimum_stock)
    #   estimated_reorder_cost += suggested_order_quantity * purchase_price
    estimated_reorder_cost = Decimal("0")
    reorder_parts = db.execute(
        select(Part).where(Part.quantity <= Part.minimum_stock)
    ).scalars().all()
    for part in reorder_parts:
        suggested_order_quantity = max(
            int(part.minimum_stock * 2 - part.quantity), part.minimum_stock
        )
        estimated_reorder_cost += Decimal(str(part.purchase_price)) * suggested_order_quantity

    return InventorySummary(
        total_parts=total_parts,
        available=available,
        low_stock=low_stock,
        out_of_stock=out_of_stock,
        estimated_reorder_cost=float(estimated_reorder_cost.quantize(Decimal("0.01"))),
    )


# -- D1: POST /api/categories --
@router.post("/categories", response_model=CategoryRead, status_code=201)
def create_category(
    data: CategoryCreate,
    db: Session = Depends(get_db),
):
    """Create a new category."""
    # Check for duplicate name (case-insensitive trim)
    existing = db.execute(
        select(Category).where(func.lower(Category.name) == func.lower(data.name.strip()))
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Category name already exists")

    try:
        category = Category(name=data.name.strip(), description=data.description.strip() if data.description else None)
        db.add(category)
        db.commit()
        db.refresh(category)
        return category
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to create category")


# -- D1: PATCH /api/categories/{category_id} --
@router.patch("/categories/{category_id}", response_model=CategoryRead)
def update_category(
    category_id: int,
    data: CategoryUpdate,
    db: Session = Depends(get_db),
):
    """Update a category (partial update)."""
    category = db.get(Category, category_id)
    if category is None:
        raise HTTPException(status_code=404, detail="Category not found")

    try:
        if data.name is not None:
            # Check for duplicate name excluding current category
            existing = db.execute(
                select(Category).where(
                    func.lower(Category.name) == func.lower(data.name.strip()),
                    Category.id != category_id,
                )
            ).scalar_one_or_none()
            if existing:
                raise HTTPException(status_code=409, detail="Category name already exists")
            category.name = data.name.strip()

        if data.description is not None:
            category.description = data.description.strip() if data.description else None

        db.commit()
        db.refresh(category)
        return category
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to update category")


# -- D1: DELETE /api/categories/{category_id} --
@router.delete("/categories/{category_id}", status_code=204)
def delete_category(
    category_id: int,
    db: Session = Depends(get_db),
):
    """Delete a category. Fails if referenced by parts."""
    category = db.get(Category, category_id)
    if category is None:
        raise HTTPException(status_code=404, detail="Category not found")

    # Check if category is referenced by parts
    referenced = db.execute(
        select(Part).where(Part.category_id == category_id)
    ).scalar_one_or_none()
    if referenced:
        raise HTTPException(
            status_code=409,
            detail="Cannot delete category: still referenced by parts",
        )

    try:
        db.delete(category)
        db.commit()
        # 204 No Content - no return value
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to delete category")


# -- D1: POST /api/suppliers --
@router.post("/suppliers", response_model=SupplierRead, status_code=201)
def create_supplier(
    data: SupplierCreate,
    db: Session = Depends(get_db),
):
    """Create a new supplier."""
    # Check for duplicate GSTIN (normalized)
    if data.gstin is not None:
        existing = db.execute(
            select(Supplier).where(Supplier.gstin == data.gstin.strip().upper())
        ).scalar_one_or_none()
        if existing:
            raise HTTPException(status_code=409, detail="Supplier GSTIN already exists")

    try:
        supplier = Supplier(
            name=data.name.strip(),
            contact_person=data.contact_person.strip() if data.contact_person else None,
            phone=data.phone.strip() if data.phone else None,
            email=data.email.strip() if data.email else None,
            gstin=data.gstin,
            address=data.address.strip() if data.address else None,
            notes=data.notes.strip() if data.notes else None,
            is_active=data.is_active,
        )
        db.add(supplier)
        db.commit()
        db.refresh(supplier)
        return supplier
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to create supplier")


# -- D1: PATCH /api/suppliers/{supplier_id} --
@router.patch("/suppliers/{supplier_id}", response_model=SupplierRead)
def update_supplier(
    supplier_id: int,
    data: SupplierUpdate,
    db: Session = Depends(get_db),
):
    """Update a supplier (partial update)."""
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail="Supplier not found")

    try:
        if data.name is not None:
            # Check for duplicate name excluding current supplier
            existing = db.execute(
                select(Supplier).where(
                    func.lower(Supplier.name) == func.lower(data.name.strip()),
                    Supplier.id != supplier_id,
                )
            ).scalar_one_or_none()
            if existing:
                raise HTTPException(status_code=409, detail="Supplier name already exists")
            supplier.name = data.name.strip()

        if data.contact_person is not None:
            supplier.contact_person = data.contact_person.strip() if data.contact_person else None

        if data.phone is not None:
            supplier.phone = data.phone.strip() if data.phone else None

        if data.email is not None:
            supplier.email = data.email.strip() if data.email else None

        if data.gstin is not None:
            # Check for duplicate GSTIN excluding current supplier
            existing = db.execute(
                select(Supplier).where(
                    Supplier.gstin == data.gstin_normalize_if_provided(data.gstin),
                    Supplier.id != supplier_id,
                )
            ).scalar_one_or_none()
            if existing:
                raise HTTPException(status_code=409, detail="Supplier GSTIN already exists")
            supplier.gstin = data.gstin_normalize_if_provided(data.gstin)

        if data.address is not None:
            supplier.address = data.address.strip() if data.address else None

        if data.notes is not None:
            supplier.notes = data.notes.strip() if data.notes else None

        if data.is_active is not None:
            supplier.is_active = data.is_active

        db.commit()
        db.refresh(supplier)
        return supplier
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to update supplier")


# -- D1: DELETE /api/suppliers/{supplier_id} --
@router.delete("/suppliers/{supplier_id}", status_code=204)
def delete_supplier(
    supplier_id: int,
    db: Session = Depends(get_db),
):
    """Delete a supplier. Fails if referenced by parts."""
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail="Supplier not found")

    # Check if supplier is referenced by parts
    referenced = db.execute(
        select(Part).where(Part.supplier_id == supplier_id)
    ).scalar_one_or_none()
    if referenced:
        raise HTTPException(
            status_code=409,
            detail="Cannot delete supplier: still referenced by parts",
        )

    try:
        db.delete(supplier)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to delete supplier")


# -- D1: POST /api/vehicles --
@router.post("/vehicles", response_model=VehicleRead, status_code=201)
def create_vehicle(
    data: VehicleCreate,
    db: Session = Depends(get_db),
):
    """Create a new vehicle."""
    # Check for duplicate make/model/variant/year combination
    existing = db.execute(
        select(Vehicle).where(
            func.lower(Vehicle.make) == func.lower(data.make.strip()),
            func.lower(Vehicle.model) == func.lower(data.model.strip()),
            Vehicle.variant == data.variant,
            Vehicle.year_from == data.year_from,
            Vehicle.year_to == data.year_to,
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Vehicle record already exists")

    try:
        vehicle = Vehicle(
            make=data.make.strip(),
            model=data.model.strip(),
            variant=data.variant.strip() if data.variant else None,
            vehicle_type=data.vehicle_type,
            fuel_type=data.fuel_type.strip() if data.fuel_type else None,
            year_from=data.year_from,
            year_to=data.year_to,
            notes=data.notes.strip() if data.notes else None,
        )
        db.add(vehicle)
        db.commit()
        db.refresh(vehicle)
        return vehicle
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to create vehicle")


# -- D1: PATCH /api/vehicles/{vehicle_id} --
@router.patch("/vehicles/{vehicle_id}", response_model=VehicleRead)
def update_vehicle(
    vehicle_id: int,
    data: VehicleUpdate,
    db: Session = Depends(get_db),
):
    """Update a vehicle (partial update)."""
    vehicle = db.get(Vehicle, vehicle_id)
    if vehicle is None:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    try:
        if data.make is not None:
            vehicle.make = data.make.strip()

        if data.model is not None:
            vehicle.model = data.model.strip()

        if data.variant is not None:
            vehicle.variant = data.variant.strip() if data.variant else None

        if data.vehicle_type is not None:
            valid_types = ["bike", "scooter", "moped", "three_wheeler", "other"]
            if data.vehicle_type.lower() not in valid_types:
                raise ValueError("vehicle_type must be one of bike, scooter, moped, three_wheeler, other")
            vehicle.vehicle_type = data.vehicle_type.lower()

        if data.fuel_type is not None:
            vehicle.fuel_type = data.fuel_type.strip() if data.fuel_type else None

        if data.year_from is not None:
            vehicle.year_from = data.year_from

        if data.year_to is not None:
            vehicle.year_to = data.year_to

        if data.notes is not None:
            vehicle.notes = data.notes.strip() if data.notes else None

        db.commit()
        db.refresh(vehicle)
        return vehicle
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to update vehicle")


# -- D1: DELETE /api/vehicles/{vehicle_id} --
@router.delete("/vehicles/{vehicle_id}", status_code=204)
def delete_vehicle(
    vehicle_id: int,
    db: Session = Depends(get_db),
):
    """Delete a vehicle. Fails if referenced by part_compatibility."""
    vehicle = db.get(Vehicle, vehicle_id)
    if vehicle is None:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    # Check if vehicle is referenced by part_compatibility
    referenced = db.execute(
        select(PartCompatibility).where(PartCompatibility.vehicle_id == vehicle_id)
    ).scalar_one_or_none()
    if referenced:
        raise HTTPException(
            status_code=409,
            detail="Cannot delete vehicle: still referenced by part compatibility",
        )

    try:
        db.delete(vehicle)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to delete vehicle")


def get_stock_status(quantity: int, minimum_stock: int) -> str:
    if quantity == 0:
        return "out_of_stock"
    if quantity <= minimum_stock:
        return "low_stock"
    return "available"