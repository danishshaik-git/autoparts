from datetime import datetime
from typing import List, Optional, Literal
from pydantic import BaseModel, Field


# -- Category schemas --


class CategoryRead(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# -- Supplier schemas --


class SupplierRead(BaseModel):
    id: int
    name: str
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    gstin: Optional[str] = None
    address: Optional[str] = None
    is_active: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# -- Vehicle schemas --


class VehicleRead(BaseModel):
    id: int
    make: str
    model: str
    variant: Optional[str] = None
    vehicle_type: str
    fuel_type: Optional[str] = None
    year_from: Optional[int] = None
    year_to: Optional[int] = None
    notes: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# -- Part schemas --


class PartPrice(BaseModel):
    purchase_price: float
    selling_price: float


class PartStock(BaseModel):
    quantity: int
    minimum_stock: int
    unit: str
    rack_location: Optional[str] = None


class PartCompatibilitySummary(BaseModel):
    vehicle_id: int
    vehicle_summary: str

    class Config:
        from_attributes = True


class PartRead(BaseModel):
    id: int
    part_name: str
    part_number: str
    brand: Optional[str] = None
    category_id: int
    supplier_id: Optional[int] = None
    supplier_part_number: Optional[str] = None
    stock: PartStock
    purchase_price: float
    selling_price: float
    notes: Optional[str] = None
    is_active: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    category_name: Optional[str] = None
    supplier_name: Optional[str] = None
    compatible_vehicle_ids: List[int] = []
    compatible_vehicle_summaries: List[str] = []
    stock_status: Literal["available", "low_stock", "out_of_stock"]

    class Config:
        from_attributes = True


# -- Inventory summary schema --


class InventorySummary(BaseModel):
    total_parts: int
    available: int
    low_stock: int
    out_of_stock: int
    estimated_reorder_cost: float

    class Config:
        from_attributes = True


# -- Pagination schemas --


class PaginationParams(BaseModel):
    limit: int = Field(default=100, ge=1, le=200)
    offset: int = Field(default=0, ge=0)

    class Config:
        from_attributes = True


class PaginatedParts(BaseModel):
    items: List[PartRead]
    total: int
    limit: int
    offset: int
    has_next: bool

    class Config:
        from_attributes = True


# -- Endpoint response schemas --


class ApiResponse(BaseModel):
    success: bool = True
    data: dict
    message: Optional[str] = None

    class Config:
        from_attributes = True


class ErrorResponse(BaseModel):
    success: bool = False
    detail: str

    class Config:
        from_attributes = True