from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import select, func, and_, or_, exists, delete
from sqlalchemy.exc import IntegrityError
from typing import List, Optional, Literal
from decimal import Decimal

from app.auth import get_current_user, require_owner
from app.database import get_db, engine
from app.models import Category, Supplier, Vehicle, Part, PartCompatibility, StockMovement, User
from app.schemas import (
    CategoryRead,
    CatalogFacetItem,
    SupplierRead,
    VehicleRead,
    PartRead,
    PartCreate,
    PartUpdate,
    StockMovementCreate,
    StockMovementRead,
    StockAdjustmentResponse,
    PaginatedStockMovements,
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


router = APIRouter(
    prefix="/api",
    tags=["inventory"],
    dependencies=[Depends(get_current_user)],
)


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
    current_user: User = Depends(get_current_user),
    search: Optional[str] = Query(
        None,
        description="Search part number, part name, brand, part type, category, or compatibility text",
    ),
    brand: Optional[str] = Query(None, description="Filter by exact brand (case-insensitive)"),
    part_type: Optional[str] = Query(None, description="Filter by exact part type (case-insensitive)"),
    compatibility: Optional[str] = Query(
        None, description="Filter by compatibility text (case-insensitive substring)"
    ),
    source: Optional[str] = Query(None, description="Filter by part source"),
    category_id: Optional[int] = Query(None, description="Filter by category ID"),
    supplier_id: Optional[int] = Query(None, description="Filter by supplier ID"),
    vehicle_id: Optional[int] = Query(None, description="Filter by compatible vehicle ID"),
    status: Optional[Literal["available", "low_stock", "out_of_stock"]] = Query(
        None, description="Filter by stock status"
    ),
    pagination: PaginationParams = Depends(),
):
    """List parts with server-side search, filters, and pagination."""
    query = select(Part)
    count_query = select(func.count()).select_from(Part)
    conditions = []

    if search and search.strip():
        search_term = f"%{search.strip()}%"
        conditions.append(
            or_(
                func.lower(Part.part_number).like(func.lower(search_term)),
                func.lower(Part.part_name).like(func.lower(search_term)),
                func.lower(Part.brand).like(func.lower(search_term)),
                func.lower(Part.part_type).like(func.lower(search_term)),
                func.lower(Part.compatibility_text).like(func.lower(search_term)),
                exists().where(
                    and_(
                        Category.id == Part.category_id,
                        func.lower(Category.name).like(func.lower(search_term)),
                    )
                ),
            )
        )

    if brand and brand.strip():
        conditions.append(func.lower(func.btrim(Part.brand)) == brand.strip().lower())

    if part_type and part_type.strip():
        conditions.append(func.lower(func.btrim(Part.part_type)) == part_type.strip().lower())

    if compatibility and compatibility.strip():
        compat_term = f"%{compatibility.strip()}%"
        conditions.append(func.lower(Part.compatibility_text).like(func.lower(compat_term)))

    if source and source.strip():
        conditions.append(Part.source == source.strip())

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
        if status == "out_of_stock":
            conditions.append(Part.quantity == 0)
        elif status == "low_stock":
            conditions.append(and_(Part.quantity > 0, Part.quantity <= Part.minimum_stock))
        elif status == "available":
            conditions.append(Part.quantity > Part.minimum_stock)

    if conditions:
        query = query.where(and_(*conditions))
        count_query = count_query.where(and_(*conditions))

    query = query.order_by(Part.part_number.asc().nullslast(), Part.id.asc())
    query = query.offset(pagination.offset).limit(pagination.limit)

    parts = db.execute(query).scalars().all()
    total = db.execute(count_query).scalar_one()

    part_ids = [p.id for p in parts]
    compatible_vehicles: dict[int, list[int]] = {}
    all_vehicle_ids: set[int] = set()
    if part_ids:
        compat_rows = db.execute(
            select(PartCompatibility.part_id, PartCompatibility.vehicle_id)
            .where(PartCompatibility.part_id.in_(part_ids))
            .order_by(PartCompatibility.vehicle_id)
        ).all()
        for pid, vid in compat_rows:
            compatible_vehicles.setdefault(pid, []).append(vid)
            all_vehicle_ids.add(vid)

    vehicles_by_id = {}
    if all_vehicle_ids:
        vehicles_by_id = {
            v.id: v
            for v in db.execute(select(Vehicle).where(Vehicle.id.in_(all_vehicle_ids)))
            .scalars()
            .all()
        }

    category_ids = {p.category_id for p in parts}
    supplier_ids = {p.supplier_id for p in parts if p.supplier_id is not None}
    category_map = (
        {
            c.id: c.name
            for c in db.execute(select(Category).where(Category.id.in_(category_ids)))
            .scalars()
            .all()
        }
        if category_ids
        else {}
    )
    supplier_map = (
        {
            s.id: s.name
            for s in db.execute(select(Supplier).where(Supplier.id.in_(supplier_ids)))
            .scalars()
            .all()
        }
        if supplier_ids
        else {}
    )

    include_buy_price = current_user.role == "owner"
    items = []
    for part in parts:
        comp_vehicle_ids = compatible_vehicles.get(part.id, [])
        comp_summaries = [
            f"{vehicles_by_id[vid].make} {vehicles_by_id[vid].model}"
            for vid in comp_vehicle_ids
            if vid in vehicles_by_id
        ]
        items.append(
            PartRead(
                id=part.id,
                part_name=part.part_name,
                part_number=part.part_number,
                brand=part.brand,
                part_type=part.part_type,
                compatibility_text=part.compatibility_text,
                source=part.source,
                source_key=part.source_key,
                category_id=part.category_id,
                supplier_id=part.supplier_id,
                supplier_part_number=part.supplier_part_number,
                stock=PartStock(
                    quantity=part.quantity,
                    minimum_stock=part.minimum_stock,
                    unit=part.unit,
                    rack_location=part.rack_location,
                ),
                purchase_price=float(part.purchase_price) if include_buy_price else None,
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
        )

    return PaginatedParts(
        items=items,
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
        has_next=(pagination.offset + pagination.limit) < total,
    )


# -- Task V1: Catalog autocomplete/facet endpoints --
@router.get("/catalog/brands", response_model=List[CatalogFacetItem])
def list_catalog_brands(db: Session = Depends(get_db)):
    """Return distinct non-blank brands with counts, sorted alphabetically."""
    rows = db.execute(
        select(func.btrim(Part.brand).label("val"), func.count(Part.id).label("cnt"))
        .where(and_(Part.is_active.is_(True), Part.brand.is_not(None), func.btrim(Part.brand) != ""))
        .group_by(func.btrim(Part.brand))
        .order_by(func.lower(func.btrim(Part.brand)).asc())
    ).all()
    return [CatalogFacetItem(value=val, count=cnt) for val, cnt in rows]


@router.get("/catalog/compatibilities", response_model=List[CatalogFacetItem])
def list_catalog_compatibilities(
    q: str = Query("", description="Case-insensitive substring filter"),
    limit: int = Query(25, ge=1, le=100, description="Maximum suggestions to return"),
    db: Session = Depends(get_db),
):
    """Return limited distinct non-blank compatibility values matching q."""
    conds = [
        Part.is_active.is_(True),
        Part.compatibility_text.is_not(None),
        func.btrim(Part.compatibility_text) != "",
    ]
    if q.strip():
        conds.append(func.lower(Part.compatibility_text).like(func.lower(f"%{q.strip()}%")))

    rows = db.execute(
        select(
            func.btrim(Part.compatibility_text).label("val"),
            func.count(Part.id).label("cnt"),
        )
        .where(and_(*conds))
        .group_by(func.btrim(Part.compatibility_text))
        .order_by(func.count(Part.id).desc(), func.lower(func.btrim(Part.compatibility_text)).asc())
        .limit(limit)
    ).all()
    return [CatalogFacetItem(value=val, count=cnt) for val, cnt in rows]


@router.get("/catalog/part-names", response_model=List[CatalogFacetItem])
def list_catalog_part_names(
    q: str = Query("", description="Case-insensitive substring filter"),
    limit: int = Query(25, ge=1, le=100, description="Maximum suggestions to return"),
    db: Session = Depends(get_db),
):
    """Return limited distinct non-blank part name suggestions matching q."""
    conds = [
        Part.is_active.is_(True),
        func.btrim(Part.part_name) != "",
    ]
    if q.strip():
        conds.append(func.lower(Part.part_name).like(func.lower(f"%{q.strip()}%")))

    rows = db.execute(
        select(
            func.btrim(Part.part_name).label("val"),
            func.count(Part.id).label("cnt"),
        )
        .where(and_(*conds))
        .group_by(func.btrim(Part.part_name))
        .order_by(func.count(Part.id).desc(), func.lower(func.btrim(Part.part_name)).asc())
        .limit(limit)
    ).all()
    return [CatalogFacetItem(value=val, count=cnt) for val, cnt in rows]


# -- Task C: GET /api/parts/{part_id} --
@router.get("/parts/{part_id}", response_model=PartRead)
def get_part(
    part_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a single part by ID."""
    part = db.get(Part, part_id)
    if part is None:
        raise HTTPException(status_code=404, detail="Part not found")
    return _build_part_read(db, part, include_buy_price=current_user.role == "owner")


# -- Task C: GET /api/inventory/summary --
@router.get("/inventory/summary", response_model=InventorySummary)
def inventory_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get inventory summary statistics for active parts only."""
    active_filter = Part.is_active.is_(True)

    # Total active parts
    total_parts = db.execute(select(func.count(Part.id)).where(active_filter)).scalar_one()

    # Stock status counts (active parts only)
    available = (
        db.execute(
            select(func.count(Part.id)).where(and_(active_filter, Part.quantity > Part.minimum_stock))
        )
        .scalar_one()
    )
    low_stock = (
        db.execute(
            select(func.count(Part.id))
            .where(and_(active_filter, Part.quantity > 0, Part.quantity <= Part.minimum_stock))
        )
        .scalar_one()
    )
    out_of_stock = db.execute(
        select(func.count(Part.id)).where(and_(active_filter, Part.quantity == 0))
    ).scalar_one()

    estimated_reorder_cost_value: Optional[float] = None
    if current_user.role == "owner":
        # Estimated reorder cost using the documented formula:
        # For every active part where quantity <= minimum_stock:
        #   suggested_order_quantity = max(minimum_stock * 2 - quantity, minimum_stock)
        #   estimated_reorder_cost += suggested_order_quantity * purchase_price
        estimated_reorder_cost = Decimal("0")
        reorder_parts = db.execute(
            select(Part).where(
                and_(
                    active_filter,
                    Part.minimum_stock > 0,
                    Part.quantity <= Part.minimum_stock,
                )
            )
        ).scalars().all()
        for part in reorder_parts:
            suggested_order_quantity = max(
                int(part.minimum_stock * 2 - part.quantity), part.minimum_stock
            )
            estimated_reorder_cost += Decimal(str(part.purchase_price)) * suggested_order_quantity
        estimated_reorder_cost_value = float(estimated_reorder_cost.quantize(Decimal("0.01")))

    return InventorySummary(
        total_parts=total_parts,
        available=available,
        low_stock=low_stock,
        out_of_stock=out_of_stock,
        estimated_reorder_cost=estimated_reorder_cost_value,
    )


# -- Task V2: GET /api/inventory/reorder (owner-only full reorder list) --
@router.get("/inventory/reorder")
def inventory_reorder(
    db: Session = Depends(get_db),
    _owner: User = Depends(require_owner),
):
    """Return all active parts needing reorder (minimum_stock > 0 and quantity <= minimum_stock)."""
    reorder_parts = (
        db.execute(
            select(Part)
            .where(
                and_(
                    Part.is_active.is_(True),
                    Part.minimum_stock > 0,
                    Part.quantity <= Part.minimum_stock,
                )
            )
            .order_by(Part.quantity.asc(), func.lower(Part.part_name).asc(), Part.id.asc())
        )
        .scalars()
        .all()
    )

    category_ids = {p.category_id for p in reorder_parts}
    supplier_ids = {p.supplier_id for p in reorder_parts if p.supplier_id is not None}
    category_map = (
        {
            c.id: c.name
            for c in db.execute(select(Category).where(Category.id.in_(category_ids)))
            .scalars()
            .all()
        }
        if category_ids
        else {}
    )
    supplier_map = (
        {
            s.id: s.name
            for s in db.execute(select(Supplier).where(Supplier.id.in_(supplier_ids)))
            .scalars()
            .all()
        }
        if supplier_ids
        else {}
    )

    items = []
    out_of_stock = 0
    low_stock = 0
    total_cost = Decimal("0")
    for part in reorder_parts:
        if part.quantity == 0:
            out_of_stock += 1
        else:
            low_stock += 1
        suggested_qty = max(int(part.minimum_stock * 2 - part.quantity), part.minimum_stock)
        total_cost += Decimal(str(part.purchase_price)) * suggested_qty
        items.append(
            PartRead(
                id=part.id,
                part_name=part.part_name,
                part_number=part.part_number,
                brand=part.brand,
                part_type=part.part_type,
                compatibility_text=part.compatibility_text,
                source=part.source,
                source_key=part.source_key,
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
                compatible_vehicle_ids=[],
                compatible_vehicle_summaries=[],
                stock_status=get_stock_status(part.quantity, part.minimum_stock),
            )
        )

    return {
        "items": items,
        "total": len(items),
        "out_of_stock": out_of_stock,
        "low_stock": low_stock,
        "estimated_reorder_cost": float(total_cost.quantize(Decimal("0.01"))),
    }


# -- D1: POST /api/categories --
@router.post("/categories", response_model=CategoryRead, status_code=201)
def create_category(
    data: CategoryCreate,
    db: Session = Depends(get_db),
    _owner: User = Depends(require_owner),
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
    _owner: User = Depends(require_owner),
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

        if "description" in data.model_fields_set:
            if data.description is None:
                category.description = None
            else:
                trimmed_desc = data.description.strip()
                category.description = trimmed_desc if trimmed_desc else None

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
    _owner: User = Depends(require_owner),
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
    _owner: User = Depends(require_owner),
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
    _owner: User = Depends(require_owner),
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
    _owner: User = Depends(require_owner),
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
    _owner: User = Depends(require_owner),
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
    _owner: User = Depends(require_owner),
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
    _owner: User = Depends(require_owner),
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


def _validate_part_references(
    db: Session,
    *,
    category_id: Optional[int] = None,
    supplier_id: Optional[int] = None,
    compatible_vehicle_ids: Optional[List[int]] = None,
) -> None:
    if category_id is not None and db.get(Category, category_id) is None:
        raise HTTPException(
            status_code=422, detail=f"Category ID {category_id} does not exist"
        )
    if supplier_id is not None and db.get(Supplier, supplier_id) is None:
        raise HTTPException(
            status_code=422, detail=f"Supplier ID {supplier_id} does not exist"
        )
    if compatible_vehicle_ids:
        existing_ids = set(
            db.execute(
                select(Vehicle.id).where(Vehicle.id.in_(compatible_vehicle_ids))
            )
            .scalars()
            .all()
        )
        missing_ids = [vid for vid in compatible_vehicle_ids if vid not in existing_ids]
        if missing_ids:
            raise HTTPException(
                status_code=422,
                detail=f"Compatible vehicle ID(s) do not exist: {missing_ids}",
            )


def _build_part_read(db: Session, part: Part, include_buy_price: bool = True) -> PartRead:
    category = db.get(Category, part.category_id)
    supplier = db.get(Supplier, part.supplier_id) if part.supplier_id is not None else None
    comp_vehicle_ids = list(
        db.execute(
            select(PartCompatibility.vehicle_id)
            .where(PartCompatibility.part_id == part.id)
            .order_by(PartCompatibility.vehicle_id)
        )
        .scalars()
        .all()
    )
    comp_summaries: List[str] = []
    if comp_vehicle_ids:
        vehicles_by_id = {
            v.id: v
            for v in db.execute(
                select(Vehicle).where(Vehicle.id.in_(comp_vehicle_ids))
            )
            .scalars()
            .all()
        }
        comp_summaries = [
            f"{vehicles_by_id[vid].make} {vehicles_by_id[vid].model}"
            for vid in comp_vehicle_ids
            if vid in vehicles_by_id
        ]

    return PartRead(
        id=part.id,
        part_name=part.part_name,
        part_number=part.part_number,
        brand=part.brand,
        part_type=part.part_type,
        compatibility_text=part.compatibility_text,
        source=part.source,
        source_key=part.source_key,
        category_id=part.category_id,
        supplier_id=part.supplier_id,
        supplier_part_number=part.supplier_part_number,
        stock=PartStock(
            quantity=part.quantity,
            minimum_stock=part.minimum_stock,
            unit=part.unit,
            rack_location=part.rack_location,
        ),
        purchase_price=(
            float(part.purchase_price) if include_buy_price else None
        ),
        selling_price=float(part.selling_price),
        notes=part.notes,
        is_active=part.is_active,
        created_at=str(part.created_at) if part.created_at else None,
        updated_at=str(part.updated_at) if part.updated_at else None,
        category_name=category.name if category is not None else None,
        supplier_name=supplier.name if supplier is not None else None,
        compatible_vehicle_ids=comp_vehicle_ids,
        compatible_vehicle_summaries=comp_summaries,
        stock_status=get_stock_status(part.quantity, part.minimum_stock),
    )


# -- D2: POST /api/parts --
@router.post("/parts", response_model=PartRead, status_code=201)
def create_part(
    data: PartCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new part with optional vehicle compatibility links."""
    if current_user.role != "owner" and "purchase_price" in data.model_fields_set:
        raise HTTPException(
            status_code=403,
            detail="Owner permission required to set purchase_price",
        )
    _validate_part_references(
        db,
        category_id=data.category_id,
        supplier_id=data.supplier_id,
        compatible_vehicle_ids=data.compatible_vehicle_ids,
    )

    existing = db.execute(
        select(Part.id).where(
            Part.source == "manual",
            func.lower(func.btrim(Part.part_number)) == data.part_number.lower(),
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Part number '{data.part_number}' already exists",
        )

    try:
        part = Part(
            part_name=data.part_name,
            part_number=data.part_number,
            brand=data.brand,
            part_type=data.part_type,
            compatibility_text=data.compatibility_text,
            source="manual",
            category_id=data.category_id,
            supplier_id=data.supplier_id,
            supplier_part_number=data.supplier_part_number,
            quantity=data.quantity,
            minimum_stock=data.minimum_stock,
            unit=data.unit,
            rack_location=data.rack_location,
            purchase_price=data.purchase_price,
            selling_price=data.selling_price,
            notes=data.notes,
            is_active=data.is_active,
        )
        db.add(part)
        db.flush()

        for vehicle_id in data.compatible_vehicle_ids:
            db.add(PartCompatibility(part_id=part.id, vehicle_id=vehicle_id))

        db.commit()
        db.refresh(part)
        return _build_part_read(db, part, include_buy_price=current_user.role == "owner")
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Part violates a uniqueness or referential constraint",
        )
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to create part")


# -- D2: PATCH /api/parts/{part_id} --
@router.patch("/parts/{part_id}", response_model=PartRead)
def update_part(
    part_id: int,
    data: PartUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Partially update a part and optionally replace its compatibility set."""
    part = db.get(Part, part_id)
    if part is None:
        raise HTTPException(status_code=404, detail="Part not found")

    update_data = data.model_dump(exclude_unset=True)
    if current_user.role != "owner" and "purchase_price" in update_data:
        raise HTTPException(
            status_code=403,
            detail="Owner permission required to update purchase_price",
        )

    _validate_part_references(
        db,
        category_id=update_data.get("category_id"),
        supplier_id=update_data.get("supplier_id"),
        compatible_vehicle_ids=update_data.get("compatible_vehicle_ids"),
    )

    if "part_number" in update_data and part.source == "manual":
        existing = db.execute(
            select(Part.id).where(
                Part.source == "manual",
                func.lower(func.btrim(Part.part_number))
                == update_data["part_number"].lower(),
                Part.id != part_id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Part number '{update_data['part_number']}' already exists",
            )

    try:
        replace_compat = "compatible_vehicle_ids" in update_data
        new_vehicle_ids = update_data.pop("compatible_vehicle_ids", None)

        for field_name, field_value in update_data.items():
            setattr(part, field_name, field_value)

        if replace_compat:
            db.execute(
                delete(PartCompatibility).where(PartCompatibility.part_id == part_id)
            )
            for vehicle_id in new_vehicle_ids:
                db.add(PartCompatibility(part_id=part_id, vehicle_id=vehicle_id))

        db.commit()
        db.refresh(part)
        return _build_part_read(db, part, include_buy_price=current_user.role == "owner")
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Part update violates a uniqueness or referential constraint",
        )
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to update part")


# -- D2: DELETE /api/parts/{part_id} --
@router.delete("/parts/{part_id}", status_code=204)
def delete_part(
    part_id: int,
    db: Session = Depends(get_db),
    _owner: User = Depends(require_owner),
):
    """Delete a part and its compatibility links. Fails if referenced by stock movements."""
    part = db.get(Part, part_id)
    if part is None:
        raise HTTPException(status_code=404, detail="Part not found")

    has_movements = db.execute(
        select(StockMovement.id).where(StockMovement.part_id == part_id).limit(1)
    ).scalar_one_or_none()
    if has_movements is not None:
        raise HTTPException(
            status_code=409,
            detail="Cannot delete part: still referenced by stock movements",
        )

    try:
        db.execute(
            delete(PartCompatibility).where(PartCompatibility.part_id == part_id)
        )
        db.delete(part)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Cannot delete part: still referenced by other records",
        )
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to delete part")


# -- D3: POST /api/parts/{part_id}/stock-movements --
@router.post(
    "/parts/{part_id}/stock-movements",
    response_model=StockAdjustmentResponse,
    status_code=201,
)
def create_stock_movement(
    part_id: int,
    data: StockMovementCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Atomically adjust a part's stock balance and record a stock movement."""
    try:
        # Lock the part row to prevent concurrent overselling
        part = db.execute(
            select(Part).where(Part.id == part_id).with_for_update()
        ).scalar_one_or_none()
        if part is None:
            raise HTTPException(status_code=404, detail="Part not found")

        previous_quantity = part.quantity
        new_quantity = previous_quantity + data.quantity_change
        if new_quantity < 0:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Insufficient stock: cannot remove {abs(data.quantity_change)} "
                    f"when available quantity is {previous_quantity}"
                ),
            )

        # DB schema enforces reason NOT NULL and btrim(reason) <> ''.
        effective_reason = (
            data.reason
            if data.reason is not None
            else data.movement_type.replace("_", " ").capitalize()
        )

        part.quantity = new_quantity
        movement = StockMovement(
            part_id=part.id,
            movement_type=data.movement_type,
            quantity_change=data.quantity_change,
            reason=effective_reason,
            note=data.note,
        )
        db.add(movement)
        db.commit()
        db.refresh(part)
        db.refresh(movement)

        return StockAdjustmentResponse(
            movement=StockMovementRead.model_validate(movement),
            part=_build_part_read(db, part, include_buy_price=current_user.role == "owner"),
            previous_quantity=previous_quantity,
            new_quantity=new_quantity,
        )
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Stock movement violates a database constraint",
        )
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to adjust stock")


# -- D3: GET /api/parts/{part_id}/stock-movements --
@router.get(
    "/parts/{part_id}/stock-movements",
    response_model=PaginatedStockMovements,
)
def list_stock_movements(
    part_id: int,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    """List paginated stock movement history for a part, newest first."""
    part = db.get(Part, part_id)
    if part is None:
        raise HTTPException(status_code=404, detail="Part not found")

    total = db.execute(
        select(func.count(StockMovement.id)).where(StockMovement.part_id == part_id)
    ).scalar_one()

    movements = (
        db.execute(
            select(StockMovement)
            .where(StockMovement.part_id == part_id)
            .order_by(StockMovement.created_at.desc(), StockMovement.id.desc())
            .offset(offset)
            .limit(limit)
        )
        .scalars()
        .all()
    )

    items = [StockMovementRead.model_validate(m) for m in movements]
    return PaginatedStockMovements(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        has_next=(offset + limit) < total,
    )