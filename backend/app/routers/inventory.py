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
)


router = APIRouter(prefix="/api", tags=["inventory"])


# Dependency to get stock status
def get_stock_status(quantity: int, minimum_stock: int) -> str:
    if quantity == 0:
        return "out_of_stock"
    if quantity <= minimum_stock:
        return "low_stock"
    return "available"


# -- GET /api/categories --
@router.get("/categories", response_model=List[CategoryRead])
def list_categories(db: Session = Depends(get_db)):
    """List all categories."""
    result = db.execute(select(Category))
    return result.scalars().all()


# -- GET /api/suppliers --
@router.get("/suppliers", response_model=List[SupplierRead])
def list_suppliers(db: Session = Depends(get_db)):
    """List all suppliers."""
    result = db.execute(select(Supplier))
    return result.scalars().all()


# -- GET /api/vehicles --
@router.get("/vehicles", response_model=List[VehicleRead])
def list_vehicles(db: Session = Depends(get_db)):
    """List all vehicles."""
    result = db.execute(select(Vehicle))
    return result.scalars().all()


# -- GET /api/parts --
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
            select(PartCompatibility.part_id, func.array_agg(PartCompatibility.vehicle_id.distinct()))
            .where(PartCompatibility.part_id.in_(part_ids))
            .group_by(PartCompatibility.part_id)
        )
        vehicle_results = db.execute(vehicle_query).all()
        compatible_vehicles = {str(r.part_id): list(r[1] or []) for r in vehicle_results}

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


# -- GET /api/parts/{part_id} --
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


# -- GET /api/inventory/summary --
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